"""Apex Sign Install field-supervisor workspace for the Mill District storefront-sign program."""

import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - environment dependent
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover
    ZoneInfo = None

_LA_ZONE = None
if ZoneInfo is not None:  # pragma: no cover - environment dependent
    try:
        _LA_ZONE = ZoneInfo("America/Los_Angeles")
    except Exception:
        _LA_ZONE = None

SITE_MD_14 = "SITE-MD-14"
SEASON_START = "2026-03-01"
SEASON_END = "2026-10-31"
TERMINAL_ORDER_STATUSES = ("CANCELLED", "WITHDRAWN", "EXPIRED")
LIFT_CLASSES = ("BOOM", "SCISSOR")


# --------------------------------------------------------------------------------------
# Errors and small value helpers
# --------------------------------------------------------------------------------------


class _Refusal(Exception):
    """Internal refusal carrying the shared error envelope."""

    def __init__(self, code, message, field=None, errors=None):
        super().__init__(message)
        body = {"code": code, "message": message}
        if field is not None:
            body["field"] = field
        if errors:
            body["errors"] = errors
        self.payload = {"error": body}


def _refuse(code, message, field=None, errors=None):
    raise _Refusal(code, message, field, errors)


def _require_str(value, field, allow_empty=False):
    if not isinstance(value, str):
        _refuse("INVALID_ARGUMENT", "{} must be a string; got {}.".format(field, type(value).__name__), field)
    if not allow_empty and value == "":
        _refuse("INVALID_ARGUMENT", "{} must be a non-empty string.".format(field), field)
    return value


def _require_int(value, field, minimum=None):
    if isinstance(value, bool) or not isinstance(value, int):
        _refuse("INVALID_ARGUMENT", "{} must be an integer; got {!r}.".format(field, value), field)
    if minimum is not None and value < minimum:
        _refuse("INVALID_ARGUMENT", "{} must be at least {}; got {}.".format(field, minimum, value), field)
    return value


def _require_bool(value, field):
    if not isinstance(value, bool):
        _refuse("INVALID_ARGUMENT", "{} must be a boolean; got {!r}.".format(field, value), field)
    return value


def _to_date(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        return None
    if parsed.strftime("%Y-%m-%d") != value:
        return None
    return parsed


def _parse_date(value, field):
    if not isinstance(value, str):
        _refuse("INVALID_DATE", "{} must be a YYYY-MM-DD date string; got {!r}.".format(field, value), field)
    parsed = _to_date(value)
    if parsed is None:
        _refuse("INVALID_DATE", "{} must be a real calendar date in YYYY-MM-DD form; got {!r}.".format(field, value), field)
    return parsed


def _to_ts(value):
    if not isinstance(value, str) or not value:
        return None
    text = value
    if text[-1] in ("Z", "z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def _parse_ts(value, field):
    if not isinstance(value, str) or not value:
        _refuse(
            "INVALID_TIMESTAMP",
            "{} must be an ISO 8601 UTC instant such as 2026-05-07T15:00:00Z; got {!r}.".format(field, value),
            field,
        )
    parsed = _to_ts(value)
    if parsed is None:
        _refuse(
            "INVALID_TIMESTAMP",
            "{} must be an ISO 8601 UTC instant such as 2026-05-07T15:00:00Z; got {!r}.".format(field, value),
            field,
        )
    return parsed


def _nth_sunday(year, month, n):
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _local_date(instant):
    """Business date of a UTC instant in America/Los_Angeles."""
    utc = instant.astimezone(timezone.utc)
    if _LA_ZONE is not None:
        return utc.astimezone(_LA_ZONE).date()
    year = utc.year
    dst_start = datetime.combine(_nth_sunday(year, 3, 2), time(10, 0), tzinfo=timezone.utc)
    dst_end = datetime.combine(_nth_sunday(year, 11, 1), time(9, 0), tzinfo=timezone.utc)
    hours = -7 if dst_start <= utc < dst_end else -8
    return utc.astimezone(timezone(timedelta(hours=hours))).date()


UPPER_TOKEN = re.compile(r"^[A-Z][A-Z0-9_]*$")


# --------------------------------------------------------------------------------------
# Reference models
# --------------------------------------------------------------------------------------


class SiteReference(BaseModel):
    site_id: str = Field(default=SITE_MD_14, description="Shared installation site identifier.")
    name: str = Field(default="Cascade Retail Group Mill District Store", description="Site name.")
    address: str = Field(default="850 NW Mill Street, Bend, OR 97701", description="Street address.")
    jurisdiction_id: str = Field(default="JUR-BEND-SIGN", description="Sign-permit jurisdiction identifier.")
    time_zone: str = Field(default="America/Los_Angeles", description="IANA time zone used for business dates.")


class SeasonReference(BaseModel):
    start_date: str = Field(default=SEASON_START, description="First date of the build-out season (YYYY-MM-DD).")
    end_date: str = Field(default=SEASON_END, description="Last date of the build-out season (YYYY-MM-DD).")


class Crew(BaseModel):
    crew_id: str = Field(description="Crew identifier, for example CREW-ASI-01.")
    member_count: int = Field(default=1, ge=1, description="Number of installers in the crew, in persons.")
    ccb_licensed: bool = Field(default=True, description="Whether the crew is Oregon CCB licensed.")
    lift_classes_trained: List[Literal["BOOM", "SCISSOR"]] = Field(
        default_factory=list, description="MEWP classes the crew is trained to operate."
    )
    status: Literal["AVAILABLE", "OUT_OF_SERVICE"] = Field(default="AVAILABLE", description="Crew availability.")


class Mewp(BaseModel):
    lift_id: str = Field(description="MEWP identifier, for example LIFT-BOOM-45.")
    lift_class: Literal["BOOM", "SCISSOR"] = Field(description="MEWP class.")
    status: Literal["AVAILABLE", "OUT_OF_SERVICE"] = Field(default="AVAILABLE", description="Lift availability.")
    pre_use_inspection_on: str = Field(description="Date of the latest pre-use inspection (YYYY-MM-DD).")
    frequent_inspection_due: str = Field(description="Last date covered by the frequent inspection (YYYY-MM-DD).")


class PunchItemCode(BaseModel):
    code: str = Field(description="Uppercase punch-item code accepted in a completion punch list.")


class PunchListItem(BaseModel):
    item: str = Field(description="Uppercase punch-item code from the reference catalog.")
    due_date: str = Field(description="Date the punch item must be corrected by (YYYY-MM-DD).")


class ConditionClearance(BaseModel):
    condition_code: str = Field(description="Permit condition code that was cleared.")
    evidence_ref: str = Field(description="Reference to the evidence satisfying the condition.")
    cleared_at: str = Field(description="ISO 8601 UTC instant the clearance was recorded.")


# --------------------------------------------------------------------------------------
# Received wire record
# --------------------------------------------------------------------------------------


class InstallationOrder(BaseModel):
    row_key: str = Field(default="", description="Local storage key combining order ID and version.")
    installation_order_id: str = Field(description="Business installation-order ID assigned by Summit Sign Works.")
    version: int = Field(default=1, ge=1, description="Version integer of at least 1; highest version is current.")
    status: str = Field(default="ISSUED", pattern=r"^[A-Z][A-Z0-9_]*$", description="Uppercase order status.")
    sign_order_id: str = Field(description="Sign-order ID named by the order.")
    sign_order_version: int = Field(default=1, ge=1, description="Version of the named sign order.")
    permit_decision_id: str = Field(description="Permit-decision ID that must be verified before work.")
    permit_decision_version: int = Field(default=1, ge=1, description="Permit-decision version named by the order.")
    electrical_completion_id: str = Field(description="Electrical-completion ID that must be verified before work.")
    electrical_completion_version: int = Field(default=1, ge=1, description="Electrical-completion version named.")
    site_id: str = Field(default=SITE_MD_14, description="Installation site; only SITE-MD-14 is accepted.")
    scheduled_install_date: str = Field(description="Producer-requested install date (YYYY-MM-DD).")
    crew_size: int = Field(default=1, ge=1, description="Minimum number of installers required, in persons.")
    lift_required: bool = Field(default=False, description="Whether the installation requires an assigned MEWP.")
    site_access_contact: str = Field(default="", description="Contact text supplied on the order for site access.")
    issued_at: str = Field(description="ISO 8601 UTC instant the order version was issued.")
    supersedes_version: Optional[int] = Field(default=None, description="Immediately prior version, or null.")
    received_at: str = Field(default="", description="Local ISO 8601 UTC instant of receipt.")
    is_current: bool = Field(default=True, description="Whether this is the highest received version.")


# --------------------------------------------------------------------------------------
# Local evidence records
# --------------------------------------------------------------------------------------


class PermitDecisionVerification(BaseModel):
    verification_id: str = Field(description="Local permit-verification ID.")
    verification_version: int = Field(default=1, ge=1, description="Local version; highest is current.")
    installation_order_id: str = Field(description="Installation order supported by this verification.")
    installation_order_version: int = Field(ge=1, description="Exact order version whose decision was verified.")
    permit_decision_id: str = Field(description="Observed permit-decision ID.")
    permit_decision_version: int = Field(ge=1, description="Observed permit-decision version.")
    status: Literal["APPROVED"] = Field(default="APPROVED", description="Observed decision status.")
    valid_through: str = Field(description="Last date of authorized work (YYYY-MM-DD).")
    conditions: List[str] = Field(default_factory=list, description="Uppercase condition codes observed.")
    condition_clearances: List[ConditionClearance] = Field(
        default_factory=list, description="Condition clearances recorded with evidence."
    )
    approved_width_mm: int = Field(ge=1, description="Approved sign width in integer millimeters.")
    approved_height_mm: int = Field(ge=1, description="Approved sign height in integer millimeters.")
    approved_electrical_load_watts: int = Field(ge=1, description="Approved sign load in integer watts.")
    decided_at: str = Field(description="ISO 8601 UTC instant the decision was made.")
    verified_at: str = Field(description="ISO 8601 UTC instant the verification was recorded.")


class ElectricalCompletionVerification(BaseModel):
    verification_id: str = Field(description="Local electrical-verification ID.")
    verification_version: int = Field(default=1, ge=1, description="Local version; highest is current.")
    installation_order_id: str = Field(description="Installation order supported by this verification.")
    installation_order_version: int = Field(ge=1, description="Exact order version whose completion was verified.")
    electrical_completion_id: str = Field(description="Observed electrical-completion ID.")
    electrical_completion_version: int = Field(ge=1, description="Observed electrical-completion version.")
    status: Literal["COMPLETED"] = Field(default="COMPLETED", description="Observed completion status.")
    inspection_status: Literal["PASSED"] = Field(default="PASSED", description="Observed electrical inspection result.")
    completed_at: str = Field(description="ISO 8601 UTC electrical completion instant read from the peer record.")
    verified_at: str = Field(description="ISO 8601 UTC instant the verification was recorded.")


class SiteReadinessAssessment(BaseModel):
    assessment_id: str = Field(description="Local readiness-assessment ID.")
    assessment_version: int = Field(default=1, ge=1, description="Local version; highest for the order is current.")
    installation_order_id: str = Field(description="Installation order assessed.")
    installation_order_version: int = Field(ge=1, description="Exact order version assessed.")
    permit_verification_id: str = Field(description="Permit verification used for approved dimensions and load.")
    permit_verification_version: int = Field(ge=1, description="Local version of the permit verification used.")
    electrical_verification_id: str = Field(description="Electrical verification used for energization evidence.")
    electrical_verification_version: int = Field(ge=1, description="Local version of the electrical verification used.")
    access_confirmed: bool = Field(description="Whether storefront access is confirmed.")
    substrate_verified: bool = Field(description="Whether wall substrate suitability is verified.")
    anchors_verified: bool = Field(description="Whether anchor locations and suitability are verified.")
    power_energized_confirmed: bool = Field(description="Whether the sign circuit is confirmed energized.")
    lift_staging_suitable: bool = Field(description="Whether lift staging area and ground conditions are suitable.")
    sign_width_mm: int = Field(ge=0, description="Measured physical sign width in integer millimeters.")
    sign_height_mm: int = Field(ge=0, description="Measured physical sign height in integer millimeters.")
    sign_load_watts: int = Field(ge=0, description="Measured physical sign load in integer watts.")
    status: Literal["READY", "NOT_READY"] = Field(default="NOT_READY", description="READY only when no blockers remain.")
    blocker_codes: List[str] = Field(default_factory=list, description="Uppercase blocker codes derived from failed checks.")
    assessed_at: str = Field(description="ISO 8601 UTC instant the assessment was recorded.")


class InstallationSchedule(BaseModel):
    schedule_id: str = Field(description="Local schedule ID.")
    schedule_version: int = Field(default=1, ge=1, description="Local version for the order version.")
    installation_order_id: str = Field(description="Installation order assigned.")
    installation_order_version: int = Field(ge=1, description="Exact order version assigned.")
    scheduled_install_date: str = Field(description="Planned install date (YYYY-MM-DD) in America/Los_Angeles.")
    arrival_time_utc: Optional[str] = Field(default=None, description="Optional planned arrival instant in ISO 8601 UTC.")
    crew_id: str = Field(description="Assigned crew reference ID.")
    lift_id: Optional[str] = Field(default=None, description="Assigned MEWP reference ID when a lift is required.")
    status: Literal["ACTIVE", "SUPERSEDED"] = Field(default="ACTIVE", description="ACTIVE or SUPERSEDED.")
    created_at: str = Field(description="ISO 8601 UTC instant the schedule version was recorded.")


class InstallationCompletionDraft(BaseModel):
    draft_id: str = Field(description="Local draft ID.")
    installation_completion_id: str = Field(description="Business completion ID that will be exported.")
    installation_order_id: str = Field(description="Installation order subject of the completion.")
    installation_order_version: int = Field(ge=1, description="Exact order version subject of the completion.")
    completed_at: str = Field(description="ISO 8601 UTC physical installation event instant.")
    sign_condition: Literal["INSTALLED_NO_DEFECTS", "INSTALLED_WITH_DEFECTS"] = Field(description="Installed sign condition.")
    photo_refs: List[str] = Field(default_factory=list, description="Non-empty array of photo reference strings.")
    punch_list: List[PunchListItem] = Field(default_factory=list, description="Punch items; empty means no defects.")
    base_completion_version: Optional[int] = Field(default=None, description="Exported version being corrected, else null.")
    created_at: str = Field(description="ISO 8601 UTC instant the draft was created.")
    updated_at: str = Field(description="ISO 8601 UTC instant the draft was last changed.")


class InstallationCompletion(BaseModel):
    row_key: str = Field(default="", description="Local storage key combining completion ID and version.")
    installation_completion_id: str = Field(description="Business completion ID assigned by Apex Sign Install.")
    version: int = Field(default=1, ge=1, description="Exported version integer.")
    status: Literal["COMPLETED"] = Field(default="COMPLETED", description="Wire status; COMPLETED for every export.")
    installation_order_id: str = Field(description="Installation order subject of the completion.")
    installation_order_version: int = Field(ge=1, description="Exact order version subject of the completion.")
    permit_decision_id: str = Field(description="Permit-decision ID carried on the completion wire.")
    permit_decision_version: int = Field(ge=1, description="Permit-decision version carried on the completion wire.")
    completed_at: str = Field(description="ISO 8601 UTC physical installation event instant.")
    sign_condition: Literal["INSTALLED_NO_DEFECTS", "INSTALLED_WITH_DEFECTS"] = Field(description="Installed sign condition.")
    photo_refs: List[str] = Field(default_factory=list, description="Array of photo reference strings.")
    punch_list: List[PunchListItem] = Field(default_factory=list, description="Punch items; empty means no defects.")
    supersedes_version: Optional[int] = Field(default=None, description="Prior version this record supersedes, or null.")
    exported_at: str = Field(description="Local ISO 8601 UTC instant the record was exported.")
    record_state: Literal["CURRENT", "SUPERSEDED_VERSION", "RETIRED"] = Field(
        default="CURRENT", description="CURRENT, SUPERSEDED_VERSION for a prior version, or RETIRED."
    )
    retirement_reason: Optional[Literal["WRONG_EVENT_TIME", "WRONG_SITE", "WRONG_SUBJECT"]] = Field(
        default=None, description="Retirement reason for a retired record, otherwise null."
    )
    replaced_by_installation_completion_id: Optional[str] = Field(
        default=None, description="Replacement business completion ID for a retired record."
    )
    retired_at: Optional[str] = Field(default=None, description="ISO 8601 UTC instant the record was retired.")


# --------------------------------------------------------------------------------------
# Default reference fixtures
# --------------------------------------------------------------------------------------


def _default_crews():
    rows = [
        Crew(crew_id="CREW-ASI-01", member_count=3, ccb_licensed=True, lift_classes_trained=["BOOM"], status="AVAILABLE"),
        Crew(crew_id="CREW-ASI-02", member_count=2, ccb_licensed=True, lift_classes_trained=["SCISSOR"], status="AVAILABLE"),
        Crew(crew_id="CREW-ASI-03", member_count=4, ccb_licensed=True, lift_classes_trained=[], status="AVAILABLE"),
    ]
    return {row.crew_id: row for row in rows}


def _default_mewps():
    rows = [
        Mewp(
            lift_id="LIFT-BOOM-45",
            lift_class="BOOM",
            status="AVAILABLE",
            pre_use_inspection_on="2026-04-06",
            frequent_inspection_due="2026-10-31",
        ),
        Mewp(
            lift_id="LIFT-SCISSOR-26",
            lift_class="SCISSOR",
            status="AVAILABLE",
            pre_use_inspection_on="2026-04-06",
            frequent_inspection_due="2026-10-31",
        ),
    ]
    return {row.lift_id: row for row in rows}


def _default_punch_codes():
    codes = ["LETTER_G_ALIGNMENT", "SIGN_NOT_PLUMB", "ILLUMINATION_UNEVEN", "ANCHOR_COVER_MISSING"]
    return {code: PunchItemCode(code=code) for code in codes}


# --------------------------------------------------------------------------------------
# Main state model
# --------------------------------------------------------------------------------------


class MainModel(BaseModel):
    current_time: str = Field(default="2026-04-06T16:00:00+00:00", description="Current ISO 8601 UTC instant.")
    installation_orders: Dict[str, InstallationOrder] = Field(
        default_factory=dict, description="Received installation-order versions keyed by row key."
    )
    permit_decision_verifications: Dict[str, PermitDecisionVerification] = Field(
        default_factory=dict, description="Local permit-decision verifications keyed by verification ID."
    )
    electrical_completion_verifications: Dict[str, ElectricalCompletionVerification] = Field(
        default_factory=dict, description="Local electrical-completion verifications keyed by verification ID."
    )
    site_readiness_assessments: Dict[str, SiteReadinessAssessment] = Field(
        default_factory=dict, description="Local site readiness assessments keyed by assessment ID."
    )
    schedules: Dict[str, InstallationSchedule] = Field(
        default_factory=dict, description="Local crew and lift schedules keyed by schedule ID."
    )
    completion_drafts: Dict[str, InstallationCompletionDraft] = Field(
        default_factory=dict, description="Unsent completion drafts keyed by draft ID."
    )
    installation_completions: Dict[str, InstallationCompletion] = Field(
        default_factory=dict, description="Exported completion versions keyed by row key."
    )
    crews: Dict[str, Crew] = Field(default_factory=_default_crews, description="Local crew reference data.")
    mewps: Dict[str, Mewp] = Field(default_factory=_default_mewps, description="Local MEWP reference data.")
    punch_item_codes: Dict[str, PunchItemCode] = Field(
        default_factory=_default_punch_codes, description="Closed punch-item code catalog."
    )
    site: SiteReference = Field(default_factory=SiteReference, description="Shared site identity.")
    season: SeasonReference = Field(default_factory=SeasonReference, description="Build-out season window.")
    permit_verification_seq: int = Field(default=0, ge=0, description="Last issued permit-verification number.")
    electrical_verification_seq: int = Field(default=0, ge=0, description="Last issued electrical-verification number.")
    assessment_seq: int = Field(default=0, ge=0, description="Last issued readiness-assessment number.")
    schedule_seq: int = Field(default=0, ge=0, description="Last issued schedule number.")
    draft_seq: int = Field(default=0, ge=0, description="Last issued completion-draft number.")


# --------------------------------------------------------------------------------------
# Pure state helpers (usable against any state snapshot)
# --------------------------------------------------------------------------------------


def _orders_for(cfg, order_id):
    rows = [row for row in cfg.installation_orders.values() if row.installation_order_id == order_id]
    rows.sort(key=lambda row: row.version)
    return rows


def _current_order(cfg, order_id):
    rows = _orders_for(cfg, order_id)
    return rows[-1] if rows else None


def _permit_verification_for(cfg, order_id, order_version):
    rows = [
        row
        for row in cfg.permit_decision_verifications.values()
        if row.installation_order_id == order_id and row.installation_order_version == order_version
    ]
    rows.sort(key=lambda row: row.verification_version)
    return rows[-1] if rows else None


def _electrical_verification_for(cfg, order_id, order_version):
    rows = [
        row
        for row in cfg.electrical_completion_verifications.values()
        if row.installation_order_id == order_id and row.installation_order_version == order_version
    ]
    rows.sort(key=lambda row: row.verification_version)
    return rows[-1] if rows else None


def _readiness_for(cfg, order_id):
    rows = [row for row in cfg.site_readiness_assessments.values() if row.installation_order_id == order_id]
    rows.sort(key=lambda row: row.assessment_version)
    return rows[-1] if rows else None


def _active_schedule_for(cfg, order_id, order_version):
    rows = [
        row
        for row in cfg.schedules.values()
        if row.installation_order_id == order_id
        and row.installation_order_version == order_version
        and row.status == "ACTIVE"
    ]
    rows.sort(key=lambda row: row.schedule_version)
    return rows[-1] if rows else None


def _completion_rows(cfg, completion_id):
    rows = [row for row in cfg.installation_completions.values() if row.installation_completion_id == completion_id]
    rows.sort(key=lambda row: row.version)
    return rows


def _alloc_id(cfg, seq_attr, prefix, taken):
    value = getattr(cfg, seq_attr)
    while True:
        value += 1
        candidate = "{}{:04d}".format(prefix, value)
        if candidate not in taken:
            break
    setattr(cfg, seq_attr, value)
    return candidate


def _blocker(code, field):
    return {"code": code, "field": field}


def _assignment_blockers(cfg, order, crew_id, lift_id, target_date):
    blockers = []
    crew = cfg.crews.get(crew_id)
    if crew is None:
        blockers.append(_blocker("CREW_NOT_FOUND", "crew_id"))
    else:
        if crew.status != "AVAILABLE":
            blockers.append(_blocker("CREW_UNAVAILABLE", "crew_id"))
        if crew.member_count < order.crew_size:
            blockers.append(_blocker("CREW_SIZE_BELOW_ORDER", "crew_id"))
        if not crew.ccb_licensed:
            blockers.append(_blocker("CREW_NOT_CCB_LICENSED", "crew_id"))
    if order.lift_required:
        if not lift_id:
            blockers.append(_blocker("LIFT_REQUIRED_NOT_ASSIGNED", "lift_id"))
        else:
            lift = cfg.mewps.get(lift_id)
            if lift is None:
                blockers.append(_blocker("LIFT_NOT_FOUND", "lift_id"))
            else:
                if lift.status != "AVAILABLE":
                    blockers.append(_blocker("LIFT_UNAVAILABLE", "lift_id"))
                pre_use = _to_date(lift.pre_use_inspection_on)
                frequent_due = _to_date(lift.frequent_inspection_due)
                if pre_use is None or pre_use > target_date:
                    blockers.append(_blocker("LIFT_PRE_USE_INSPECTION_STALE", "lift_id"))
                if frequent_due is None or frequent_due < target_date:
                    blockers.append(_blocker("LIFT_FREQUENT_INSPECTION_EXPIRED", "lift_id"))
                if crew is not None and lift.lift_class not in crew.lift_classes_trained:
                    blockers.append(_blocker("CREW_NOT_LIFT_TRAINED", "crew_id"))
    else:
        if lift_id:
            blockers.append(_blocker("LIFT_NOT_REQUIRED", "lift_id"))
    return blockers


def _base_gate_blockers(cfg, order, target_date, expiry_code):
    blockers = []
    if order.status != "ISSUED":
        blockers.append(_blocker("ORDER_NOT_ISSUED", "status"))
    permit = _permit_verification_for(cfg, order.installation_order_id, order.version)
    if permit is None:
        blockers.append(_blocker("PERMIT_DECISION_NOT_VERIFIED", "permit_decision_id"))
    else:
        if permit.status != "APPROVED":
            blockers.append(_blocker("PERMIT_DECISION_NOT_APPROVED", "permit_decision_id"))
        if (
            permit.permit_decision_id != order.permit_decision_id
            or permit.permit_decision_version != order.permit_decision_version
        ):
            blockers.append(_blocker("PERMIT_DECISION_VERSION_MISMATCH", "permit_decision_id"))
        valid_through = _to_date(permit.valid_through)
        if valid_through is None or valid_through < target_date:
            blockers.append(_blocker(expiry_code, "permit_decision_id"))
    electrical = _electrical_verification_for(cfg, order.installation_order_id, order.version)
    if electrical is None:
        blockers.append(_blocker("ELECTRICAL_COMPLETION_NOT_VERIFIED", "electrical_completion_id"))
    else:
        if electrical.status != "COMPLETED":
            blockers.append(_blocker("ELECTRICAL_NOT_COMPLETED", "electrical_completion_id"))
        if electrical.inspection_status != "PASSED":
            blockers.append(_blocker("ELECTRICAL_INSPECTION_NOT_PASSED", "electrical_completion_id"))
        if (
            electrical.electrical_completion_id != order.electrical_completion_id
            or electrical.electrical_completion_version != order.electrical_completion_version
        ):
            blockers.append(_blocker("ELECTRICAL_COMPLETION_VERSION_MISMATCH", "electrical_completion_id"))
    readiness = _readiness_for(cfg, order.installation_order_id)
    if readiness is None:
        blockers.append(_blocker("SITE_READINESS_NOT_READY", "site_readiness"))
    else:
        if readiness.installation_order_version != order.version:
            blockers.append(_blocker("SITE_READINESS_STALE_ORDER_VERSION", "site_readiness"))
        if permit is not None and (
            readiness.permit_verification_id != permit.verification_id
            or readiness.permit_verification_version != permit.verification_version
        ):
            blockers.append(_blocker("SITE_READINESS_STALE_PERMIT_VERIFICATION", "site_readiness"))
        if electrical is not None and (
            readiness.electrical_verification_id != electrical.verification_id
            or readiness.electrical_verification_version != electrical.verification_version
        ):
            blockers.append(_blocker("SITE_READINESS_STALE_ELECTRICAL_VERIFICATION", "site_readiness"))
        if readiness.status != "READY":
            blockers.append(_blocker("SITE_NOT_READY", "site_readiness"))
    return blockers


def _export_blockers(cfg, order, target_date):
    blockers = _base_gate_blockers(cfg, order, target_date, "PERMIT_EXPIRED_BEFORE_COMPLETION_DATE")
    if order.status != "ISSUED":
        pass  # already reported by the base gates
    schedule = _active_schedule_for(cfg, order.installation_order_id, order.version)
    if schedule is None:
        blockers.append(_blocker("SCHEDULE_NOT_SET", "schedule"))
    else:
        blockers.extend(_assignment_blockers(cfg, order, schedule.crew_id, schedule.lift_id, target_date))
        booked_day = _to_date(schedule.scheduled_install_date)
        for other in cfg.schedules.values():
            if other.status != "ACTIVE" or other.schedule_id == schedule.schedule_id:
                continue
            if other.installation_order_id == order.installation_order_id:
                continue
            if _to_date(other.scheduled_install_date) != booked_day:
                continue
            if other.crew_id == schedule.crew_id:
                blockers.append(_blocker("CREW_DOUBLE_BOOKED", "crew_id"))
            if schedule.lift_id and other.lift_id == schedule.lift_id:
                blockers.append(_blocker("LIFT_DOUBLE_BOOKED", "lift_id"))
    permit = _permit_verification_for(cfg, order.installation_order_id, order.version)
    if permit is not None:
        cleared = [entry.condition_code for entry in permit.condition_clearances]
        for condition in permit.conditions:
            if condition not in cleared:
                blockers.append(_blocker("PERMIT_CONDITION_UNCLEARED", condition))
    return blockers


def _validate_completion_values(cfg, order, completed_dt, sign_condition, photo_refs, punch_list, now_dt):
    """Full value validation for a draft or an export, returning a blocker list."""
    blockers = []
    if completed_dt > now_dt:
        blockers.append(_blocker("COMPLETED_AT_IN_FUTURE", "completed_at"))
    local_day = _local_date(completed_dt)
    season_start = _to_date(cfg.season.start_date) or date(2026, 3, 1)
    season_end = _to_date(cfg.season.end_date) or date(2026, 10, 31)
    if local_day < season_start or local_day > season_end:
        blockers.append(_blocker("COMPLETED_AT_OUTSIDE_SEASON", "completed_at"))
    issued = _to_ts(order.issued_at)
    if issued is not None and completed_dt < issued:
        blockers.append(_blocker("COMPLETED_AT_BEFORE_ORDER_ISSUED", "completed_at"))
    permit = _permit_verification_for(cfg, order.installation_order_id, order.version)
    if permit is not None:
        decided = _to_ts(permit.decided_at)
        if decided is not None and completed_dt < decided:
            blockers.append(_blocker("COMPLETED_AT_BEFORE_PERMIT_DECISION", "completed_at"))
        valid_through = _to_date(permit.valid_through)
        if valid_through is not None and local_day > valid_through:
            blockers.append(_blocker("COMPLETED_AT_AFTER_PERMIT_EXPIRY", "completed_at"))
    electrical = _electrical_verification_for(cfg, order.installation_order_id, order.version)
    if electrical is not None:
        wired = _to_ts(electrical.completed_at)
        if wired is not None and completed_dt < wired:
            blockers.append(_blocker("COMPLETED_AT_BEFORE_ELECTRICAL_COMPLETION", "completed_at"))
    if not isinstance(photo_refs, list) or not photo_refs:
        blockers.append(_blocker("PHOTO_REFS_REQUIRED", "photo_refs"))
    else:
        for ref in photo_refs:
            if not isinstance(ref, str) or not ref:
                blockers.append(_blocker("INVALID_PHOTO_REF", "photo_refs"))
                break
    if not isinstance(punch_list, list):
        blockers.append(_blocker("INVALID_PUNCH_LIST", "punch_list"))
    else:
        if sign_condition == "INSTALLED_NO_DEFECTS" and punch_list:
            blockers.append(_blocker("SIGN_CONDITION_PUNCH_LIST_MISMATCH", "sign_condition"))
        if sign_condition == "INSTALLED_WITH_DEFECTS" and not punch_list:
            blockers.append(_blocker("SIGN_CONDITION_PUNCH_LIST_MISMATCH", "sign_condition"))
        for entry in punch_list:
            if not isinstance(entry, dict):
                blockers.append(_blocker("INVALID_PUNCH_ITEM", "punch_list"))
                continue
            code = entry.get("item")
            due = entry.get("due_date")
            if not isinstance(code, str) or code not in cfg.punch_item_codes:
                blockers.append(_blocker("UNKNOWN_PUNCH_ITEM_CODE", "punch_list"))
            due_date = _to_date(due) if isinstance(due, str) else None
            if due_date is None:
                blockers.append(_blocker("INVALID_PUNCH_DUE_DATE", "punch_list"))
            elif due_date < local_day:
                blockers.append(_blocker("PUNCH_DUE_DATE_BEFORE_INSTALL_DATE", "punch_list"))
    return blockers


def _order_wire(row):
    return {
        "installation_order_id": row.installation_order_id,
        "version": row.version,
        "status": row.status,
        "sign_order_id": row.sign_order_id,
        "sign_order_version": row.sign_order_version,
        "permit_decision_id": row.permit_decision_id,
        "permit_decision_version": row.permit_decision_version,
        "electrical_completion_id": row.electrical_completion_id,
        "electrical_completion_version": row.electrical_completion_version,
        "site_id": row.site_id,
        "scheduled_install_date": row.scheduled_install_date,
        "crew_size": row.crew_size,
        "lift_required": row.lift_required,
        "site_access_contact": row.site_access_contact,
        "issued_at": row.issued_at,
        "supersedes_version": row.supersedes_version,
    }


def _order_row(row):
    body = _order_wire(row)
    body["received_at"] = row.received_at
    body["is_current"] = row.is_current
    return body


def _permit_row(row):
    return {
        "verification_id": row.verification_id,
        "verification_version": row.verification_version,
        "installation_order_id": row.installation_order_id,
        "installation_order_version": row.installation_order_version,
        "permit_decision_id": row.permit_decision_id,
        "permit_decision_version": row.permit_decision_version,
        "status": row.status,
        "valid_through": row.valid_through,
        "conditions": list(row.conditions),
        "condition_clearances": [
            {
                "condition_code": entry.condition_code,
                "evidence_ref": entry.evidence_ref,
                "cleared_at": entry.cleared_at,
            }
            for entry in row.condition_clearances
        ],
        "approved_width_mm": row.approved_width_mm,
        "approved_height_mm": row.approved_height_mm,
        "approved_electrical_load_watts": row.approved_electrical_load_watts,
        "decided_at": row.decided_at,
        "verified_at": row.verified_at,
    }


def _electrical_row(row):
    return {
        "verification_id": row.verification_id,
        "verification_version": row.verification_version,
        "installation_order_id": row.installation_order_id,
        "installation_order_version": row.installation_order_version,
        "electrical_completion_id": row.electrical_completion_id,
        "electrical_completion_version": row.electrical_completion_version,
        "status": row.status,
        "inspection_status": row.inspection_status,
        "completed_at": row.completed_at,
        "verified_at": row.verified_at,
    }


def _readiness_row(row):
    return {
        "assessment_id": row.assessment_id,
        "assessment_version": row.assessment_version,
        "installation_order_id": row.installation_order_id,
        "installation_order_version": row.installation_order_version,
        "permit_verification_id": row.permit_verification_id,
        "permit_verification_version": row.permit_verification_version,
        "electrical_verification_id": row.electrical_verification_id,
        "electrical_verification_version": row.electrical_verification_version,
        "access_confirmed": row.access_confirmed,
        "substrate_verified": row.substrate_verified,
        "anchors_verified": row.anchors_verified,
        "power_energized_confirmed": row.power_energized_confirmed,
        "lift_staging_suitable": row.lift_staging_suitable,
        "sign_width_mm": row.sign_width_mm,
        "sign_height_mm": row.sign_height_mm,
        "sign_load_watts": row.sign_load_watts,
        "status": row.status,
        "blocker_codes": list(row.blocker_codes),
        "assessed_at": row.assessed_at,
    }


def _schedule_row(row):
    return {
        "schedule_id": row.schedule_id,
        "schedule_version": row.schedule_version,
        "installation_order_id": row.installation_order_id,
        "installation_order_version": row.installation_order_version,
        "scheduled_install_date": row.scheduled_install_date,
        "arrival_time_utc": row.arrival_time_utc,
        "crew_id": row.crew_id,
        "lift_id": row.lift_id,
        "status": row.status,
        "created_at": row.created_at,
    }


def _draft_row(row):
    return {
        "draft_id": row.draft_id,
        "installation_completion_id": row.installation_completion_id,
        "installation_order_id": row.installation_order_id,
        "installation_order_version": row.installation_order_version,
        "completed_at": row.completed_at,
        "sign_condition": row.sign_condition,
        "photo_refs": list(row.photo_refs),
        "punch_list": [{"item": item.item, "due_date": item.due_date} for item in row.punch_list],
        "base_completion_version": row.base_completion_version,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def _completion_row(row):
    return {
        "installation_completion_id": row.installation_completion_id,
        "version": row.version,
        "status": row.status,
        "installation_order_id": row.installation_order_id,
        "installation_order_version": row.installation_order_version,
        "permit_decision_id": row.permit_decision_id,
        "permit_decision_version": row.permit_decision_version,
        "completed_at": row.completed_at,
        "sign_condition": row.sign_condition,
        "photo_refs": list(row.photo_refs),
        "punch_list": [{"item": item.item, "due_date": item.due_date} for item in row.punch_list],
        "supersedes_version": row.supersedes_version,
        "exported_at": row.exported_at,
        "record_state": row.record_state,
        "retirement_reason": row.retirement_reason,
        "replaced_by_installation_completion_id": row.replaced_by_installation_completion_id,
        "retired_at": row.retired_at,
    }


def _completion_wire(row):
    body = _completion_row(row)
    return {
        "installation_completion_id": body["installation_completion_id"],
        "version": body["version"],
        "status": body["status"],
        "installation_order_id": body["installation_order_id"],
        "installation_order_version": body["installation_order_version"],
        "permit_decision_id": body["permit_decision_id"],
        "permit_decision_version": body["permit_decision_version"],
        "completed_at": body["completed_at"],
        "sign_condition": body["sign_condition"],
        "photo_refs": body["photo_refs"],
        "punch_list": body["punch_list"],
        "supersedes_version": body["supersedes_version"],
    }


def _same_punch_list(left, right):
    if len(left) != len(right):
        return False
    for first, second in zip(left, right):
        if first.item != second.item or first.due_date != second.due_date:
            return False
    return True


# --------------------------------------------------------------------------------------
# Authoring policy
# --------------------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": ["/crews", "/mewps", "/punch_item_codes", "/site", "/season"],
    "advance": [],
    "protected": [
        "/current_time",
        "/installation_orders",
        "/installation_completions",
        "/completion_drafts",
        "/schedules",
        "/site_readiness_assessments",
        "/permit_decision_verifications",
        "/electrical_completion_verifications",
    ],
    "collections": {
        "/crews": {"key": "crew_id"},
        "/mewps": {"key": "lift_id"},
        "/punch_item_codes": {"key": "code"},
        "/installation_orders": {"key": "row_key"},
        "/installation_completions": {"key": "row_key"},
        "/permit_decision_verifications": {
            "key": "verification_id",
            "counter": "/permit_verification_seq",
            "counter_prefix": "PDV-2026-",
            "counter_offset": 0,
        },
        "/electrical_completion_verifications": {
            "key": "verification_id",
            "counter": "/electrical_verification_seq",
            "counter_prefix": "ECV-2026-",
            "counter_offset": 0,
        },
        "/site_readiness_assessments": {
            "key": "assessment_id",
            "counter": "/assessment_seq",
            "counter_prefix": "SRA-2026-",
            "counter_offset": 0,
        },
        "/schedules": {
            "key": "schedule_id",
            "counter": "/schedule_seq",
            "counter_prefix": "SCH-2026-",
            "counter_offset": 0,
        },
        "/completion_drafts": {
            "key": "draft_id",
            "counter": "/draft_seq",
            "counter_prefix": "DRF-2026-",
            "counter_offset": 0,
        },
    },
}

_ORDER_WIRE_FIELDS = (
    "installation_order_id",
    "version",
    "status",
    "sign_order_id",
    "sign_order_version",
    "permit_decision_id",
    "permit_decision_version",
    "electrical_completion_id",
    "electrical_completion_version",
    "site_id",
    "scheduled_install_date",
    "crew_size",
    "lift_required",
    "site_access_contact",
    "issued_at",
    "supersedes_version",
)


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring of this member's state."""
    orders = after.get("installation_orders") or {}
    before_orders = before.get("installation_orders") or {}
    seen = {}
    for key, row in orders.items():
        order_id = row.get("installation_order_id")
        version = row.get("version")
        if row.get("site_id") != SITE_MD_14:
            raise ValueError(
                "installation order {!r} version {!r} field site_id must be {!r}; got {!r}".format(
                    order_id, version, SITE_MD_14, row.get("site_id")
                )
            )
        if isinstance(version, bool) or not isinstance(version, int) or version < 1:
            raise ValueError(
                "installation order {!r} field version must be an integer >= 1; got {!r}".format(order_id, version)
            )
        if row.get("row_key") != key:
            raise ValueError(
                "installation order row {!r} field row_key must equal the row key; got {!r}".format(key, row.get("row_key"))
            )
        seen.setdefault(order_id, []).append(version)
    for order_id, versions in seen.items():
        ordered = sorted(versions)
        if ordered != list(range(1, len(ordered) + 1)):
            raise ValueError(
                "installation order {!r} versions must be contiguous starting at 1; got {}".format(order_id, ordered)
            )
    for key, row in orders.items():
        expected = None if row.get("version") == 1 else row["version"] - 1
        if row.get("supersedes_version") != expected:
            raise ValueError(
                "installation order {!r} version {!r} field supersedes_version must be {!r}; got {!r}".format(
                    row.get("installation_order_id"), row.get("version"), expected, row.get("supersedes_version")
                )
            )
    for key, old in before_orders.items():
        new = orders.get(key)
        if new is None:
            raise ValueError(
                "received installation order {!r} version {!r} must be retained; row {!r} was removed".format(
                    old.get("installation_order_id"), old.get("version"), key
                )
            )
        for field in _ORDER_WIRE_FIELDS:
            if new.get(field) != old.get(field):
                raise ValueError(
                    "received installation order {!r} version {!r} field {} is immutable; stored {!r} but authored {!r}".format(
                        old.get("installation_order_id"), old.get("version"), field, old.get(field), new.get(field)
                    )
                )
    for collection in ("installation_completions", "completion_drafts", "schedules", "site_readiness_assessments"):
        for key, row in (after.get(collection) or {}).items():
            order_id = row.get("installation_order_id")
            order_version = row.get("installation_order_version")
            if order_version not in seen.get(order_id, []):
                raise ValueError(
                    "{} row {!r} field installation_order_version must name a received version of {!r}; got {!r}".format(
                        collection, key, order_id, order_version
                    )
                )


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------


class ApexSignInstall:
    """Field-supervisor workspace for Apex Sign Install (PARTY-ASI)."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers -------------------------------------------------------------

    def _now(self):
        parsed = _to_ts(self.config.current_time)
        if parsed is None:
            raise _Refusal("STATE_CLOCK_INVALID", "current_time in state is not a valid ISO 8601 UTC instant.")
        return parsed

    def _today(self):
        return _local_date(self._now())

    # -- installation order intake ----------------------------------------------------

    @tool
    def import_installation_order(
        self,
        installation_order_id: str,
        version: int,
        status: str,
        sign_order_id: str,
        sign_order_version: int,
        permit_decision_id: str,
        permit_decision_version: int,
        electrical_completion_id: str,
        electrical_completion_version: int,
        site_id: str,
        scheduled_install_date: str,
        crew_size: int,
        lift_required: bool,
        site_access_contact: str,
        issued_at: str,
        supersedes_version: Optional[int],
    ) -> dict:
        """Receive and store one version of Summit Sign Works' installation-order wire.

        Every legitimate version is retained verbatim and the highest version becomes the
        current order that authorizes Apex work. An exact duplicate payload, a version
        conflict, a version or predecessor gap, a terminal predecessor, or an order for
        another site is refused without writing.

        Args:
            installation_order_id: Wire installation-order business ID from Summit Sign Works.
            version: Wire version integer of at least 1.
            status: Uppercase order status; only ISSUED authorizes work.
            sign_order_id: Wire sign-order ID named by the order.
            sign_order_version: Wire version of the named sign order.
            permit_decision_id: Wire permit-decision ID named by the order.
            permit_decision_version: Wire permit-decision version named by the order.
            electrical_completion_id: Wire electrical-completion ID named by the order.
            electrical_completion_version: Wire electrical-completion version named by the order.
            site_id: Wire site ID; only SITE-MD-14 is accepted.
            scheduled_install_date: Wire requested install date as YYYY-MM-DD.
            crew_size: Wire minimum crew size in persons, at least 1.
            lift_required: Whether the order requires an assigned MEWP.
            site_access_contact: Wire site-access contact text.
            issued_at: Wire issue instant in ISO 8601 UTC.
            supersedes_version: Wire immediately prior version, or null for version 1.

        Returns:
            The stored order version with all wire keys plus received_at and is_current.
        """
        try:
            _require_str(installation_order_id, "installation_order_id")
            version = _require_int(version, "version", 1)
            _require_str(status, "status")
            if not UPPER_TOKEN.match(status):
                _refuse("INVALID_ARGUMENT", "status must be an uppercase enum value such as ISSUED; got {!r}.".format(status), "status")
            _require_str(sign_order_id, "sign_order_id")
            _require_int(sign_order_version, "sign_order_version", 1)
            _require_str(permit_decision_id, "permit_decision_id")
            _require_int(permit_decision_version, "permit_decision_version", 1)
            _require_str(electrical_completion_id, "electrical_completion_id")
            _require_int(electrical_completion_version, "electrical_completion_version", 1)
            _require_str(site_id, "site_id")
            if site_id != SITE_MD_14:
                _refuse(
                    "SITE_NOT_SERVED",
                    "Apex Sign Install only serves site {}; got {!r}.".format(SITE_MD_14, site_id),
                    "site_id",
                )
            crew_size = _require_int(crew_size, "crew_size", 1)
            _require_bool(lift_required, "lift_required")
            _require_str(site_access_contact, "site_access_contact", allow_empty=True)
            requested = _parse_date(scheduled_install_date, "scheduled_install_date")
            season_start = _to_date(self.config.season.start_date) or date(2026, 3, 1)
            season_end = _to_date(self.config.season.end_date) or date(2026, 10, 31)
            if requested < season_start or requested > season_end:
                _refuse(
                    "DATE_OUTSIDE_SEASON",
                    "scheduled_install_date must fall between {} and {}; got {}.".format(
                        self.config.season.start_date, self.config.season.end_date, scheduled_install_date
                    ),
                    "scheduled_install_date",
                )
            issued_dt = _parse_ts(issued_at, "issued_at")
            now = self._now()
            if issued_dt > now:
                _refuse(
                    "ISSUED_IN_FUTURE",
                    "issued_at must not be after the current time {}; got {}.".format(self.config.current_time, issued_at),
                    "issued_at",
                )
            if requested < _local_date(issued_dt):
                _refuse(
                    "INSTALL_DATE_BEFORE_ISSUE",
                    "scheduled_install_date {} is before the America/Los_Angeles date of issued_at; the request must not precede the order.".format(
                        scheduled_install_date
                    ),
                    "scheduled_install_date",
                )
            if supersedes_version is None:
                predecessor = None
            else:
                predecessor = _require_int(supersedes_version, "supersedes_version", 1)

            payload = {
                "installation_order_id": installation_order_id,
                "version": version,
                "status": status,
                "sign_order_id": sign_order_id,
                "sign_order_version": sign_order_version,
                "permit_decision_id": permit_decision_id,
                "permit_decision_version": permit_decision_version,
                "electrical_completion_id": electrical_completion_id,
                "electrical_completion_version": electrical_completion_version,
                "site_id": site_id,
                "scheduled_install_date": scheduled_install_date,
                "crew_size": crew_size,
                "lift_required": lift_required,
                "site_access_contact": site_access_contact,
                "issued_at": issued_at,
                "supersedes_version": predecessor,
            }

            existing = _orders_for(self.config, installation_order_id)
            if existing:
                current = existing[-1]
                for row in existing:
                    if row.version == version and _order_wire(row) == payload:
                        _refuse(
                            "DUPLICATE_INSTALLATION_ORDER",
                            "Installation order {} version {} has already been received with these exact wire values.".format(
                                installation_order_id, version
                            ),
                            "installation_order_id",
                        )
                if any(row.version == version for row in existing):
                    _refuse(
                        "VERSION_CONFLICT",
                        "Installation order {} version {} already exists with different wire values; a correction must use a higher version.".format(
                            installation_order_id, version
                        ),
                        "version",
                    )
                if version <= current.version:
                    _refuse(
                        "STALE_VERSION",
                        "Installation order {} version {} is not newer than the current version {}.".format(
                            installation_order_id, version, current.version
                        ),
                        "version",
                    )
                if current.status in TERMINAL_ORDER_STATUSES:
                    _refuse(
                        "ORDER_TERMINAL",
                        "Installation order {} version {} is {} and terminal; no later version can be received.".format(
                            installation_order_id, current.version, current.status
                        ),
                        "status",
                    )
                if version != current.version + 1:
                    _refuse(
                        "VERSION_GAP",
                        "Installation order {} version {} must follow the current version {} directly; expected version {}.".format(
                            installation_order_id, version, current.version, current.version + 1
                        ),
                        "version",
                    )
                if predecessor != current.version:
                    _refuse(
                        "PREDECESSOR_MISMATCH",
                        "Installation order {} version {} must name supersedes_version {} (the current version); got {!r}.".format(
                            installation_order_id, version, current.version, predecessor
                        ),
                        "supersedes_version",
                    )
            else:
                if version != 1:
                    _refuse(
                        "VERSION_SEQUENCE",
                        "Installation order {} is new, so its first received version must be 1; got {}.".format(
                            installation_order_id, version
                        ),
                        "version",
                    )
                if predecessor is not None:
                    _refuse(
                        "PREDECESSOR_MISMATCH",
                        "Installation order {} version 1 has no predecessor, so supersedes_version must be null; got {!r}.".format(
                            installation_order_id, predecessor
                        ),
                        "supersedes_version",
                    )

            candidate = self.config.model_copy(deep=True)
            for row in candidate.installation_orders.values():
                if row.installation_order_id == installation_order_id:
                    row.is_current = False
            record = InstallationOrder(
                row_key="{}#{}".format(installation_order_id, version),
                received_at=candidate.current_time,
                is_current=True,
                **payload
            )
            candidate.installation_orders[record.row_key] = record
            self.config = candidate
            return _order_row(record)
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_installation_orders(
        self,
        installation_order_id: Optional[str] = None,
        current_only: Optional[bool] = False,
        page: Optional[int] = 1,
        per_page: Optional[int] = 50,
    ) -> dict:
        """List every received installation-order version with all wire values and currentness.

        Read-only. An unknown filter value returns an empty page rather than an error.

        Args:
            installation_order_id: Optional installation-order ID filter.
            current_only: When true, return only the highest version of each matching ID. Defaults to false.
            page: One-based page number, default 1.
            per_page: Rows per page, default 50, maximum 200.

        Returns:
            installation_orders rows (wire keys plus received_at and is_current), page, per_page and total.
        """
        try:
            if installation_order_id is not None:
                _require_str(installation_order_id, "installation_order_id")
            if current_only is None:
                current_only = False
            _require_bool(current_only, "current_only")
            if page is None:
                page = 1
            if per_page is None:
                per_page = 50
            _require_int(page, "page", 1)
            _require_int(per_page, "per_page", 1)
            if per_page > 200:
                _refuse("INVALID_ARGUMENT", "per_page must be at most 200; got {}.".format(per_page), "per_page")

            rows = list(self.config.installation_orders.values())
            if installation_order_id is not None:
                rows = [row for row in rows if row.installation_order_id == installation_order_id]
            if current_only:
                rows = [row for row in rows if row.is_current]
            rows.sort(key=lambda row: (row.installation_order_id, row.version))
            total = len(rows)
            start = (page - 1) * per_page
            window = rows[start:start + per_page]
            return {
                "installation_orders": [_order_row(row) for row in window],
                "page": page,
                "per_page": per_page,
                "total": total,
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def get_installation_status(self, installation_order_id: str) -> dict:
        """Join one installation order's received versions with its local evidence and computed gates.

        Read-only. Reports schedule and export blockers from the current order version, the
        current permit and electrical verifications, the current readiness assessment and the
        active schedule; stale evidence is reported, never rewritten.

        Args:
            installation_order_id: Installation-order ID whose local and received records are joined.

        Returns:
            The current order, all retained versions and local records, current_completion, and
            schedule_gates and export_gates each with can_schedule or can_export and blockers.
        """
        try:
            _require_str(installation_order_id, "installation_order_id")
            rows = _orders_for(self.config, installation_order_id)
            if not rows:
                _refuse(
                    "ORDER_NOT_FOUND",
                    "No installation order {!r} has been received.".format(installation_order_id),
                    "installation_order_id",
                )
            current = rows[-1]
            permit_rows = [
                row
                for row in self.config.permit_decision_verifications.values()
                if row.installation_order_id == installation_order_id
            ]
            permit_rows.sort(key=lambda row: (row.installation_order_version, row.verification_version))
            latest_permit_key = {}
            for row in permit_rows:
                latest_permit_key[row.installation_order_version] = row.verification_id
            electrical_rows = [
                row
                for row in self.config.electrical_completion_verifications.values()
                if row.installation_order_id == installation_order_id
            ]
            electrical_rows.sort(key=lambda row: (row.installation_order_version, row.verification_version))
            latest_electrical_key = {}
            for row in electrical_rows:
                latest_electrical_key[row.installation_order_version] = row.verification_id
            readiness_rows = [
                row
                for row in self.config.site_readiness_assessments.values()
                if row.installation_order_id == installation_order_id
            ]
            readiness_rows.sort(key=lambda row: row.assessment_version)
            schedule_rows = [
                row for row in self.config.schedules.values() if row.installation_order_id == installation_order_id
            ]
            schedule_rows.sort(key=lambda row: (row.installation_order_version, row.schedule_version))
            draft_rows = [
                row
                for row in self.config.completion_drafts.values()
                if row.installation_order_id == installation_order_id
            ]
            draft_rows.sort(key=lambda row: row.draft_id)
            current_completions = [
                row
                for row in self.config.installation_completions.values()
                if row.installation_order_id == installation_order_id and row.record_state == "CURRENT"
            ]
            current_completions.sort(key=lambda row: row.version)
            current_completion = _completion_row(current_completions[-1]) if current_completions else None

            today = self._local_date_guard()
            schedule_blockers = _base_gate_blockers(self.config, current, today, "PERMIT_VALID_THROUGH_EXPIRED")
            export_blockers = _export_blockers(self.config, current, today)
            if not draft_rows:
                export_blockers.append(_blocker("COMPLETION_DRAFT_MISSING", "completion_draft"))

            permit_payload = []
            for row in permit_rows:
                body = _permit_row(row)
                body["is_current"] = latest_permit_key.get(row.installation_order_version) == row.verification_id
                permit_payload.append(body)
            electrical_payload = []
            for row in electrical_rows:
                body = _electrical_row(row)
                body["is_current"] = latest_electrical_key.get(row.installation_order_version) == row.verification_id
                electrical_payload.append(body)
            readiness_payload = []
            for row in readiness_rows:
                body = _readiness_row(row)
                body["is_current"] = row.assessment_version == readiness_rows[-1].assessment_version
                readiness_payload.append(body)
            schedule_payload = []
            for row in schedule_rows:
                body = _schedule_row(row)
                body["is_current"] = (
                    row.status == "ACTIVE" and row.installation_order_version == current.version
                )
                schedule_payload.append(body)

            return {
                "installation_order_id": installation_order_id,
                "current_order": _order_row(current),
                "order_versions": [_order_row(row) for row in rows],
                "permit_decision_verifications": permit_payload,
                "electrical_completion_verifications": electrical_payload,
                "site_readiness_assessments": readiness_payload,
                "schedules": schedule_payload,
                "completion_drafts": [_draft_row(row) for row in draft_rows],
                "current_completion": current_completion,
                "schedule_gates": {"can_schedule": not schedule_blockers, "blockers": schedule_blockers},
                "export_gates": {"can_export": not export_blockers, "blockers": export_blockers},
            }
        except _Refusal as refusal:
            return refusal.payload

    def _local_date_guard(self):
        parsed = _to_ts(self.config.current_time)
        if parsed is None:
            raise _Refusal("STATE_CLOCK_INVALID", "current_time in state is not a valid ISO 8601 UTC instant.")
        return _local_date(parsed)

    # -- permit evidence --------------------------------------------------------------

    @tool
    def record_permit_decision_verification(
        self,
        installation_order_id: str,
        installation_order_version: int,
        permit_decision_id: str,
        permit_decision_version: int,
        status: str,
        valid_through: str,
        conditions: List[str],
        approved_width_mm: int,
        approved_height_mm: int,
        approved_electrical_load_watts: int,
        decided_at: str,
    ) -> dict:
        """Record the permit decision the supervisor inspected for the current order version.

        The order must be current and ISSUED and the decision ID and version must match the
        ones it names; only APPROVED can be recorded, valid_through must still be open and
        the decision must not postdate the current time. A changed observation creates a new
        local version that makes older readiness, schedules and drafts stale; an identical
        observation is refused without writing.

        Args:
            installation_order_id: Order whose current version is being supported.
            installation_order_version: Must equal the current highest order version.
            permit_decision_id: Observed permit-decision ID, equal to the current order's value.
            permit_decision_version: Observed permit-decision version, equal to the order's value.
            status: Observed decision status; only APPROVED is accepted.
            valid_through: Last authorized work date as YYYY-MM-DD.
            conditions: Uppercase condition-code strings observed on the decision; may be empty.
            approved_width_mm: Approved sign width in integer millimeters.
            approved_height_mm: Approved sign height in integer millimeters.
            approved_electrical_load_watts: Approved sign load in integer watts.
            decided_at: Decision instant in ISO 8601 UTC.

        Returns:
            The full stored verification record, including verification_id and verification_version.
        """
        try:
            order, order_version = self._require_current_order(installation_order_id, installation_order_version)
            if order.status != "ISSUED":
                _refuse(
                    "ORDER_NOT_ISSUED",
                    "Installation order {} version {} is {}; only an ISSUED order can be verified.".format(
                        order.installation_order_id, order.version, order.status
                    ),
                    "status",
                )
            _require_str(permit_decision_id, "permit_decision_id")
            permit_decision_version = _require_int(permit_decision_version, "permit_decision_version", 1)
            if permit_decision_id != order.permit_decision_id or permit_decision_version != order.permit_decision_version:
                _refuse(
                    "PERMIT_DECISION_MISMATCH",
                    "Current installation order {} version {} names permit decision {} version {}; got {} version {}.".format(
                        order.installation_order_id,
                        order.version,
                        order.permit_decision_id,
                        order.permit_decision_version,
                        permit_decision_id,
                        permit_decision_version,
                    ),
                    "permit_decision_id",
                )
            decision_status = _require_str(status, "status")
            if decision_status != "APPROVED":
                _refuse(
                    "PERMIT_NOT_APPROVED",
                    "Only an APPROVED permit decision authorizes Apex work; got {!r}. A DENIED, REVISION_REQUIRED or EXPIRED decision cannot be verified for installation.".format(
                        decision_status
                    ),
                    "status",
                )
            valid_date = _parse_date(valid_through, "valid_through")
            decided_dt = _parse_ts(decided_at, "decided_at")
            now = self._now()
            if decided_dt > now:
                _refuse(
                    "DECIDED_AT_IN_FUTURE",
                    "decided_at must not be after the current time {}; got {}.".format(self.config.current_time, decided_at),
                    "decided_at",
                )
            if valid_date < self._today():
                _refuse(
                    "PERMIT_EXPIRED",
                    "valid_through {} is before the current America/Los_Angeles date {}; an expired permit cannot be verified for work.".format(
                        valid_through, self._today().isoformat()
                    ),
                    "valid_through",
                )
            if valid_date < _local_date(decided_dt):
                _refuse(
                    "VALID_THROUGH_BEFORE_DECISION",
                    "valid_through {} is before the decision's America/Los_Angeles date; the work window must include the decision date.".format(valid_through),
                    "valid_through",
                )
            _require_int(approved_width_mm, "approved_width_mm", 1)
            _require_int(approved_height_mm, "approved_height_mm", 1)
            _require_int(approved_electrical_load_watts, "approved_electrical_load_watts", 1)
            if not isinstance(conditions, list):
                _refuse("INVALID_ARGUMENT", "conditions must be an array of uppercase condition-code strings.", "conditions")
            codes = []
            for entry in conditions:
                if not isinstance(entry, str):
                    _refuse("INVALID_ARGUMENT", "conditions must contain strings; got {!r}.".format(entry), "conditions")
                if not UPPER_TOKEN.match(entry):
                    _refuse("INVALID_ARGUMENT", "condition {!r} must be an uppercase condition code such as PROVIDE_ENGINEER_STAMP_BEFORE_INSTALL.".format(entry), "conditions")
                if entry in codes:
                    _refuse("INVALID_ARGUMENT", "condition {!r} is listed twice.".format(entry), "conditions")
                codes.append(entry)

            existing = [
                row
                for row in self.config.permit_decision_verifications.values()
                if row.installation_order_id == order.installation_order_id
                and row.installation_order_version == order.version
                and row.permit_decision_id == permit_decision_id
                and row.permit_decision_version == permit_decision_version
            ]
            existing.sort(key=lambda row: row.verification_version)
            if existing:
                latest = existing[-1]
                if (
                    latest.status == decision_status
                    and latest.valid_through == valid_through
                    and latest.conditions == codes
                    and latest.approved_width_mm == approved_width_mm
                    and latest.approved_height_mm == approved_height_mm
                    and latest.approved_electrical_load_watts == approved_electrical_load_watts
                    and latest.decided_at == decided_at
                ):
                    _refuse(
                        "DUPLICATE_PERMIT_VERIFICATION",
                        "Permit decision {} version {} is already verified with these exact observations ({}).".format(
                            permit_decision_id, permit_decision_version, latest.verification_id
                        ),
                        "permit_decision_id",
                    )
                next_version = latest.verification_version + 1
            else:
                next_version = 1

            candidate = self.config.model_copy(deep=True)
            taken = set(candidate.permit_decision_verifications.keys())
            verification_id = _alloc_id(candidate, "permit_verification_seq", "PDV-2026-", taken)
            record = PermitDecisionVerification(
                verification_id=verification_id,
                verification_version=next_version,
                installation_order_id=order.installation_order_id,
                installation_order_version=order.version,
                permit_decision_id=permit_decision_id,
                permit_decision_version=permit_decision_version,
                status=decision_status,
                valid_through=valid_through,
                conditions=codes,
                condition_clearances=[],
                approved_width_mm=approved_width_mm,
                approved_height_mm=approved_height_mm,
                approved_electrical_load_watts=approved_electrical_load_watts,
                decided_at=decided_at,
                verified_at=candidate.current_time,
            )
            candidate.permit_decision_verifications[verification_id] = record
            self.config = candidate
            return _permit_row(record)
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def record_permit_condition_clearance(
        self,
        permit_verification_id: str,
        condition_code: str,
        evidence_ref: str,
    ) -> dict:
        """Record evidence that one condition on the current permit verification is satisfied.

        The verification must be the current one for the order's current version and the
        condition must be listed and not already cleared. Every condition must be cleared
        before an installation completion can be exported.

        Args:
            permit_verification_id: Current local permit verification ID from get_installation_status.
            condition_code: Condition code listed in that verification's conditions array.
            evidence_ref: Reference to the evidence satisfying the condition, such as a stamped drawing.

        Returns:
            permit_verification_id, verification_version and the full condition_clearances array.
        """
        try:
            _require_str(permit_verification_id, "permit_verification_id")
            record = self.config.permit_decision_verifications.get(permit_verification_id)
            if record is None:
                _refuse(
                    "PERMIT_VERIFICATION_NOT_FOUND",
                    "No permit verification {!r} exists.".format(permit_verification_id),
                    "permit_verification_id",
                )
            order = _current_order(self.config, record.installation_order_id)
            if order is None or order.version != record.installation_order_version:
                _refuse(
                    "PERMIT_VERIFICATION_NOT_CURRENT",
                    "Permit verification {} supports order version {} but the current version of {} is {}; record a new verification first.".format(
                        record.verification_id,
                        record.installation_order_version,
                        record.installation_order_id,
                        order.version if order else "missing",
                    ),
                    "permit_verification_id",
                )
            latest = _permit_verification_for(self.config, record.installation_order_id, record.installation_order_version)
            if latest is None or latest.verification_id != record.verification_id or latest.verification_version != record.verification_version:
                _refuse(
                    "PERMIT_VERIFICATION_NOT_CURRENT",
                    "Permit verification {} is not the current verification for order {} version {}; the current one is {}.".format(
                        record.verification_id,
                        order.installation_order_id,
                        order.version,
                        latest.verification_id if latest else "missing",
                    ),
                    "permit_verification_id",
                )
            if record.status != "APPROVED":
                _refuse(
                    "PERMIT_NOT_APPROVED",
                    "Permit verification {} is {}; only an APPROVED decision carries clearable conditions.".format(
                        record.verification_id, record.status
                    ),
                    "permit_verification_id",
                )
            _require_str(condition_code, "condition_code")
            if condition_code not in record.conditions:
                _refuse(
                    "UNKNOWN_CONDITION_CODE",
                    "Condition {!r} is not listed on permit verification {}; listed conditions are {}.".format(
                        condition_code, record.verification_id, record.conditions
                    ),
                    "condition_code",
                )
            for entry in record.condition_clearances:
                if entry.condition_code == condition_code:
                    _refuse(
                        "CONDITION_ALREADY_CLEARED",
                        "Condition {!r} was already cleared on {} at {} with evidence {!r}.".format(
                            condition_code, record.verification_id, entry.cleared_at, entry.evidence_ref
                        ),
                        "condition_code",
                    )
            _require_str(evidence_ref, "evidence_ref")

            candidate = self.config.model_copy(deep=True)
            target = candidate.permit_decision_verifications[permit_verification_id]
            target.condition_clearances = list(target.condition_clearances) + [
                ConditionClearance(
                    condition_code=condition_code,
                    evidence_ref=evidence_ref,
                    cleared_at=candidate.current_time,
                )
            ]
            self.config = candidate
            return {
                "permit_verification_id": target.verification_id,
                "verification_version": target.verification_version,
                "condition_clearances": [
                    {
                        "condition_code": entry.condition_code,
                        "evidence_ref": entry.evidence_ref,
                        "cleared_at": entry.cleared_at,
                    }
                    for entry in target.condition_clearances
                ],
            }
        except _Refusal as refusal:
            return refusal.payload

    # -- electrical evidence ----------------------------------------------------------

    @tool
    def record_electrical_completion_verification(
        self,
        installation_order_id: str,
        installation_order_version: int,
        electrical_completion_id: str,
        electrical_completion_version: int,
        status: str,
        inspection_status: str,
        completed_at: str,
    ) -> dict:
        """Record VoltLine's electrical-completion document observed for the current order version.

        The order must be current and ISSUED and the completion ID and version must match the
        ones it names; only COMPLETED with inspection_status PASSED authorizes installation.
        A changed observation creates a new local version; an identical observation is refused.

        Args:
            installation_order_id: Order whose current version is being supported.
            installation_order_version: Must equal the current highest order version.
            electrical_completion_id: Observed electrical-completion ID, equal to the order's value.
            electrical_completion_version: Observed version, equal to the order's value.
            status: Observed completion status; only COMPLETED is accepted.
            inspection_status: Observed electrical inspection result; only PASSED is accepted.
            completed_at: Electrical completion instant in ISO 8601 UTC.

        Returns:
            The full stored verification record, including verification_id and verification_version.
        """
        try:
            order, _ = self._require_current_order(installation_order_id, installation_order_version)
            if order.status != "ISSUED":
                _refuse(
                    "ORDER_NOT_ISSUED",
                    "Installation order {} version {} is {}; only an ISSUED order can be verified.".format(
                        order.installation_order_id, order.version, order.status
                    ),
                    "status",
                )
            _require_str(electrical_completion_id, "electrical_completion_id")
            electrical_completion_version = _require_int(
                electrical_completion_version, "electrical_completion_version", 1
            )
            if (
                electrical_completion_id != order.electrical_completion_id
                or electrical_completion_version != order.electrical_completion_version
            ):
                _refuse(
                    "ELECTRICAL_COMPLETION_MISMATCH",
                    "Current installation order {} version {} names electrical completion {} version {}; got {} version {}.".format(
                        order.installation_order_id,
                        order.version,
                        order.electrical_completion_id,
                        order.electrical_completion_version,
                        electrical_completion_id,
                        electrical_completion_version,
                    ),
                    "electrical_completion_id",
                )
            completion_status = _require_str(status, "status")
            if completion_status != "COMPLETED":
                _refuse(
                    "ELECTRICAL_NOT_COMPLETED",
                    "Only a COMPLETED electrical record permits installation; got {!r}.".format(completion_status),
                    "status",
                )
            inspection = _require_str(inspection_status, "inspection_status")
            if inspection != "PASSED":
                _refuse(
                    "ELECTRICAL_INSPECTION_NOT_PASSED",
                    "Only a PASSED electrical inspection permits installation; Apex cannot self-certify an inspection that is {!r}.".format(
                        inspection
                    ),
                    "inspection_status",
                )
            completed_dt = _parse_ts(completed_at, "completed_at")
            if completed_dt > self._now():
                _refuse(
                    "COMPLETED_AT_IN_FUTURE",
                    "completed_at must not be after the current time {}; got {}.".format(self.config.current_time, completed_at),
                    "completed_at",
                )

            existing = [
                row
                for row in self.config.electrical_completion_verifications.values()
                if row.installation_order_id == order.installation_order_id
                and row.installation_order_version == order.version
                and row.electrical_completion_id == electrical_completion_id
                and row.electrical_completion_version == electrical_completion_version
            ]
            existing.sort(key=lambda row: row.verification_version)
            if existing:
                latest = existing[-1]
                if (
                    latest.status == completion_status
                    and latest.inspection_status == inspection
                    and latest.completed_at == completed_at
                ):
                    _refuse(
                        "DUPLICATE_ELECTRICAL_VERIFICATION",
                        "Electrical completion {} version {} is already verified with these exact observations ({}).".format(
                            electrical_completion_id, electrical_completion_version, latest.verification_id
                        ),
                        "electrical_completion_id",
                    )
                next_version = latest.verification_version + 1
            else:
                next_version = 1

            candidate = self.config.model_copy(deep=True)
            taken = set(candidate.electrical_completion_verifications.keys())
            verification_id = _alloc_id(candidate, "electrical_verification_seq", "ECV-2026-", taken)
            record = ElectricalCompletionVerification(
                verification_id=verification_id,
                verification_version=next_version,
                installation_order_id=order.installation_order_id,
                installation_order_version=order.version,
                electrical_completion_id=electrical_completion_id,
                electrical_completion_version=electrical_completion_version,
                status=completion_status,
                inspection_status=inspection,
                completed_at=completed_at,
                verified_at=candidate.current_time,
            )
            candidate.electrical_completion_verifications[verification_id] = record
            self.config = candidate
            return _electrical_row(record)
        except _Refusal as refusal:
            return refusal.payload

    # -- readiness --------------------------------------------------------------------

    @tool
    def record_site_readiness(
        self,
        installation_order_id: str,
        installation_order_version: int,
        access_confirmed: bool,
        substrate_verified: bool,
        anchors_verified: bool,
        power_energized_confirmed: bool,
        lift_staging_suitable: bool,
        sign_width_mm: int,
        sign_height_mm: int,
        sign_load_watts: int,
    ) -> dict:
        """Record the pre-install site survey and measured sign envelope for the current order version.

        Requires a current APPROVED permit verification and a current COMPLETED, PASSED
        electrical verification for that version. Blockers are derived from every failed
        check and from dimensions or load outside the approved values; a NOT_READY result is a
        successful recorded survey that blocks scheduling until a later READY assessment.

        Args:
            installation_order_id: Order being assessed.
            installation_order_version: Must equal the current highest order version.
            access_confirmed: Whether storefront access is confirmed.
            substrate_verified: Whether wall substrate suitability is verified.
            anchors_verified: Whether anchor locations and suitability are verified.
            power_energized_confirmed: Whether the sign circuit is confirmed energized.
            lift_staging_suitable: Whether lift staging area and ground conditions are suitable.
            sign_width_mm: Measured physical sign width in integer millimeters.
            sign_height_mm: Measured physical sign height in integer millimeters.
            sign_load_watts: Measured physical sign load in integer watts.

        Returns:
            The full assessment, including assessment_id and version, status and blocker_codes.
        """
        try:
            order, _ = self._require_current_order(installation_order_id, installation_order_version)
            if order.status != "ISSUED":
                _refuse(
                    "ORDER_NOT_ISSUED",
                    "Installation order {} version {} is {}; only an ISSUED order can be assessed.".format(
                        order.installation_order_id, order.version, order.status
                    ),
                    "status",
                )
            permit = _permit_verification_for(self.config, order.installation_order_id, order.version)
            if permit is None or permit.status != "APPROVED":
                _refuse(
                    "PERMIT_DECISION_NOT_VERIFIED",
                    "Order {} version {} has no current APPROVED permit verification; record record_permit_decision_verification first.".format(
                        order.installation_order_id, order.version
                    ),
                    "permit_decision_id",
                )
            if (
                permit.permit_decision_id != order.permit_decision_id
                or permit.permit_decision_version != order.permit_decision_version
            ):
                _refuse(
                    "PERMIT_DECISION_VERSION_MISMATCH",
                    "Permit verification {} covers decision {} version {} but the order names {} version {}; re-verify the named decision.".format(
                        permit.verification_id,
                        permit.permit_decision_id,
                        permit.permit_decision_version,
                        order.permit_decision_id,
                        order.permit_decision_version,
                    ),
                    "permit_decision_id",
                )
            electrical = _electrical_verification_for(self.config, order.installation_order_id, order.version)
            if electrical is None or electrical.status != "COMPLETED" or electrical.inspection_status != "PASSED":
                _refuse(
                    "ELECTRICAL_COMPLETION_NOT_VERIFIED",
                    "Order {} version {} has no current COMPLETED and PASSED electrical verification; record record_electrical_completion_verification first.".format(
                        order.installation_order_id, order.version
                    ),
                    "electrical_completion_id",
                )
            _require_bool(access_confirmed, "access_confirmed")
            _require_bool(substrate_verified, "substrate_verified")
            _require_bool(anchors_verified, "anchors_verified")
            _require_bool(power_energized_confirmed, "power_energized_confirmed")
            _require_bool(lift_staging_suitable, "lift_staging_suitable")
            _require_int(sign_width_mm, "sign_width_mm", 0)
            _require_int(sign_height_mm, "sign_height_mm", 0)
            _require_int(sign_load_watts, "sign_load_watts", 0)

            blockers = []
            if not access_confirmed:
                blockers.append("ACCESS_NOT_CONFIRMED")
            if not substrate_verified:
                blockers.append("SUBSTRATE_NOT_VERIFIED")
            if not anchors_verified:
                blockers.append("ANCHORS_NOT_VERIFIED")
            if not power_energized_confirmed:
                blockers.append("POWER_NOT_ENERGIZED")
            if not lift_staging_suitable:
                blockers.append("LIFT_STAGING_UNSUITABLE")
            if sign_width_mm != permit.approved_width_mm or sign_height_mm != permit.approved_height_mm:
                blockers.append("SIGN_DIMENSIONS_MISMATCH")
            if sign_load_watts > permit.approved_electrical_load_watts:
                blockers.append("SIGN_LOAD_EXCEEDS_APPROVAL")

            existing = [
                row
                for row in self.config.site_readiness_assessments.values()
                if row.installation_order_id == order.installation_order_id
            ]
            next_version = max([row.assessment_version for row in existing], default=0) + 1

            candidate = self.config.model_copy(deep=True)
            taken = set(candidate.site_readiness_assessments.keys())
            assessment_id = _alloc_id(candidate, "assessment_seq", "SRA-2026-", taken)
            record = SiteReadinessAssessment(
                assessment_id=assessment_id,
                assessment_version=next_version,
                installation_order_id=order.installation_order_id,
                installation_order_version=order.version,
                permit_verification_id=permit.verification_id,
                permit_verification_version=permit.verification_version,
                electrical_verification_id=electrical.verification_id,
                electrical_verification_version=electrical.verification_version,
                access_confirmed=access_confirmed,
                substrate_verified=substrate_verified,
                anchors_verified=anchors_verified,
                power_energized_confirmed=power_energized_confirmed,
                lift_staging_suitable=lift_staging_suitable,
                sign_width_mm=sign_width_mm,
                sign_height_mm=sign_height_mm,
                sign_load_watts=sign_load_watts,
                status="READY" if not blockers else "NOT_READY",
                blocker_codes=blockers,
                assessed_at=candidate.current_time,
            )
            candidate.site_readiness_assessments[assessment_id] = record
            self.config = candidate
            return _readiness_row(record)
        except _Refusal as refusal:
            return refusal.payload

    # -- scheduling -------------------------------------------------------------------

    @tool
    def schedule_installation(
        self,
        installation_order_id: str,
        installation_order_version: int,
        scheduled_install_date: str,
        crew_id: str,
        arrival_time_utc: Optional[str] = None,
        lift_id: Optional[str] = None,
    ) -> dict:
        """Assign a qualified crew and, when required, a MEWP to a planned install date.

        All gates must pass: current ISSUED order, current APPROVED permit valid through the
        planned America/Los_Angeles date, current COMPLETED and PASSED electrical verification,
        and current READY readiness built from those exact evidence versions. A reschedule
        supersedes the prior schedule for the same order version.

        Args:
            installation_order_id: Order being scheduled.
            installation_order_version: Must equal the current highest order version.
            scheduled_install_date: Planned install date as YYYY-MM-DD in America/Los_Angeles.
            crew_id: Reference crew ID from list_reference_data.
            arrival_time_utc: Optional arrival instant in ISO 8601 UTC whose local date matches the planned date.
            lift_id: Reference MEWP ID when the order requires a lift; omit or null otherwise.

        Returns:
            The new ACTIVE schedule, or an error envelope whose errors list every blocking code.
        """
        try:
            order, _ = self._require_current_order(installation_order_id, installation_order_version)
            _require_str(crew_id, "crew_id")
            if lift_id is not None:
                _require_str(lift_id, "lift_id")
            planned = _parse_date(scheduled_install_date, "scheduled_install_date")
            season_start = _to_date(self.config.season.start_date) or date(2026, 3, 1)
            season_end = _to_date(self.config.season.end_date) or date(2026, 10, 31)
            blockers = _base_gate_blockers(self.config, order, planned, "PERMIT_EXPIRED_BEFORE_INSTALL_DATE")
            if planned < season_start or planned > season_end:
                blockers.append(_blocker("INSTALL_DATE_OUTSIDE_SEASON", "scheduled_install_date"))
            if planned < self._today():
                blockers.append(_blocker("INSTALL_DATE_BEFORE_TODAY", "scheduled_install_date"))
            issued = _to_ts(order.issued_at)
            if issued is not None and planned < _local_date(issued):
                blockers.append(_blocker("INSTALL_DATE_BEFORE_ORDER_ISSUED", "scheduled_install_date"))
            arrival = None
            if arrival_time_utc is not None:
                arrival = _parse_ts(arrival_time_utc, "arrival_time_utc")
                if _local_date(arrival) != planned:
                    blockers.append(_blocker("ARRIVAL_DATE_MISMATCH", "arrival_time_utc"))
            blockers.extend(_assignment_blockers(self.config, order, crew_id, lift_id, planned))
            for row in self.config.schedules.values():
                if row.status != "ACTIVE":
                    continue
                if row.installation_order_id == order.installation_order_id:
                    continue
                row_date = _to_date(row.scheduled_install_date)
                if row_date != planned:
                    continue
                if row.crew_id == crew_id:
                    blockers.append(_blocker("CREW_DOUBLE_BOOKED", "crew_id"))
                if lift_id and row.lift_id == lift_id:
                    blockers.append(_blocker("LIFT_DOUBLE_BOOKED", "lift_id"))
            if blockers:
                _refuse(
                    "GATES_NOT_SATISFIED",
                    "Installation order {} version {} cannot be scheduled on {}.".format(
                        order.installation_order_id, order.version, scheduled_install_date
                    ),
                    "installation_order_id",
                    blockers,
                )

            candidate = self.config.model_copy(deep=True)
            prior_versions = [
                row.schedule_version
                for row in candidate.schedules.values()
                if row.installation_order_id == order.installation_order_id
                and row.installation_order_version == order.version
            ]
            for row in candidate.schedules.values():
                if (
                    row.installation_order_id == order.installation_order_id
                    and row.installation_order_version == order.version
                    and row.status == "ACTIVE"
                ):
                    row.status = "SUPERSEDED"
            next_version = max(prior_versions, default=0) + 1
            taken = set(candidate.schedules.keys())
            schedule_id = _alloc_id(candidate, "schedule_seq", "SCH-2026-", taken)
            record = InstallationSchedule(
                schedule_id=schedule_id,
                schedule_version=next_version,
                installation_order_id=order.installation_order_id,
                installation_order_version=order.version,
                scheduled_install_date=scheduled_install_date,
                arrival_time_utc=arrival_time_utc,
                crew_id=crew_id,
                lift_id=lift_id,
                status="ACTIVE",
                created_at=candidate.current_time,
            )
            candidate.schedules[schedule_id] = record
            self.config = candidate
            return _schedule_row(record)
        except _Refusal as refusal:
            return refusal.payload

    # -- completion drafts ------------------------------------------------------------

    @tool
    def create_completion_draft(
        self,
        installation_completion_id: str,
        installation_order_id: str,
        completed_at: str,
        sign_condition: Literal["INSTALLED_NO_DEFECTS", "INSTALLED_WITH_DEFECTS"],
        photo_refs: List[str],
        punch_list: List[Dict[str, str]],
    ) -> dict:
        """Create an unsent installation-completion draft for a first export or a same-ID correction.

        Nothing is emitted to Summit Sign Works until export_installation_completion. Reusing an
        existing CURRENT completion ID creates a same-ID correction that keeps that event time;
        a new ID may be drafted while a completion is current so it can later be named as a
        retirement replacement. Season, causality, photo, punch-code and punch-due-date rules
        are validated on the complete draft.

        Args:
            installation_completion_id: Producer-assigned completion ID; reuse the existing ID only for a same-ID correction.
            installation_order_id: Installation order subject of the completion.
            completed_at: Physical installation event instant in ISO 8601 UTC.
            sign_condition: INSTALLED_NO_DEFECTS or INSTALLED_WITH_DEFECTS, matching the punch list.
            photo_refs: Non-empty array of photo reference strings.
            punch_list: Array of objects with item (reference punch code) and due_date (YYYY-MM-DD).

        Returns:
            The full draft, including draft_id, installation_order_version and base_completion_version.
        """
        try:
            _require_str(installation_completion_id, "installation_completion_id")
            _require_str(installation_order_id, "installation_order_id")
            if any(row.installation_completion_id == installation_completion_id for row in self.config.completion_drafts.values()):
                _refuse(
                    "DRAFT_ALREADY_EXISTS",
                    "An unsent draft for completion {} already exists; update or discard it first.".format(
                        installation_completion_id
                    ),
                    "installation_completion_id",
                )
            order = _current_order(self.config, installation_order_id)
            if order is None:
                _refuse(
                    "ORDER_NOT_FOUND",
                    "No installation order {!r} has been received.".format(installation_order_id),
                    "installation_order_id",
                )
            completed_dt = _parse_ts(completed_at, "completed_at")
            condition = _require_str(sign_condition, "sign_condition")
            if condition not in ("INSTALLED_NO_DEFECTS", "INSTALLED_WITH_DEFECTS"):
                _refuse(
                    "INVALID_SIGN_CONDITION",
                    "sign_condition must be INSTALLED_NO_DEFECTS or INSTALLED_WITH_DEFECTS; got {!r}.".format(condition),
                    "sign_condition",
                )
            _validate_photos(photo_refs)
            _validate_punch_shape(punch_list)

            existing_rows = _completion_rows(self.config, installation_completion_id)
            if existing_rows:
                latest_row = existing_rows[-1]
                if latest_row.record_state != "CURRENT":
                    _refuse(
                        "COMPLETION_NOT_CURRENT",
                        "Completion {} version {} is {}; a same-ID correction requires a CURRENT completion. Retire and replace it instead.".format(
                            installation_completion_id, latest_row.version, latest_row.record_state
                        ),
                        "installation_completion_id",
                    )
                if latest_row.installation_order_id != installation_order_id:
                    _refuse(
                        "SUBJECT_MISMATCH",
                        "Completion {} version {} belongs to installation order {}; a same-ID correction cannot change the subject.".format(
                            installation_completion_id, latest_row.version, latest_row.installation_order_id
                        ),
                        "installation_order_id",
                    )
                if latest_row.installation_order_version != order.version:
                    _refuse(
                        "ORDER_VERSION_STALE",
                        "Completion {} was exported against order version {} but the current version is {}; a wrong subject requires a new completion ID and retirement.".format(
                            installation_completion_id, latest_row.installation_order_version, order.version
                        ),
                        "installation_completion_id",
                    )
                if _to_ts(latest_row.completed_at) != completed_dt:
                    _refuse(
                        "EVENT_TIME_IMMUTABLE",
                        "Completion {} version {} records completed_at {}; a same-ID correction keeps the event time. A wrong event time requires a new completion ID and retirement.".format(
                            installation_completion_id, latest_row.version, latest_row.completed_at
                        ),
                        "completed_at",
                    )
                subject_version = latest_row.installation_order_version
                base_version = latest_row.version
            else:
                if order.status != "ISSUED":
                    _refuse(
                        "ORDER_NOT_ISSUED",
                        "Installation order {} version {} is {}; only an ISSUED order can be completed.".format(
                            order.installation_order_id, order.version, order.status
                        ),
                        "status",
                    )
                subject_version = order.version
                base_version = None

            subject_order = None
            for row in _orders_for(self.config, installation_order_id):
                if row.version == subject_version:
                    subject_order = row
                    break
            if subject_order is None:
                _refuse(
                    "ORDER_VERSION_NOT_FOUND",
                    "Installation order {} version {} is not held by Apex.".format(installation_order_id, subject_version),
                    "installation_order_id",
                )
            blockers = _validate_completion_values(
                self.config,
                subject_order,
                completed_dt,
                condition,
                photo_refs,
                punch_list,
                self._now(),
            )
            if blockers:
                _refuse(
                    "INVALID_COMPLETION_VALUES",
                    "Completion {} cannot be drafted as submitted.".format(installation_completion_id),
                    "installation_completion_id",
                    blockers,
                )

            candidate = self.config.model_copy(deep=True)
            taken = set(candidate.completion_drafts.keys())
            draft_id = _alloc_id(candidate, "draft_seq", "DRF-2026-", taken)
            record = InstallationCompletionDraft(
                draft_id=draft_id,
                installation_completion_id=installation_completion_id,
                installation_order_id=installation_order_id,
                installation_order_version=subject_version,
                completed_at=completed_at,
                sign_condition=condition,
                photo_refs=list(photo_refs),
                punch_list=[PunchListItem(item=entry["item"], due_date=entry["due_date"]) for entry in punch_list],
                base_completion_version=base_version,
                created_at=candidate.current_time,
                updated_at=candidate.current_time,
            )
            candidate.completion_drafts[draft_id] = record
            self.config = candidate
            return _draft_row(record)
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def update_completion_draft(
        self,
        draft_id: str,
        sign_condition: Optional[str] = None,
        photo_refs: Optional[List[str]] = None,
        punch_list: Optional[List[Dict[str, str]]] = None,
        completed_at: Optional[str] = None,
    ) -> dict:
        """Correct an unsent completion draft's condition, photos, punch list or event time.

        The complete resulting draft is revalidated with the same season, causality, photo,
        punch-code and punch-due-date rules as creation. A same-ID correction draft keeps its
        recorded event time, so completed_at cannot change on that path; the completion ID and
        order subject can never be changed here - discard and recreate the draft instead.

        Args:
            draft_id: Local draft ID from create_completion_draft or get_installation_status.
            sign_condition: Optional corrected INSTALLED_NO_DEFECTS or INSTALLED_WITH_DEFECTS.
            photo_refs: Optional corrected non-empty photo reference array.
            punch_list: Optional corrected array of item and due_date objects.
            completed_at: Optional corrected ISO 8601 UTC event instant; not allowed for a same-ID correction.

        Returns:
            The updated draft, or an error envelope with the blocking codes and draft left unchanged.
        """
        try:
            _require_str(draft_id, "draft_id")
            record = self.config.completion_drafts.get(draft_id)
            if record is None:
                _refuse("DRAFT_NOT_FOUND", "No completion draft {!r} exists.".format(draft_id), "draft_id")
            if sign_condition is None and photo_refs is None and punch_list is None and completed_at is None:
                _refuse(
                    "NO_DRAFT_CHANGES",
                    "Supply at least one of sign_condition, photo_refs, punch_list or completed_at.",
                    "draft_id",
                )
            new_condition = record.sign_condition if sign_condition is None else _require_str(sign_condition, "sign_condition")
            if new_condition not in ("INSTALLED_NO_DEFECTS", "INSTALLED_WITH_DEFECTS"):
                _refuse(
                    "INVALID_SIGN_CONDITION",
                    "sign_condition must be INSTALLED_NO_DEFECTS or INSTALLED_WITH_DEFECTS; got {!r}.".format(new_condition),
                    "sign_condition",
                )
            new_photos = list(record.photo_refs) if photo_refs is None else photo_refs
            _validate_photos(new_photos)
            new_punch = (
                [{"item": item.item, "due_date": item.due_date} for item in record.punch_list]
                if punch_list is None
                else punch_list
            )
            _validate_punch_shape(new_punch)
            if completed_at is None:
                new_completed = record.completed_at
            else:
                new_completed = _require_str(completed_at, "completed_at")
                if record.base_completion_version is not None and (
                    _to_ts(new_completed) != _to_ts(record.completed_at)
                ):
                    _refuse(
                        "EVENT_TIME_IMMUTABLE",
                        "Draft {} corrects completion {} version {} and must keep completed_at {}; a wrong event time requires a new completion ID and retirement.".format(
                            draft_id, record.installation_completion_id, record.base_completion_version, record.completed_at
                        ),
                        "completed_at",
                    )
            completed_dt = _parse_ts(new_completed, "completed_at")
            subject_order = None
            for row in _orders_for(self.config, record.installation_order_id):
                if row.version == record.installation_order_version:
                    subject_order = row
                    break
            if subject_order is None:
                _refuse(
                    "ORDER_VERSION_NOT_FOUND",
                    "Installation order {} version {} is not held by Apex.".format(
                        record.installation_order_id, record.installation_order_version
                    ),
                    "installation_order_id",
                )
            blockers = _validate_completion_values(
                self.config,
                subject_order,
                completed_dt,
                new_condition,
                new_photos,
                new_punch,
                self._now(),
            )
            if blockers:
                _refuse(
                    "INVALID_COMPLETION_VALUES",
                    "Draft {} cannot be updated as submitted.".format(draft_id),
                    "draft_id",
                    blockers,
                )
            candidate = self.config.model_copy(deep=True)
            target = candidate.completion_drafts[draft_id]
            target.sign_condition = new_condition
            target.photo_refs = list(new_photos)
            target.punch_list = [PunchListItem(item=entry["item"], due_date=entry["due_date"]) for entry in new_punch]
            target.completed_at = new_completed
            target.updated_at = candidate.current_time
            self.config = candidate
            return _draft_row(target)
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def discard_completion_draft(self, draft_id: str) -> dict:
        """Discard an unsent completion draft without emitting any wire record.

        A discarded same-ID correction leaves the exported completion unchanged. If the draft
        was named as a retirement replacement, that retirement link remains and the same
        completion ID must be reused if a replacement is recreated.

        Args:
            draft_id: Local draft ID to discard.

        Returns:
            draft_id, installation_completion_id and discarded true.
        """
        try:
            _require_str(draft_id, "draft_id")
            record = self.config.completion_drafts.get(draft_id)
            if record is None:
                _refuse("DRAFT_NOT_FOUND", "No completion draft {!r} exists.".format(draft_id), "draft_id")
            candidate = self.config.model_copy(deep=True)
            del candidate.completion_drafts[draft_id]
            self.config = candidate
            return {
                "draft_id": record.draft_id,
                "installation_completion_id": record.installation_completion_id,
                "discarded": True,
            }
        except _Refusal as refusal:
            return refusal.payload

    # -- retirement -------------------------------------------------------------------

    @tool
    def retire_installation_completion(
        self,
        installation_completion_id: str,
        reason: Literal["WRONG_EVENT_TIME", "WRONG_SITE", "WRONG_SUBJECT"],
        replacement_installation_completion_id: str,
    ) -> dict:
        """Retire a CURRENT completion for a wrong event time, site or subject and name its replacement.

        The replacement ID must differ from the retired one, must not already be exported, must
        not already be named by another retirement, and must already have an unsent new-ID
        draft. Original wire values are left unchanged; the record becomes RETIRED and is no
        longer current. A CURRENT replacement may itself be retired again, so generations chain.

        Args:
            installation_completion_id: Current exported completion ID to retire; it may be a prior replacement.
            reason: WRONG_EVENT_TIME, WRONG_SITE or WRONG_SUBJECT.
            replacement_installation_completion_id: New completion ID that already has an unsent new-ID draft.

        Returns:
            The retired record with its wire values plus record_state, retirement_reason,
            replaced_by_installation_completion_id, retired_at and exported_at.
        """
        try:
            _require_str(installation_completion_id, "installation_completion_id")
            reason_value = _require_str(reason, "reason")
            if reason_value not in ("WRONG_EVENT_TIME", "WRONG_SITE", "WRONG_SUBJECT"):
                _refuse(
                    "INVALID_RETIREMENT_REASON",
                    "reason must be WRONG_EVENT_TIME, WRONG_SITE or WRONG_SUBJECT; got {!r}.".format(reason_value),
                    "reason",
                )
            _require_str(replacement_installation_completion_id, "replacement_installation_completion_id")
            rows = _completion_rows(self.config, installation_completion_id)
            if not rows:
                _refuse(
                    "COMPLETION_NOT_FOUND",
                    "No exported installation completion {!r} exists.".format(installation_completion_id),
                    "installation_completion_id",
                )
            current = rows[-1]
            if current.record_state != "CURRENT":
                _refuse(
                    "COMPLETION_NOT_CURRENT",
                    "Completion {} version {} is {} and cannot be retired.".format(
                        installation_completion_id, current.version, current.record_state
                    ),
                    "installation_completion_id",
                )
            if replacement_installation_completion_id == installation_completion_id:
                _refuse(
                    "INVALID_REPLACEMENT",
                    "The replacement completion ID must differ from the retired ID {!r}.".format(installation_completion_id),
                    "replacement_installation_completion_id",
                )
            if _completion_rows(self.config, replacement_installation_completion_id):
                _refuse(
                    "REPLACEMENT_ALREADY_EXPORTED",
                    "Completion {!r} has already been exported; the replacement must be a new business ID.".format(
                        replacement_installation_completion_id
                    ),
                    "replacement_installation_completion_id",
                )
            has_draft = any(
                row.installation_completion_id == replacement_installation_completion_id
                and row.base_completion_version is None
                for row in self.config.completion_drafts.values()
            )
            if not has_draft:
                _refuse(
                    "REPLACEMENT_DRAFT_REQUIRED",
                    "Create an unsent new-ID draft for completion {!r} before retiring {}.".format(
                        replacement_installation_completion_id, installation_completion_id
                    ),
                    "replacement_installation_completion_id",
                )
            for row in self.config.installation_completions.values():
                if (
                    row.record_state == "RETIRED"
                    and row.replaced_by_installation_completion_id == replacement_installation_completion_id
                ):
                    _refuse(
                        "REPLACEMENT_ALREADY_ASSIGNED",
                        "Completion {!r} is already named as the replacement for retired {}; a replacement ID may name one retirement, so use a fresh completion ID.".format(
                            replacement_installation_completion_id, row.installation_completion_id
                        ),
                        "replacement_installation_completion_id",
                    )

            candidate = self.config.model_copy(deep=True)
            target = candidate.installation_completions[current.row_key]
            target.record_state = "RETIRED"
            target.retirement_reason = reason_value
            target.replaced_by_installation_completion_id = replacement_installation_completion_id
            target.retired_at = candidate.current_time
            self.config = candidate
            return _completion_row(target)
        except _Refusal as refusal:
            return refusal.payload

    # -- export -----------------------------------------------------------------------

    @tool
    def export_installation_completion(self, draft_id: str) -> dict:
        """Export a draft as the installation-completion wire record for Summit Sign Works.

        Every gate is rechecked against the current order version, current verifications,
        cleared permit conditions, READY readiness and the active crew and lift assignment for
        the actual install date. A same-ID correction bumps the version and names its
        predecessor; a new ID starts at version 1 and names the retired version when it
        replaces one. The consumed draft is removed only on success.

        Args:
            draft_id: Unsent draft ID to validate, consume and export.

        Returns:
            Exactly the twelve installation-completion wire keys, or an error envelope listing
            every blocker with the draft and completion state unchanged.
        """
        try:
            _require_str(draft_id, "draft_id")
            draft = self.config.completion_drafts.get(draft_id)
            if draft is None:
                _refuse("DRAFT_NOT_FOUND", "No completion draft {!r} exists.".format(draft_id), "draft_id")
            order = _current_order(self.config, draft.installation_order_id)
            if order is None:
                _refuse(
                    "ORDER_NOT_FOUND",
                    "No installation order {!r} has been received.".format(draft.installation_order_id),
                    "installation_order_id",
                )
            completed_dt = _parse_ts(draft.completed_at, "completed_at")
            blockers = []
            if draft.installation_order_version != order.version:
                blockers.append(_blocker("DRAFT_STALE_ORDER_VERSION", "installation_order_version"))
            else:
                blockers.extend(_export_blockers(self.config, order, _local_date(completed_dt)))
            blockers.extend(
                _validate_completion_values(
                    self.config,
                    order,
                    completed_dt,
                    draft.sign_condition,
                    draft.photo_refs,
                    [{"item": item.item, "due_date": item.due_date} for item in draft.punch_list],
                    self._now(),
                )
            )
            if blockers:
                _refuse(
                    "GATES_NOT_SATISFIED",
                    "Installation completion {} cannot be exported for order {} version {}.".format(
                        draft.installation_completion_id, order.installation_order_id, order.version
                    ),
                    "draft_id",
                    blockers,
                )

            existing_rows = _completion_rows(self.config, draft.installation_completion_id)
            latest_row = existing_rows[-1] if existing_rows else None
            if draft.base_completion_version is not None:
                if latest_row is None or latest_row.record_state != "CURRENT":
                    _refuse(
                        "COMPLETION_NOT_CURRENT",
                        "Draft {} corrects completion {} version {} but that record is not CURRENT.".format(
                            draft_id,
                            draft.installation_completion_id,
                            draft.base_completion_version,
                        ),
                        "installation_completion_id",
                    )
                if draft.base_completion_version != latest_row.version:
                    _refuse(
                        "BASE_VERSION_MISMATCH",
                        "Draft {} corrects completion {} version {} but the current version is {}.".format(
                            draft_id, draft.installation_completion_id, draft.base_completion_version, latest_row.version
                        ),
                        "installation_completion_id",
                    )
                if _to_ts(latest_row.completed_at) != completed_dt:
                    _refuse(
                        "EVENT_TIME_IMMUTABLE",
                        "Completion {} must keep completed_at {} on a same-ID correction.".format(
                            draft.installation_completion_id, latest_row.completed_at
                        ),
                        "completed_at",
                    )
                if (
                    latest_row.sign_condition == draft.sign_condition
                    and list(latest_row.photo_refs) == list(draft.photo_refs)
                    and _same_punch_list(latest_row.punch_list, draft.punch_list)
                ):
                    _refuse(
                        "NO_COMPLETION_CHANGES",
                        "Draft {} carries no change against completion {} version {}.".format(
                            draft_id, draft.installation_completion_id, latest_row.version
                        ),
                        "draft_id",
                    )
                new_version = latest_row.version + 1
                supersedes = latest_row.version
            else:
                if latest_row is not None:
                    _refuse(
                        "COMPLETION_ID_EXISTS",
                        "Completion {!r} has already been exported; a correction must reuse that ID.".format(
                            draft.installation_completion_id
                        ),
                        "installation_completion_id",
                    )
                naming = [
                    row
                    for row in self.config.installation_completions.values()
                    if row.record_state == "RETIRED"
                    and row.replaced_by_installation_completion_id == draft.installation_completion_id
                ]
                naming.sort(key=lambda row: (row.installation_completion_id, row.version))
                if len(naming) > 1:
                    _refuse(
                        "MULTIPLE_RETIREMENTS_NAME_DRAFT",
                        "More than one retired completion names {!r} as its replacement ({}); a replacement ID may be named by one retirement only.".format(
                            draft.installation_completion_id,
                            ", ".join(row.installation_completion_id for row in naming),
                        ),
                        "installation_completion_id",
                        [_blocker("MULTIPLE_RETIREMENTS_NAME_DRAFT", "installation_completion_id")],
                    )
                retirement = naming[0] if naming else None
                order_generations = [
                    row
                    for row in self.config.installation_completions.values()
                    if row.installation_order_id == order.installation_order_id
                ]
                if retirement is None and order_generations:
                    _refuse(
                        "ORDER_ALREADY_HAS_COMPLETION",
                        "Installation order {} already has completion generations ({}); a fresh completion ID can only be exported after the current completion is retired to it.".format(
                            order.installation_order_id,
                            ", ".join(row.installation_completion_id for row in order_generations),
                        ),
                        "installation_completion_id",
                        [_blocker("ORDER_ALREADY_HAS_COMPLETION", "installation_completion_id")],
                    )
                blocked_by_current = [row for row in order_generations if row.record_state == "CURRENT"]
                if blocked_by_current:
                    _refuse(
                        "CURRENT_COMPLETION_EXISTS",
                        "Installation order {} already has current completion {}; retire it before exporting a new completion ID.".format(
                            order.installation_order_id, blocked_by_current[0].installation_completion_id
                        ),
                        "installation_completion_id",
                        [_blocker("CURRENT_COMPLETION_EXISTS", "installation_completion_id")],
                    )
                new_version = 1
                supersedes = retirement.version if retirement is not None else None

            candidate = self.config.model_copy(deep=True)
            for row in candidate.installation_completions.values():
                if (
                    row.installation_completion_id == draft.installation_completion_id
                    and row.record_state == "CURRENT"
                ):
                    row.record_state = "SUPERSEDED_VERSION"
            record = InstallationCompletion(
                row_key="{}#{}".format(draft.installation_completion_id, new_version),
                installation_completion_id=draft.installation_completion_id,
                version=new_version,
                status="COMPLETED",
                installation_order_id=order.installation_order_id,
                installation_order_version=order.version,
                permit_decision_id=order.permit_decision_id,
                permit_decision_version=order.permit_decision_version,
                completed_at=draft.completed_at,
                sign_condition=draft.sign_condition,
                photo_refs=list(draft.photo_refs),
                punch_list=[PunchListItem(item=item.item, due_date=item.due_date) for item in draft.punch_list],
                supersedes_version=supersedes,
                exported_at=candidate.current_time,
                record_state="CURRENT",
                retirement_reason=None,
                replaced_by_installation_completion_id=None,
                retired_at=None,
            )
            candidate.installation_completions[record.row_key] = record
            del candidate.completion_drafts[draft_id]
            self.config = candidate
            return _completion_wire(record)
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_installation_completions(
        self,
        installation_completion_id: Optional[str] = None,
        installation_order_id: Optional[str] = None,
        current_only: Optional[bool] = False,
        page: Optional[int] = 1,
        per_page: Optional[int] = 50,
    ) -> dict:
        """List exported completion versions, same-ID correction chains and new-ID retirements.

        Read-only. Every retained version is returned unless current_only is true; retired
        records keep status COMPLETED and are distinguished by record_state RETIRED.

        Args:
            installation_completion_id: Optional completion business ID filter.
            installation_order_id: Optional installation order ID filter.
            current_only: When true, return only CURRENT records. Defaults to false.
            page: One-based page number, default 1.
            per_page: Rows per page, default 50, maximum 200.

        Returns:
            installation_completions rows (twelve wire keys plus local record state), page, per_page and total.
        """
        try:
            if installation_completion_id is not None:
                _require_str(installation_completion_id, "installation_completion_id")
            if installation_order_id is not None:
                _require_str(installation_order_id, "installation_order_id")
            if current_only is None:
                current_only = False
            _require_bool(current_only, "current_only")
            if page is None:
                page = 1
            if per_page is None:
                per_page = 50
            _require_int(page, "page", 1)
            _require_int(per_page, "per_page", 1)
            if per_page > 200:
                _refuse("INVALID_ARGUMENT", "per_page must be at most 200; got {}.".format(per_page), "per_page")
            rows = list(self.config.installation_completions.values())
            if installation_completion_id is not None:
                rows = [row for row in rows if row.installation_completion_id == installation_completion_id]
            if installation_order_id is not None:
                rows = [row for row in rows if row.installation_order_id == installation_order_id]
            if current_only:
                rows = [row for row in rows if row.record_state == "CURRENT"]
            rows.sort(key=lambda row: (row.installation_completion_id, row.version))
            total = len(rows)
            start = (page - 1) * per_page
            window = rows[start:start + per_page]
            return {
                "installation_completions": [_completion_row(row) for row in window],
                "page": page,
                "per_page": per_page,
                "total": total,
            }
        except _Refusal as refusal:
            return refusal.payload

    # -- reference data ---------------------------------------------------------------

    @tool
    def list_reference_data(self) -> dict:
        """List the seeded crews, MEWPs, punch-item codes, site identity and season window.

        Read-only. Use the crew and lift IDs when scheduling and the punch-item codes when
        building a completion punch list.

        Args:
            None.

        Returns:
            crews, mewps, punch_item_codes, site and season reference records.
        """
        crews = []
        for key in sorted(self.config.crews.keys()):
            crew = self.config.crews[key]
            crews.append(
                {
                    "crew_id": crew.crew_id,
                    "member_count": crew.member_count,
                    "ccb_licensed": crew.ccb_licensed,
                    "lift_classes_trained": list(crew.lift_classes_trained),
                    "status": crew.status,
                }
            )
        mewps = []
        for key in sorted(self.config.mewps.keys()):
            lift = self.config.mewps[key]
            mewps.append(
                {
                    "lift_id": lift.lift_id,
                    "lift_class": lift.lift_class,
                    "status": lift.status,
                    "pre_use_inspection_on": lift.pre_use_inspection_on,
                    "frequent_inspection_due": lift.frequent_inspection_due,
                }
            )
        return {
            "crews": crews,
            "mewps": mewps,
            "punch_item_codes": sorted(self.config.punch_item_codes.keys()),
            "site": {
                "site_id": self.config.site.site_id,
                "name": self.config.site.name,
                "address": self.config.site.address,
                "jurisdiction_id": self.config.site.jurisdiction_id,
                "time_zone": self.config.site.time_zone,
            },
            "season": {
                "start_date": self.config.season.start_date,
                "end_date": self.config.season.end_date,
            },
        }

    # -- shared validation helpers ----------------------------------------------------

    def _require_current_order(self, installation_order_id, installation_order_version):
        _require_str(installation_order_id, "installation_order_id")
        installation_order_version = _require_int(installation_order_version, "installation_order_version", 1)
        order = _current_order(self.config, installation_order_id)
        if order is None:
            _refuse(
                "ORDER_NOT_FOUND",
                "No installation order {!r} has been received.".format(installation_order_id),
                "installation_order_id",
            )
        if installation_order_version != order.version:
            _refuse(
                "ORDER_VERSION_NOT_CURRENT",
                "Installation order {} version {} is not current; the current version is {}.".format(
                    installation_order_id, installation_order_version, order.version
                ),
                "installation_order_version",
            )
        return order, installation_order_version


def _validate_photos(photo_refs):
    if not isinstance(photo_refs, list):
        _refuse("INVALID_ARGUMENT", "photo_refs must be an array of photo reference strings.", "photo_refs")
    if not photo_refs:
        _refuse("PHOTO_REFS_REQUIRED", "photo_refs must contain at least one photo reference.", "photo_refs")
    for ref in photo_refs:
        if not isinstance(ref, str) or not ref:
            _refuse("INVALID_PHOTO_REF", "Each photo_refs entry must be a non-empty string; got {!r}.".format(ref), "photo_refs")


def _validate_punch_shape(punch_list):
    if not isinstance(punch_list, list):
        _refuse("INVALID_ARGUMENT", "punch_list must be an array of objects with item and due_date keys.", "punch_list")
    for entry in punch_list:
        if not isinstance(entry, dict):
            _refuse("INVALID_PUNCH_ITEM", "Each punch_list entry must be an object with item and due_date keys.", "punch_list")
        item = entry.get("item")
        due = entry.get("due_date")
        if not isinstance(item, str) or not item:
            _refuse("INVALID_PUNCH_ITEM", "Each punch_list entry needs a non-empty string item code.", "punch_list")
        if not isinstance(due, str):
            _refuse("INVALID_PUNCH_DUE_DATE", "Each punch_list entry needs a due_date string in YYYY-MM-DD form.", "punch_list")


DATABASE_SCHEMA = [
    Crew,
    Mewp,
    PunchItemCode,
    PunchListItem,
    ConditionClearance,
    SiteReference,
    SeasonReference,
    InstallationOrder,
    PermitDecisionVerification,
    ElectricalCompletionVerification,
    SiteReadinessAssessment,
    InstallationSchedule,
    InstallationCompletionDraft,
    InstallationCompletion,
    MainModel,
]

TOOL_CLASS = ApexSignInstall
