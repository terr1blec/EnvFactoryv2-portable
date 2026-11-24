"""AlpineInstallation — field-supervisor console for the CedarWorks millwork installer.

Alpine Installation imports CedarWorks Millwork installation and warranty service work
orders, schedules crews, records site readiness, delivery custody, punch evidence and
service visits, and exports versioned installation completions (to Highwood Builders and
CedarWorks Millwork) and service completions (to CedarWorks Millwork).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - zoneinfo is available on the supported runtime
    from zoneinfo import ZoneInfo

    _DENVER_TZ = ZoneInfo("America/Denver")
except Exception:  # pragma: no cover
    _DENVER_TZ = None

_DENVER_FALLBACK = timezone(timedelta(hours=-6))

# --------------------------------------------------------------------------- vocabularies

CheckCode = Literal[
    "FIELD_DIMENSIONS_VERIFIED",
    "AREA_SECURED_AND_ACCESSIBLE",
    "BLOCKING_BACKING_INSTALLED",
    "WALL_CEILING_SUBSTRATE_COMPLETE",
    "FLOOR_PROTECTION_IN_PLACE",
    "HVAC_OPERATING_AND_STABLE",
    "TEMP_RH_WITHIN_SPEC",
    "POWER_AND_LIGHTING_AVAILABLE",
    "DELIVERY_PATH_CLEAR",
]

PunchCategory = Literal[
    "ADJUSTMENT",
    "ALIGNMENT",
    "HARDWARE",
    "FINISH_TOUCHUP",
    "SEAM_OR_JOINT",
    "DAMAGE_OR_CLEANING",
]

FindingCode = Literal[
    "DOOR_BINDING",
    "SEAM_SEPARATION",
    "HARDWARE_FAILURE",
    "FINISH_WEAR",
    "PANEL_EDGE_FAILURE",
]

READINESS_CODES: List[tuple] = [
    ("FIELD_DIMENSIONS_VERIFIED", True),
    ("AREA_SECURED_AND_ACCESSIBLE", True),
    ("BLOCKING_BACKING_INSTALLED", True),
    ("WALL_CEILING_SUBSTRATE_COMPLETE", True),
    ("FLOOR_PROTECTION_IN_PLACE", True),
    ("HVAC_OPERATING_AND_STABLE", True),
    ("TEMP_RH_WITHIN_SPEC", True),
    ("POWER_AND_LIGHTING_AVAILABLE", False),
    ("DELIVERY_PATH_CLEAR", False),
]
ALL_CHECK_CODES = tuple(code for code, _mandatory in READINESS_CODES)
MANDATORY_CHECK_CODES = tuple(code for code, mandatory in READINESS_CODES if mandatory)
PUNCH_CATEGORIES = (
    "ADJUSTMENT",
    "ALIGNMENT",
    "HARDWARE",
    "FINISH_TOUCHUP",
    "SEAM_OR_JOINT",
    "DAMAGE_OR_CLEANING",
)
FINDING_CODES = (
    "DOOR_BINDING",
    "SEAM_SEPARATION",
    "HARDWARE_FAILURE",
    "FINISH_WEAR",
    "PANEL_EDGE_FAILURE",
)
INSTALLER_PARTY_ID = "ALP-009"
INSTALLATION_RECIPIENTS = ["HighwoodBuilders", "CedarWorksMillwork"]
SERVICE_RECIPIENTS = ["CedarWorksMillwork"]


# --------------------------------------------------------------------------- refusals


class _ToolError(Exception):
    """A controlled refusal that leaves state untouched."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def response(self) -> dict:
        return {
            "success": False,
            "error": {"code": self.code, "message": self.message, "field": self.field},
        }


# --------------------------------------------------------------------------- primitives


def _req_str(value, field: str) -> str:
    if not isinstance(value, str):
        raise _ToolError("VALIDATION_ERROR", f"{field} must be a string.", field)
    if not value.strip():
        raise _ToolError("VALIDATION_ERROR", f"{field} must be a non-empty string.", field)
    return value


def _req_int(value, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _ToolError("VALIDATION_ERROR", f"{field} must be an integer.", field)
    return value


def _req_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _ToolError("VALIDATION_ERROR", f"{field} must be a boolean.", field)
    return value


def _req_number(value, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _ToolError("VALIDATION_ERROR", f"{field} must be a number.", field)
    number = float(value)
    if number != number or number in (float("inf"), float("-inf")):
        raise _ToolError("VALIDATION_ERROR", f"{field} must be a finite number.", field)
    return number


def _req_enum(value, allowed, field: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise _ToolError(
            "VALIDATION_ERROR", f"{field} must be one of {', '.join(allowed)}.", field
        )
    return value


def _req_hours(value, field: str) -> float:
    number = _req_number(value, field)
    hours = Decimal(str(number))
    if hours <= 0 or hours > 24:
        raise _ToolError(
            "VALIDATION_ERROR",
            f"{field} must be greater than 0 and at most 24 decimal hours; got {number}.",
            field,
        )
    return float(hours)


def _req_money(value, field: str) -> float:
    number = _req_number(value, field)
    amount = Decimal(str(round(number, 6)))
    if amount < 0:
        raise _ToolError(
            "VALIDATION_ERROR", f"{field} must be zero or greater; got {number}.", field
        )
    quantized = amount.quantize(Decimal("0.01"))
    if amount != quantized:
        raise _ToolError(
            "VALIDATION_ERROR",
            f"{field} must be a two-decimal USD amount; got {number}.",
            field,
        )
    return float(quantized)


def _parse_instant(value, field: str) -> datetime:
    if not isinstance(value, str):
        raise _ToolError(
            "VALIDATION_ERROR",
            f"{field} must be a timezone-aware ISO 8601 instant string.",
            field,
        )
    text = value.strip()
    if not text:
        raise _ToolError(
            "VALIDATION_ERROR", f"{field} must be a non-empty ISO 8601 instant.", field
        )
    candidate = text[:-1] + "+00:00" if text[-1] in ("Z", "z") else text
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        raise _ToolError(
            "VALIDATION_ERROR",
            f"{field} must be an ISO 8601 instant such as 2026-07-24T16:00:00Z; got {value!r}.",
            field,
        )
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise _ToolError(
            "VALIDATION_ERROR", f"{field} must include a timezone offset; got {value!r}.", field
        )
    return parsed


def _parse_date(value, field: str) -> date:
    if not isinstance(value, str):
        raise _ToolError("VALIDATION_ERROR", f"{field} must be an ISO 8601 date string.", field)
    try:
        parsed = date.fromisoformat(value.strip())
    except ValueError:
        raise _ToolError(
            "VALIDATION_ERROR",
            f"{field} must be an ISO 8601 calendar date (YYYY-MM-DD) in America/Denver; got {value!r}.",
            field,
        )
    return parsed


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _denver_date(moment: datetime) -> date:
    if _DENVER_TZ is not None:
        return moment.astimezone(_DENVER_TZ).date()
    return moment.astimezone(_DENVER_FALLBACK).date()


# --------------------------------------------------------------------------- reference data


class ReferenceParty(BaseModel):
    party_id: str = Field(description="Ecosystem party identifier, e.g. ALP-009.")
    name: str = Field(description="Party display name.")
    role: Literal["MANUFACTURER", "REP", "ARCHITECT", "GENERAL_CONTRACTOR", "INSTALLER"] = Field(
        description="Party role in the CedarWorks network."
    )


class ProjectReference(BaseModel):
    account_id: str = Field(default="CW-0142", description="Account ID owned by the manufacturer.")
    account_name: str = Field(default="Glacier Ridge Lodge", description="Account display name.")
    opportunity_id: str = Field(
        default="OPP-2026-0017", description="Opportunity ID owned by the manufacturer."
    )
    project_name: str = Field(
        default="Glacier Ridge Lodge Public Spaces Renovation", description="Project name."
    )
    site_address: str = Field(
        default="2450 Big Mountain Road, Whitefish, MT 59937", description="Project site address."
    )
    manufacturer_facility_id: str = Field(
        default="CWM-KAL-01", description="CedarWorks Millwork Kalispell facility ID."
    )
    time_zone: str = Field(default="America/Denver", description="IANA time zone for all calendar dates.")


class Crew(BaseModel):
    crew_id: str = Field(description="Crew identifier, e.g. ALP-CREW-01.")
    name: str = Field(description="Crew display name.")
    lead_installer_id: str = Field(description="Installer ID of the crew lead.")
    active: bool = Field(default=True, description="Whether the crew may be scheduled.")


class Installer(BaseModel):
    installer_id: str = Field(description="Installer identifier, e.g. INS-104.")
    name: str = Field(description="Installer display name.")
    role: Literal["LEAD", "JOURNEYMAN", "APPRENTICE"] = Field(description="Installer role.")
    crew_id: str = Field(description="Crew the installer belongs to.")
    active: bool = Field(default=True, description="Whether the installer may be scheduled.")


class ReadinessCode(BaseModel):
    check_code: CheckCode = Field(description="Readiness checklist code.")
    mandatory: bool = Field(description="True when the code must be present and PASS to export.")


class ReferenceCatalog(BaseModel):
    parties: List[ReferenceParty] = Field(
        default_factory=list, description="Ecosystem parties Alpine cites."
    )
    project: ProjectReference = Field(
        default_factory=ProjectReference, description="Fixed project and site reference."
    )
    crews: List[Crew] = Field(default_factory=list, description="Alpine crew roster.")
    installers: List[Installer] = Field(default_factory=list, description="Alpine installer roster.")
    readiness_codes: List[ReadinessCode] = Field(
        default_factory=list, description="Site readiness checklist catalog."
    )
    punch_categories: List[PunchCategory] = Field(
        default_factory=list, description="Local punch-item classification catalog."
    )
    service_finding_codes: List[FindingCode] = Field(
        default_factory=list, description="Local service finding classification catalog."
    )


def _default_reference() -> ReferenceCatalog:
    return ReferenceCatalog(
        parties=[
            ReferenceParty(party_id="CWM-001", name="CedarWorks Millwork", role="MANUFACTURER"),
            ReferenceParty(party_id="NRG-004", name="Northridge Rep Group", role="REP"),
            ReferenceParty(party_id="GDS-014", name="Glacier Design Studio", role="ARCHITECT"),
            ReferenceParty(party_id="HWB-021", name="Highwood Builders", role="GENERAL_CONTRACTOR"),
            ReferenceParty(party_id="ALP-009", name="Alpine Installation", role="INSTALLER"),
        ],
        project=ProjectReference(),
        crews=[
            Crew(
                crew_id="ALP-CREW-01",
                name="Crew A - casework & paneling",
                lead_installer_id="INS-104",
                active=True,
            ),
            Crew(
                crew_id="ALP-CREW-02",
                name="Crew B - service/repair",
                lead_installer_id="INS-207",
                active=True,
            ),
        ],
        installers=[
            Installer(
                installer_id="INS-104",
                name="Installer INS-104",
                role="LEAD",
                crew_id="ALP-CREW-01",
                active=True,
            ),
            Installer(
                installer_id="INS-118",
                name="Installer INS-118",
                role="JOURNEYMAN",
                crew_id="ALP-CREW-01",
                active=True,
            ),
            Installer(
                installer_id="INS-121",
                name="Installer INS-121",
                role="JOURNEYMAN",
                crew_id="ALP-CREW-01",
                active=True,
            ),
            Installer(
                installer_id="INS-133",
                name="Installer INS-133",
                role="APPRENTICE",
                crew_id="ALP-CREW-01",
                active=True,
            ),
            Installer(
                installer_id="INS-207",
                name="Installer INS-207",
                role="LEAD",
                crew_id="ALP-CREW-02",
                active=True,
            ),
            Installer(
                installer_id="INS-214",
                name="Installer INS-214",
                role="JOURNEYMAN",
                crew_id="ALP-CREW-02",
                active=True,
            ),
        ],
        readiness_codes=[
            ReadinessCode(check_code=code, mandatory=mandatory) for code, mandatory in READINESS_CODES
        ],
        punch_categories=list(PUNCH_CATEGORIES),
        service_finding_codes=list(FINDING_CODES),
    )


# --------------------------------------------------------------------------- state models


class InstallationWorkOrderVersion(BaseModel):
    work_order_id: str = Field(description="CedarWorks installation work-order business ID.")
    version: int = Field(ge=1, description="Positive version number; highest version is current.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Immediately preceding version; null only for version 1."
    )
    status: Literal["ISSUED", "CANCELLED"] = Field(
        description="ISSUED authorizes Alpine activity; CANCELLED is terminal for authorization."
    )
    order_id: str = Field(description="CedarWorks sales-order ID cited by the producer.")
    opportunity_id: str = Field(description="Opportunity ID cited by the producer.")
    submittal_review_id: str = Field(description="Submittal-review ID cited by the producer.")
    submittal_review_version: int = Field(ge=1, description="Version of the cited submittal review.")
    site_address: str = Field(description="Project site address copied verbatim.")
    scope_summary: str = Field(description="Scope text copied verbatim.")
    scheduled_start: str = Field(description="America/Denver date of the authorized window start.")
    scheduled_end: str = Field(description="America/Denver date of the authorized window end.")
    site_contact: str = Field(description="Site contact text copied verbatim.")
    received_at: str = Field(description="Local receipt instant (timezone-aware ISO 8601).")
    is_current: bool = Field(default=True, description="True only for the highest stored version.")
    superseded_by_version: Optional[int] = Field(
        default=None, description="Version that superseded this row, null when current."
    )


class ServiceWorkOrderVersion(BaseModel):
    service_work_order_id: str = Field(description="CedarWorks service work-order business ID.")
    version: int = Field(ge=1, description="Positive version number; highest version is current.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Immediately preceding version; null only for version 1."
    )
    status: Literal["ISSUED", "CANCELLED"] = Field(
        description="ISSUED authorizes Alpine service activity; CANCELLED is terminal."
    )
    claim_id: str = Field(description="Warranty-claim ID cited by the producer.")
    claim_version: int = Field(ge=1, description="Version of the cited warranty claim.")
    order_id: str = Field(description="Sales-order ID cited by the producer.")
    opportunity_id: str = Field(description="Opportunity ID cited by the producer.")
    issue_summary: str = Field(description="Service issue text copied verbatim.")
    reported_at: str = Field(description="Instant the issue was reported (timezone-aware ISO 8601).")
    response_due: str = Field(description="America/Denver date of the promised response deadline.")
    priority: Literal["STANDARD", "URGENT", "SAFETY"] = Field(description="Service priority.")
    received_at: str = Field(description="Local receipt instant (timezone-aware ISO 8601).")
    is_current: bool = Field(default=True, description="True only for the highest stored version.")
    superseded_by_version: Optional[int] = Field(
        default=None, description="Version that superseded this row, null when current."
    )


class CrewAssignment(BaseModel):
    crew_assignment_id: str = Field(description="Local crew-assignment ID.")
    work_order_id: str = Field(description="Installation work-order ID being scheduled.")
    work_order_version: int = Field(ge=1, description="Work-order version relied on.")
    crew_id: str = Field(description="Crew ID from the reference roster.")
    installer_ids: List[str] = Field(description="Installer IDs assigned from that crew.")
    crew_size: int = Field(ge=1, description="Derived count of installer_ids.")
    start_date: str = Field(description="America/Denver date of assignment start.")
    end_date: str = Field(description="America/Denver date of assignment end, inclusive.")
    status: Literal["SCHEDULED", "CANCELLED"] = Field(description="Assignment status.")
    cancel_reason: Optional[str] = Field(default=None, description="Reason retained on cancellation.")
    created_at: str = Field(description="Creation instant (timezone-aware ISO 8601).")
    cancelled_at: Optional[str] = Field(default=None, description="Cancellation instant, or null.")


class ReadinessItem(BaseModel):
    check_code: CheckCode = Field(description="Readiness checklist code.")
    result: Literal["PASS", "FAIL"] = Field(description="Field result for the code.")
    note: Optional[str] = Field(default=None, description="Optional note for the code.")


class SiteReadinessRecord(BaseModel):
    readiness_id: str = Field(description="Local readiness-record ID.")
    work_order_id: str = Field(description="Installation work-order ID checked.")
    work_order_version: int = Field(ge=1, description="Work-order version checked.")
    checked_at: str = Field(description="Check instant (timezone-aware ISO 8601).")
    checked_by: str = Field(description="Field person who performed the check.")
    items: List[ReadinessItem] = Field(description="Checklist results for this check event.")
    all_mandatory_pass: bool = Field(
        default=False, description="Derived true only when every mandatory code is present and PASS."
    )
    note: Optional[str] = Field(default=None, description="Optional overall readiness note.")


class MillworkDeliveryReceipt(BaseModel):
    receipt_id: str = Field(description="Local delivery-receipt ID.")
    work_order_id: str = Field(description="Installation work-order ID received against.")
    work_order_version: int = Field(ge=1, description="Work-order version received against.")
    delivered_at: str = Field(description="Delivery instant (timezone-aware ISO 8601).")
    received_by: str = Field(description="Alpine receiver.")
    carrier_or_driver: str = Field(description="Carrier or driver text from the delivery paperwork.")
    piece_count: int = Field(ge=1, description="Integer piece count delivered.")
    condition: Literal["ACCEPTED", "ACCEPTED_WITH_DAMAGE"] = Field(
        description="Delivery condition recorded on the paperwork."
    )
    damage_note: Optional[str] = Field(
        default=None, description="Damage description; required for ACCEPTED_WITH_DAMAGE, else null."
    )
    signed_pod_ref: str = Field(description="Signed delivery-document reference.")


class PunchItem(BaseModel):
    punch_item_id: str = Field(description="Local punch-item ID.")
    work_order_id: str = Field(description="Installation work-order ID; not version-scoped.")
    category: PunchCategory = Field(description="Local punch classification.")
    location: str = Field(description="Location description on the project.")
    description: str = Field(description="Defect description used in the derived punch summary.")
    status: Literal["OPEN", "CLOSED", "VOID"] = Field(description="Punch-item status.")
    recorded_at: str = Field(description="Recording instant (timezone-aware ISO 8601).")
    recorded_by: str = Field(description="Alpine recorder.")
    closed_at: Optional[str] = Field(default=None, description="Closed instant, or null.")
    close_note: Optional[str] = Field(default=None, description="Closeout note, or null.")
    voided_at: Optional[str] = Field(default=None, description="Voiding instant, or null.")
    void_note: Optional[str] = Field(default=None, description="Reason the item was voided, or null.")


class InstallationCompletion(BaseModel):
    completion_id: str = Field(description="Installation completion business ID.")
    version: int = Field(ge=1, description="1 for a fresh ID, otherwise current sent version plus 1.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Immediately preceding version; null for version 1."
    )
    status: Literal["COMPLETE", "COMPLETE_WITH_PUNCH", "INCOMPLETE"] = Field(
        description="Completion status exported on the wire."
    )
    work_order_id: str = Field(description="Installation work-order ID completed.")
    work_order_version: int = Field(ge=1, description="Work-order version relied on.")
    completed_at: str = Field(
        description="Completion instant (timezone-aware ISO 8601); preserved for non-temporal corrections."
    )
    punch_list_count: Optional[int] = Field(
        default=None, description="Derived at export from OPEN punch items; null in draft."
    )
    punch_summary: Optional[str] = Field(
        default=None, description="Derived at export; null exactly when punch_list_count is 0."
    )
    installed_by: Optional[str] = Field(
        default=None, description="Forced to ALP-009 at export; null in draft."
    )
    is_draft: bool = Field(default=True, description="True for an unsent draft.")
    exported_at: Optional[str] = Field(default=None, description="Export instant, or null for a draft.")
    recipient_copies: List[str] = Field(
        default_factory=list, description="Empty for a draft; recipient member names for a sent version."
    )
    retired_at: Optional[str] = Field(default=None, description="Wrong-ID retirement instant, or null.")
    replacement_completion_id: Optional[str] = Field(
        default=None, description="New completion ID that replaced this wrong-ID record, or null."
    )
    retire_reason: Optional[str] = Field(default=None, description="Local retirement reason, or null.")
    is_current: bool = Field(
        default=False, description="Derived true for the highest non-retired sent version of the ID."
    )
    created_at: str = Field(description="Draft creation instant (timezone-aware ISO 8601).")
    updated_at: str = Field(description="Last draft replacement or export instant.")


class ServiceVisit(BaseModel):
    visit_id: str = Field(description="Local service-visit ID.")
    service_work_order_id: str = Field(description="Service work-order ID attended.")
    service_work_order_version: int = Field(ge=1, description="Service work-order version attended.")
    visit_date: str = Field(description="America/Denver calendar date of the visit.")
    technician_ids: List[str] = Field(description="Active Alpine installer IDs who attended.")
    arrival_note: str = Field(description="Arrival and site-access note.")
    findings: str = Field(description="Free-text condition findings from the visit.")
    finding_codes: List[FindingCode] = Field(description="Local finding classification codes.")
    actions_taken: str = Field(description="Work performed during the visit.")
    labor_hours: float = Field(gt=0, le=24, description="Decimal labor hours, greater than 0, at most 24.")
    parts_used_note: Optional[str] = Field(default=None, description="Optional parts used note.")
    past_response_due: bool = Field(
        default=False, description="Derived true when visit_date is after the work order response_due."
    )


class ServiceCompletion(BaseModel):
    service_completion_id: str = Field(description="Service completion business ID.")
    version: int = Field(ge=1, description="1 for a fresh ID, otherwise current sent version plus 1.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Immediately preceding version; null for version 1."
    )
    status: Literal["RESOLVED", "PARTS_PENDING", "ESCALATED"] = Field(
        description="Service outcome exported on the wire."
    )
    service_work_order_id: str = Field(description="Service work-order ID completed.")
    service_work_order_version: int = Field(ge=1, description="Service work-order version relied on.")
    resolved_at: str = Field(
        description="Resolution instant (timezone-aware ISO 8601); preserved for non-temporal corrections."
    )
    resolution_summary: str = Field(description="Required non-empty summary of service work performed.")
    labor_hours: float = Field(gt=0, le=24, description="Decimal labor hours, greater than 0, at most 24.")
    parts_cost: float = Field(ge=0, description="Two-decimal USD parts cost.")
    currency: Literal["USD"] = Field(default="USD", description="Fixed USD currency.")
    is_draft: bool = Field(default=True, description="True for an unsent draft.")
    exported_at: Optional[str] = Field(default=None, description="Export instant, or null for a draft.")
    recipient_copies: List[str] = Field(
        default_factory=list, description="Empty for a draft; recipient member names for a sent version."
    )
    retired_at: Optional[str] = Field(default=None, description="Wrong-ID retirement instant, or null.")
    replacement_service_completion_id: Optional[str] = Field(
        default=None, description="New service completion ID that replaced this record, or null."
    )
    retire_reason: Optional[str] = Field(default=None, description="Local retirement reason, or null.")
    is_current: bool = Field(
        default=False, description="Derived true for the highest non-retired sent version of the ID."
    )
    created_at: str = Field(description="Draft creation instant (timezone-aware ISO 8601).")
    updated_at: str = Field(description="Last draft replacement or export instant.")


class AlpineInstallationState(BaseModel):
    """Complete Alpine Installation state: received work orders, field evidence and completions."""

    current_time: str = Field(
        default="2026-04-06T15:00:00+00:00",
        description="Runtime-owned clock; every new record is stamped from it.",
    )
    reference: ReferenceCatalog = Field(
        default_factory=_default_reference, description="Read-only local reference catalog."
    )
    installation_work_orders: Dict[str, InstallationWorkOrderVersion] = Field(
        default_factory=dict,
        description="Received installation work-order versions keyed by '<work_order_id>:<version>'.",
    )
    service_work_orders: Dict[str, ServiceWorkOrderVersion] = Field(
        default_factory=dict,
        description="Received service work-order versions keyed by '<service_work_order_id>:<version>'.",
    )
    crew_assignments: Dict[str, CrewAssignment] = Field(
        default_factory=dict, description="Crew assignments keyed by crew_assignment_id."
    )
    readiness_records: Dict[str, SiteReadinessRecord] = Field(
        default_factory=dict, description="Site readiness records keyed by readiness_id."
    )
    delivery_receipts: Dict[str, MillworkDeliveryReceipt] = Field(
        default_factory=dict, description="Signed site delivery receipts keyed by receipt_id."
    )
    punch_items: Dict[str, PunchItem] = Field(
        default_factory=dict, description="Punch items keyed by punch_item_id."
    )
    installation_completion_drafts: Dict[str, InstallationCompletion] = Field(
        default_factory=dict, description="Unsent installation completion drafts keyed by completion_id."
    )
    installation_completions: Dict[str, InstallationCompletion] = Field(
        default_factory=dict,
        description="Sent installation completion versions keyed by '<completion_id>:<version>'.",
    )
    service_visits: Dict[str, ServiceVisit] = Field(
        default_factory=dict, description="Warranty service visits keyed by visit_id."
    )
    service_completion_drafts: Dict[str, ServiceCompletion] = Field(
        default_factory=dict, description="Unsent service completion drafts keyed by service_completion_id."
    )
    service_completions: Dict[str, ServiceCompletion] = Field(
        default_factory=dict,
        description="Sent service completion versions keyed by '<service_completion_id>:<version>'.",
    )
    crew_assignment_seq: int = Field(default=0, ge=0, description="Last issued crew-assignment number.")
    readiness_seq: int = Field(default=0, ge=0, description="Last issued readiness-record number.")
    delivery_seq: int = Field(default=0, ge=0, description="Last issued delivery-receipt number.")
    punch_seq: int = Field(default=0, ge=0, description="Last issued punch-item number.")
    visit_seq: int = Field(default=0, ge=0, description="Last issued service-visit number.")


# --------------------------------------------------------------------------- authoring policy

AUTHORING_POLICY = {
    "seed": [
        "/installation_work_orders",
        "/service_work_orders",
        "/crew_assignments",
        "/readiness_records",
        "/delivery_receipts",
        "/punch_items",
        "/installation_completion_drafts",
        "/installation_completions",
        "/service_visits",
        "/service_completion_drafts",
        "/service_completions",
    ],
    "advance": [
        "/installation_work_orders",
        "/service_work_orders",
    ],
    "protected": [
        "/reference",
    ],
    "collections": {
        "/crew_assignments": {
            "key": "crew_assignment_id",
            "counter": "/crew_assignment_seq",
            "counter_prefix": "CA-2026-",
        },
        "/readiness_records": {
            "key": "readiness_id",
            "counter": "/readiness_seq",
            "counter_prefix": "SR-2026-",
        },
        "/delivery_receipts": {
            "key": "receipt_id",
            "counter": "/delivery_seq",
            "counter_prefix": "MR-2026-",
        },
        "/punch_items": {
            "key": "punch_item_id",
            "counter": "/punch_seq",
            "counter_prefix": "PI-2026-",
        },
        "/service_visits": {
            "key": "visit_id",
            "counter": "/visit_seq",
            "counter_prefix": "SV-2026-",
        },
        "/installation_completion_drafts": {"key": "completion_id"},
        "/service_completion_drafts": {"key": "service_completion_id"},
    },
}

_IWO_WIRE_FIELDS = (
    "work_order_id",
    "version",
    "predecessor_version",
    "status",
    "order_id",
    "opportunity_id",
    "submittal_review_id",
    "submittal_review_version",
    "site_address",
    "scope_summary",
    "scheduled_start",
    "scheduled_end",
    "site_contact",
    "received_at",
)
_SWO_WIRE_FIELDS = (
    "service_work_order_id",
    "version",
    "predecessor_version",
    "status",
    "claim_id",
    "claim_version",
    "order_id",
    "opportunity_id",
    "issue_summary",
    "reported_at",
    "response_due",
    "priority",
    "received_at",
)
_IC_FROZEN_FIELDS = (
    "completion_id",
    "version",
    "predecessor_version",
    "status",
    "work_order_id",
    "work_order_version",
    "completed_at",
    "punch_list_count",
    "punch_summary",
    "installed_by",
    "is_draft",
    "exported_at",
    "recipient_copies",
    "created_at",
)
_SC_FROZEN_FIELDS = (
    "service_completion_id",
    "version",
    "predecessor_version",
    "status",
    "service_work_order_id",
    "service_work_order_version",
    "resolved_at",
    "resolution_summary",
    "labor_hours",
    "parts_cost",
    "currency",
    "is_draft",
    "exported_at",
    "recipient_copies",
    "created_at",
)


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate Alpine domain invariants for Seed/Advance authoring (pure, never mutates)."""

    before = before or {}
    after = after or {}
    reference = after.get("reference") or {}
    crews = {row.get("crew_id"): row for row in reference.get("crews") or []}
    installers = {row.get("installer_id"): row for row in reference.get("installers") or []}

    iwos = after.get("installation_work_orders") or {}
    swos = after.get("service_work_orders") or {}
    iwo_keys = set(iwos)
    swo_keys = set(swos)
    iwo_ids = {row.get("work_order_id") for row in iwos.values()}
    swo_ids = {row.get("service_work_order_id") for row in swos.values()}

    for key, rec in (after.get("crew_assignments") or {}).items():
        wo_id, ver = rec.get("work_order_id"), rec.get("work_order_version")
        if f"{wo_id}:{ver}" not in iwo_keys:
            raise ValueError(
                f"crew assignment {key} cites installation work order {wo_id} v{ver}, which is not a "
                f"received version; author that IWO version first (known: {sorted(iwo_keys)})."
            )
        crew_id = rec.get("crew_id")
        if crew_id not in crews:
            raise ValueError(
                f"crew assignment {key} field crew_id={crew_id!r} is not in the crew roster "
                f"{sorted(crews)}."
            )
        ids = rec.get("installer_ids") or []
        if not ids:
            raise ValueError(f"crew assignment {key} field installer_ids must list at least one installer.")
        if rec.get("crew_size") != len(ids):
            raise ValueError(
                f"crew assignment {key} field crew_size={rec.get('crew_size')!r} must equal "
                f"len(installer_ids)={len(ids)}."
            )
        leads = 0
        for installer_id in ids:
            installer = installers.get(installer_id)
            if installer is None:
                raise ValueError(
                    f"crew assignment {key} field installer_ids contains unknown installer "
                    f"{installer_id!r}; known installers: {sorted(installers)}."
                )
            if installer.get("crew_id") != crew_id:
                raise ValueError(
                    f"crew assignment {key} installer {installer_id} belongs to crew "
                    f"{installer.get('crew_id')!r}, not {crew_id!r}."
                )
            if installer.get("role") == "LEAD":
                leads += 1
        if leads < 1:
            raise ValueError(
                f"crew assignment {key} field installer_ids must include at least one installer with "
                f"role LEAD; lead{sorted(i for i, r in installers.items() if r.get('role') == 'LEAD')}."
            )

    for collection, id_field, version_field in (
        ("readiness_records", "work_order_id", "work_order_version"),
        ("delivery_receipts", "work_order_id", "work_order_version"),
    ):
        for key, rec in (after.get(collection) or {}).items():
            wo_id, ver = rec.get(id_field), rec.get(version_field)
            if f"{wo_id}:{ver}" not in iwo_keys:
                raise ValueError(
                    f"{collection[:-1].replace('_', ' ')} {key} cites installation work order "
                    f"{wo_id} v{ver}, which is not a received version; known: {sorted(iwo_keys)}."
                )

    for key, rec in (after.get("punch_items") or {}).items():
        if rec.get("work_order_id") not in iwo_ids:
            raise ValueError(
                f"punch item {key} field work_order_id={rec.get('work_order_id')!r} is not a received "
                f"installation work order; known: {sorted(i for i in iwo_ids if i)}."
            )

    for key, rec in (after.get("service_visits") or {}).items():
        wo_id, ver = rec.get("service_work_order_id"), rec.get("service_work_order_version")
        if f"{wo_id}:{ver}" not in swo_keys:
            raise ValueError(
                f"service visit {key} cites service work order {wo_id} v{ver}, which is not a received "
                f"version; known: {sorted(swo_keys)}."
            )

    for collection, id_field, version_field, label in (
        ("installation_completion_drafts", "work_order_id", "work_order_version", "installation"),
        ("installation_completions", "work_order_id", "work_order_version", "installation"),
        ("service_completion_drafts", "service_work_order_id", "service_work_order_version", "service"),
        ("service_completions", "service_work_order_id", "service_work_order_version", "service"),
    ):
        valid = iwo_keys if label == "installation" else swo_keys
        for key, rec in (after.get(collection) or {}).items():
            wo_id, ver = rec.get(id_field), rec.get(version_field)
            if f"{wo_id}:{ver}" not in valid:
                raise ValueError(
                    f"{label} completion {key} cites {id_field}={wo_id!r} version {ver!r}, which is not "
                    f"a received version; known: {sorted(valid)}."
                )

    for key, previous in (before.get("installation_work_orders") or {}).items():
        current = iwos.get(key)
        if current is None:
            raise ValueError(
                f"received installation work order {key} cannot be deleted; every received version "
                f"stays readable."
            )
        for field in _IWO_WIRE_FIELDS:
            if previous.get(field) != current.get(field):
                raise ValueError(
                    f"received installation work order {key} field {field} is immutable: was "
                    f"{previous.get(field)!r}, would become {current.get(field)!r}."
                )

    for key, previous in (before.get("service_work_orders") or {}).items():
        current = swos.get(key)
        if current is None:
            raise ValueError(
                f"received service work order {key} cannot be deleted; every received version stays "
                f"readable."
            )
        for field in _SWO_WIRE_FIELDS:
            if previous.get(field) != current.get(field):
                raise ValueError(
                    f"received service work order {key} field {field} is immutable: was "
                    f"{previous.get(field)!r}, would become {current.get(field)!r}."
                )

    for collection, fields in (
        ("installation_completions", _IC_FROZEN_FIELDS),
        ("service_completions", _SC_FROZEN_FIELDS),
    ):
        rows = after.get(collection) or {}
        for key, previous in (before.get(collection) or {}).items():
            current = rows.get(key)
            if current is None:
                raise ValueError(
                    f"sent completion {key} cannot be deleted; sent versions stay readable."
                )
            for field in fields:
                if previous.get(field) != current.get(field):
                    raise ValueError(
                        f"sent completion {key} field {field} is immutable: was {previous.get(field)!r}, "
                        f"would become {current.get(field)!r}; issue a new version or a new business ID."
                    )


# --------------------------------------------------------------------------- environment


class AlpineInstallation:
    """Field-supervisor console for Alpine Installation (Glacier Ridge Lodge)."""

    def __init__(self, config: dict) -> None:
        self.config = AlpineInstallationState(**config)

    # ----------------------------------------------------------------- helpers

    def _now_dt(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _now(self) -> str:
        return _iso(self._now_dt())

    def _allocate(self, seq_attr: str, prefix: str, existing) -> str:
        number = getattr(self.config, seq_attr)
        if isinstance(number, bool) or not isinstance(number, int):
            number = 0
        while True:
            number += 1
            candidate = f"{prefix}{number:04d}"
            if candidate not in existing:
                break
        setattr(self.config, seq_attr, number)
        return candidate

    def _iwo_rows(self, work_order_id: str) -> List[InstallationWorkOrderVersion]:
        return [
            row
            for row in self.config.installation_work_orders.values()
            if row.work_order_id == work_order_id
        ]

    def _swo_rows(self, service_work_order_id: str) -> List[ServiceWorkOrderVersion]:
        return [
            row
            for row in self.config.service_work_orders.values()
            if row.service_work_order_id == service_work_order_id
        ]

    def _current_iwo(self, work_order_id: str) -> InstallationWorkOrderVersion:
        rows = self._iwo_rows(work_order_id)
        if not rows:
            raise _ToolError(
                "NOT_FOUND",
                f"No received installation work order {work_order_id}; import the CedarWorks "
                f"installation work order first.",
                "work_order_id",
            )
        return max(rows, key=lambda row: row.version)

    def _current_swo(self, service_work_order_id: str) -> ServiceWorkOrderVersion:
        rows = self._swo_rows(service_work_order_id)
        if not rows:
            raise _ToolError(
                "NOT_FOUND",
                f"No received service work order {service_work_order_id}; import the CedarWorks "
                f"service work order first.",
                "service_work_order_id",
            )
        return max(rows, key=lambda row: row.version)

    def _require_current_issued_iwo(self, work_order_id: str, version: int, field: str):
        current = self._current_iwo(work_order_id)
        if version != current.version:
            raise _ToolError(
                "STATE_CONFLICT",
                f"{work_order_id} v{version} is not current; the current version is "
                f"v{current.version}. Re-point the record to the current version.",
                field,
            )
        if current.status != "ISSUED":
            raise _ToolError(
                "STATE_CONFLICT",
                f"{work_order_id} v{current.version} is CANCELLED and authorizes no new activity; a "
                f"corrected ISSUED work order from CedarWorks Millwork is required.",
                field,
            )
        return current

    def _require_current_issued_swo(self, service_work_order_id: str, version: int, field: str):
        current = self._current_swo(service_work_order_id)
        if version != current.version:
            raise _ToolError(
                "STATE_CONFLICT",
                f"{service_work_order_id} v{version} is not current; the current version is "
                f"v{current.version}. Re-point the record to the current version.",
                field,
            )
        if current.status != "ISSUED":
            raise _ToolError(
                "STATE_CONFLICT",
                f"{service_work_order_id} v{current.version} is CANCELLED and authorizes no new "
                f"activity; a corrected ISSUED work order from CedarWorks Millwork is required.",
                field,
            )
        return current

    # ----------------------------------------------------------------- serializers

    @staticmethod
    def _iwo_out(row: InstallationWorkOrderVersion) -> dict:
        return {
            "work_order_id": row.work_order_id,
            "version": row.version,
            "predecessor_version": row.predecessor_version,
            "status": row.status,
            "order_id": row.order_id,
            "opportunity_id": row.opportunity_id,
            "submittal_review_id": row.submittal_review_id,
            "submittal_review_version": row.submittal_review_version,
            "site_address": row.site_address,
            "scope_summary": row.scope_summary,
            "scheduled_start": row.scheduled_start,
            "scheduled_end": row.scheduled_end,
            "site_contact": row.site_contact,
            "received_at": row.received_at,
            "is_current": row.is_current,
            "superseded_by_version": row.superseded_by_version,
        }

    @staticmethod
    def _swo_out(row: ServiceWorkOrderVersion) -> dict:
        return {
            "service_work_order_id": row.service_work_order_id,
            "version": row.version,
            "predecessor_version": row.predecessor_version,
            "status": row.status,
            "claim_id": row.claim_id,
            "claim_version": row.claim_version,
            "order_id": row.order_id,
            "opportunity_id": row.opportunity_id,
            "issue_summary": row.issue_summary,
            "reported_at": row.reported_at,
            "response_due": row.response_due,
            "priority": row.priority,
            "received_at": row.received_at,
            "is_current": row.is_current,
            "superseded_by_version": row.superseded_by_version,
        }

    @staticmethod
    def _assignment_out(row: CrewAssignment) -> dict:
        return {
            "crew_assignment_id": row.crew_assignment_id,
            "work_order_id": row.work_order_id,
            "work_order_version": row.work_order_version,
            "crew_id": row.crew_id,
            "installer_ids": list(row.installer_ids),
            "crew_size": row.crew_size,
            "start_date": row.start_date,
            "end_date": row.end_date,
            "status": row.status,
            "cancel_reason": row.cancel_reason,
            "created_at": row.created_at,
            "cancelled_at": row.cancelled_at,
        }

    @staticmethod
    def _readiness_out(row: SiteReadinessRecord) -> dict:
        return {
            "readiness_id": row.readiness_id,
            "work_order_id": row.work_order_id,
            "work_order_version": row.work_order_version,
            "checked_at": row.checked_at,
            "checked_by": row.checked_by,
            "items": [
                {"check_code": item.check_code, "result": item.result, "note": item.note}
                for item in row.items
            ],
            "all_mandatory_pass": row.all_mandatory_pass,
            "note": row.note,
        }

    @staticmethod
    def _receipt_out(row: MillworkDeliveryReceipt) -> dict:
        return {
            "receipt_id": row.receipt_id,
            "work_order_id": row.work_order_id,
            "work_order_version": row.work_order_version,
            "delivered_at": row.delivered_at,
            "received_by": row.received_by,
            "carrier_or_driver": row.carrier_or_driver,
            "piece_count": row.piece_count,
            "condition": row.condition,
            "damage_note": row.damage_note,
            "signed_pod_ref": row.signed_pod_ref,
        }

    @staticmethod
    def _punch_out(row: PunchItem) -> dict:
        return {
            "punch_item_id": row.punch_item_id,
            "work_order_id": row.work_order_id,
            "category": row.category,
            "location": row.location,
            "description": row.description,
            "status": row.status,
            "recorded_at": row.recorded_at,
            "recorded_by": row.recorded_by,
            "closed_at": row.closed_at,
            "close_note": row.close_note,
            "voided_at": row.voided_at,
            "void_note": row.void_note,
        }

    @staticmethod
    def _visit_out(row: ServiceVisit) -> dict:
        return {
            "visit_id": row.visit_id,
            "service_work_order_id": row.service_work_order_id,
            "service_work_order_version": row.service_work_order_version,
            "visit_date": row.visit_date,
            "technician_ids": list(row.technician_ids),
            "arrival_note": row.arrival_note,
            "findings": row.findings,
            "finding_codes": list(row.finding_codes),
            "actions_taken": row.actions_taken,
            "labor_hours": row.labor_hours,
            "parts_used_note": row.parts_used_note,
            "past_response_due": row.past_response_due,
        }

    @staticmethod
    def _ic_out(row: InstallationCompletion, is_current: Optional[bool] = None) -> dict:
        return {
            "completion_id": row.completion_id,
            "version": row.version,
            "predecessor_version": row.predecessor_version,
            "status": row.status,
            "work_order_id": row.work_order_id,
            "work_order_version": row.work_order_version,
            "completed_at": row.completed_at,
            "punch_list_count": row.punch_list_count,
            "punch_summary": row.punch_summary,
            "installed_by": row.installed_by,
            "is_draft": row.is_draft,
            "exported_at": row.exported_at,
            "recipient_copies": list(row.recipient_copies),
            "retired_at": row.retired_at,
            "replacement_completion_id": row.replacement_completion_id,
            "retire_reason": row.retire_reason,
            "is_current": row.is_current if is_current is None else is_current,
            "created_at": row.created_at,
            "updated_at": row.updated_at,
        }

    @staticmethod
    def _sc_out(row: ServiceCompletion, is_current: Optional[bool] = None) -> dict:
        return {
            "service_completion_id": row.service_completion_id,
            "version": row.version,
            "predecessor_version": row.predecessor_version,
            "status": row.status,
            "service_work_order_id": row.service_work_order_id,
            "service_work_order_version": row.service_work_order_version,
            "resolved_at": row.resolved_at,
            "resolution_summary": row.resolution_summary,
            "labor_hours": row.labor_hours,
            "parts_cost": row.parts_cost,
            "currency": row.currency,
            "is_draft": row.is_draft,
            "exported_at": row.exported_at,
            "recipient_copies": list(row.recipient_copies),
            "retired_at": row.retired_at,
            "replacement_service_completion_id": row.replacement_service_completion_id,
            "retire_reason": row.retire_reason,
            "is_current": row.is_current if is_current is None else is_current,
            "created_at": row.created_at,
            "updated_at": row.updated_at,
        }

    def _ic_current_versions(self) -> Dict[str, int]:
        best: Dict[str, int] = {}
        for row in self.config.installation_completions.values():
            if row.retired_at is not None:
                continue
            if row.completion_id not in best or row.version > best[row.completion_id]:
                best[row.completion_id] = row.version
        return best

    def _sc_current_versions(self) -> Dict[str, int]:
        best: Dict[str, int] = {}
        for row in self.config.service_completions.values():
            if row.retired_at is not None:
                continue
            if row.service_completion_id not in best or row.version > best[row.service_completion_id]:
                best[row.service_completion_id] = row.version
        return best

    # ----------------------------------------------------------------- work-order intake

    @tool
    def import_installation_work_order(
        self,
        work_order_id: str,
        version: int,
        predecessor_version: Optional[int],
        status: Literal["ISSUED", "CANCELLED"],
        order_id: str,
        opportunity_id: str,
        submittal_review_id: str,
        submittal_review_version: int,
        site_address: str,
        scope_summary: str,
        scheduled_start: str,
        scheduled_end: str,
        site_contact: str,
    ) -> dict:
        """Receive a CedarWorks Millwork installation-work-order version verbatim.

        Accepts the fixed handoff payload. A new work-order ID must arrive as version 1 with a
        null predecessor_version; an existing ID must arrive as current version + 1 citing the
        current version as predecessor_version. Every received version is kept and the highest
        version becomes current; a current CANCELLED version blocks new field activity.

        Args:
            work_order_id: CedarWorks installation work-order ID, e.g. IWO-2026-0056.
            version: Positive version number; currentness is the highest version.
            predecessor_version: Immediately preceding version, null only for version 1.
            status: ISSUED or CANCELLED.
            order_id: CedarWorks sales-order ID cited by the producer.
            opportunity_id: Opportunity ID cited by the producer.
            submittal_review_id: Submittal-review ID cited by the producer.
            submittal_review_version: Version of the cited submittal review.
            site_address: Project site address exactly as produced.
            scope_summary: Scope text exactly as produced.
            scheduled_start: America/Denver date (YYYY-MM-DD) of the authorized window start.
            scheduled_end: America/Denver date (YYYY-MM-DD) of the authorized window end.
            site_contact: Site contact text exactly as produced.

        Returns:
            The stored version with local metadata received_at, is_current and
            superseded_by_version. A duplicate exact import, an out-of-sequence version or a
            conflicting same-version payload returns an error envelope and writes nothing.
        """
        try:
            return self._import_iwo(
                work_order_id,
                version,
                predecessor_version,
                status,
                order_id,
                opportunity_id,
                submittal_review_id,
                submittal_review_version,
                site_address,
                scope_summary,
                scheduled_start,
                scheduled_end,
                site_contact,
            )
        except _ToolError as exc:
            return exc.response()

    def _import_iwo(
        self,
        work_order_id,
        version,
        predecessor_version,
        status,
        order_id,
        opportunity_id,
        submittal_review_id,
        submittal_review_version,
        site_address,
        scope_summary,
        scheduled_start,
        scheduled_end,
        site_contact,
    ) -> dict:
        wo_id = _req_str(work_order_id, "work_order_id")
        ver = _req_int(version, "version")
        if ver < 1:
            raise _ToolError("VALIDATION_ERROR", "version must be a positive integer.", "version")
        pred = None
        if predecessor_version is not None:
            pred = _req_int(predecessor_version, "predecessor_version")
            if pred < 1:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    "predecessor_version must be a positive integer or null.",
                    "predecessor_version",
                )
        state = _req_enum(status, ("ISSUED", "CANCELLED"), "status")
        order = _req_str(order_id, "order_id")
        opportunity = _req_str(opportunity_id, "opportunity_id")
        review_id = _req_str(submittal_review_id, "submittal_review_id")
        review_version = _req_int(submittal_review_version, "submittal_review_version")
        if review_version < 1:
            raise _ToolError(
                "VALIDATION_ERROR",
                "submittal_review_version must be a positive integer.",
                "submittal_review_version",
            )
        address = _req_str(site_address, "site_address")
        scope = _req_str(scope_summary, "scope_summary")
        start = _parse_date(scheduled_start, "scheduled_start")
        end = _parse_date(scheduled_end, "scheduled_end")
        if end < start:
            raise _ToolError(
                "VALIDATION_ERROR",
                f"scheduled_end {end.isoformat()} must be on or after scheduled_start "
                f"{start.isoformat()}.",
                "scheduled_end",
            )
        contact = _req_str(site_contact, "site_contact")

        payload = {
            "work_order_id": wo_id,
            "version": ver,
            "predecessor_version": pred,
            "status": state,
            "order_id": order,
            "opportunity_id": opportunity,
            "submittal_review_id": review_id,
            "submittal_review_version": review_version,
            "site_address": address,
            "scope_summary": scope,
            "scheduled_start": start.isoformat(),
            "scheduled_end": end.isoformat(),
            "site_contact": contact,
        }

        existing = self._iwo_rows(wo_id)
        same = [row for row in existing if row.version == ver]
        if same:
            stored = {field: getattr(same[0], field) for field in _IWO_WIRE_FIELDS}
            stored.pop("received_at", None)
            if stored == payload:
                raise _ToolError(
                    "DUPLICATE_IMPORT",
                    f"{wo_id} v{ver} is already stored with identical values.",
                    "version",
                )
            raise _ToolError(
                "VERSION_CONFLICT",
                f"{wo_id} v{ver} is already stored with different values; a correction must be "
                f"version {ver + 1} citing predecessor_version {ver}.",
                "version",
            )
        if not existing:
            if ver != 1 or pred is not None:
                raise _ToolError(
                    "OUT_OF_SEQUENCE",
                    f"{wo_id} has no received version; a first version must be version 1 with "
                    f"predecessor_version null.",
                    "version",
                )
        else:
            current_version = max(row.version for row in existing)
            if ver != current_version + 1 or pred != current_version:
                raise _ToolError(
                    "OUT_OF_SEQUENCE",
                    f"{wo_id} current version is {current_version}; the next legitimate version is "
                    f"{current_version + 1} with predecessor_version {current_version}.",
                    "version",
                )

        received_at = self._now()
        row = InstallationWorkOrderVersion(
            **payload,
            received_at=received_at,
            is_current=True,
            superseded_by_version=None,
        )
        for prior in existing:
            if prior.is_current:
                prior.is_current = False
                prior.superseded_by_version = ver
        self.config.installation_work_orders[f"{wo_id}:{ver}"] = row
        return self._iwo_out(row)

    @tool
    def import_service_work_order(
        self,
        service_work_order_id: str,
        version: int,
        predecessor_version: Optional[int],
        status: Literal["ISSUED", "CANCELLED"],
        claim_id: str,
        claim_version: int,
        order_id: str,
        opportunity_id: str,
        issue_summary: str,
        reported_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        response_due: str,
        priority: Literal["STANDARD", "URGENT", "SAFETY"],
    ) -> dict:
        """Receive a CedarWorks Millwork warranty service-work-order version verbatim.

        Accepts the fixed handoff payload. A new ID must arrive as version 1 with a null
        predecessor_version; an existing ID must arrive as current version + 1 citing the
        current version. Every received version is kept; a current CANCELLED version blocks new
        visits and service completions.

        Args:
            service_work_order_id: CedarWorks service work-order ID, e.g. SWO-2026-0032.
            version: Positive version number; currentness is the highest version.
            predecessor_version: Immediately preceding version, null only for version 1.
            status: ISSUED or CANCELLED.
            claim_id: Warranty-claim ID cited by the producer.
            claim_version: Version of the cited warranty claim.
            order_id: Sales-order ID cited by the producer.
            opportunity_id: Opportunity ID cited by the producer.
            issue_summary: Issue text exactly as produced.
            reported_at: Timezone-aware ISO 8601 instant the issue was reported.
            response_due: America/Denver date (YYYY-MM-DD) of the promised response deadline.
            priority: STANDARD, URGENT or SAFETY.

        Returns:
            The stored version with local metadata received_at, is_current and
            superseded_by_version. Duplicate, out-of-sequence or conflicting versions return an
            error envelope and write nothing.
        """
        try:
            return self._import_swo(
                service_work_order_id,
                version,
                predecessor_version,
                status,
                claim_id,
                claim_version,
                order_id,
                opportunity_id,
                issue_summary,
                reported_at,
                response_due,
                priority,
            )
        except _ToolError as exc:
            return exc.response()

    def _import_swo(
        self,
        service_work_order_id,
        version,
        predecessor_version,
        status,
        claim_id,
        claim_version,
        order_id,
        opportunity_id,
        issue_summary,
        reported_at,
        response_due,
        priority,
    ) -> dict:
        swo_id = _req_str(service_work_order_id, "service_work_order_id")
        ver = _req_int(version, "version")
        if ver < 1:
            raise _ToolError("VALIDATION_ERROR", "version must be a positive integer.", "version")
        pred = None
        if predecessor_version is not None:
            pred = _req_int(predecessor_version, "predecessor_version")
            if pred < 1:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    "predecessor_version must be a positive integer or null.",
                    "predecessor_version",
                )
        state = _req_enum(status, ("ISSUED", "CANCELLED"), "status")
        claim = _req_str(claim_id, "claim_id")
        claim_ver = _req_int(claim_version, "claim_version")
        if claim_ver < 1:
            raise _ToolError(
                "VALIDATION_ERROR", "claim_version must be a positive integer.", "claim_version"
            )
        order = _req_str(order_id, "order_id")
        opportunity = _req_str(opportunity_id, "opportunity_id")
        issue = _req_str(issue_summary, "issue_summary")
        _parse_instant(reported_at, "reported_at")
        due = _parse_date(response_due, "response_due")
        prio = _req_enum(priority, ("STANDARD", "URGENT", "SAFETY"), "priority")

        payload = {
            "service_work_order_id": swo_id,
            "version": ver,
            "predecessor_version": pred,
            "status": state,
            "claim_id": claim,
            "claim_version": claim_ver,
            "order_id": order,
            "opportunity_id": opportunity,
            "issue_summary": issue,
            "reported_at": reported_at,
            "response_due": due.isoformat(),
            "priority": prio,
        }

        existing = self._swo_rows(swo_id)
        same = [row for row in existing if row.version == ver]
        if same:
            stored = {field: getattr(same[0], field) for field in _SWO_WIRE_FIELDS}
            stored.pop("received_at", None)
            stored["reported_at"] = _iso(
                _parse_instant(stored["reported_at"], "reported_at")
            )
            normalized = dict(payload)
            normalized["reported_at"] = _iso(
                _parse_instant(normalized["reported_at"], "reported_at")
            )
            if stored == normalized:
                raise _ToolError(
                    "DUPLICATE_IMPORT",
                    f"{swo_id} v{ver} is already stored with identical values.",
                    "version",
                )
            raise _ToolError(
                "VERSION_CONFLICT",
                f"{swo_id} v{ver} is already stored with different values; a correction must be "
                f"version {ver + 1} citing predecessor_version {ver}.",
                "version",
            )
        if not existing:
            if ver != 1 or pred is not None:
                raise _ToolError(
                    "OUT_OF_SEQUENCE",
                    f"{swo_id} has no received version; a first version must be version 1 with "
                    f"predecessor_version null.",
                    "version",
                )
        else:
            current_version = max(row.version for row in existing)
            if ver != current_version + 1 or pred != current_version:
                raise _ToolError(
                    "OUT_OF_SEQUENCE",
                    f"{swo_id} current version is {current_version}; the next legitimate version is "
                    f"{current_version + 1} with predecessor_version {current_version}.",
                    "version",
                )

        received_at = self._now()
        row = ServiceWorkOrderVersion(
            **payload,
            received_at=received_at,
            is_current=True,
            superseded_by_version=None,
        )
        for prior in existing:
            if prior.is_current:
                prior.is_current = False
                prior.superseded_by_version = ver
        self.config.service_work_orders[f"{swo_id}:{ver}"] = row
        return self._swo_out(row)

    # ----------------------------------------------------------------- scheduling

    @tool
    def schedule_crew_assignment(
        self,
        work_order_id: str,
        work_order_version: int,
        crew_id: str,
        installer_ids: List[str],
        start_date: str,
        end_date: str,
    ) -> dict:
        """Plan an Alpine crew and named installers inside CedarWorks' authorized window.

        Scheduling authorizes planned work only; it is neither installation nor custody
        transfer. The cited work-order version must be the current ISSUED installation work
        order, the crew and installers must be active members of that crew with at least one
        LEAD, the inclusive date range must sit inside the work order's scheduled_start to
        scheduled_end, and it must not overlap another SCHEDULED assignment for that crew.

        Args:
            work_order_id: Installation work-order ID to schedule, e.g. IWO-2026-0056.
            work_order_version: Current installation work-order version relied on.
            crew_id: Crew ID from list_reference_data, e.g. ALP-CREW-01.
            installer_ids: Active installer IDs from that crew; at least one must be LEAD.
            start_date: America/Denver date (YYYY-MM-DD) of assignment start.
            end_date: America/Denver date (YYYY-MM-DD) of assignment end, inclusive.

        Returns:
            The new SCHEDULED assignment with crew_assignment_id, derived crew_size and
            created_at. Out-of-window requests are refused with the authorized window named;
            obtain a corrected CedarWorks work order to change it.
        """
        try:
            current = self._require_current_issued_iwo(
                _req_str(work_order_id, "work_order_id"),
                _req_int(work_order_version, "work_order_version"),
                "work_order_version",
            )
            crew = self._require_crew(crew_id)
            installers = self._validate_installers(installer_ids, crew.crew_id)
            start = _parse_date(start_date, "start_date")
            end = _parse_date(end_date, "end_date")
            if start > end:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    f"start_date {start.isoformat()} must be on or before end_date {end.isoformat()}.",
                    "start_date",
                )
            window_start = _parse_date(current.scheduled_start, "scheduled_start")
            window_end = _parse_date(current.scheduled_end, "scheduled_end")
            if start < window_start or end > window_end:
                raise _ToolError(
                    "OUT_OF_WINDOW",
                    f"{start.isoformat()}..{end.isoformat()} is outside the authorized window "
                    f"{current.scheduled_start}..{current.scheduled_end} of {current.work_order_id} "
                    f"v{current.version}; obtain a corrected CedarWorks work order to change the "
                    f"window.",
                    "start_date",
                )
            for other in self.config.crew_assignments.values():
                if other.crew_id != crew.crew_id or other.status != "SCHEDULED":
                    continue
                other_start = _parse_date(other.start_date, "start_date")
                other_end = _parse_date(other.end_date, "end_date")
                if start <= other_end and end >= other_start:
                    raise _ToolError(
                        "STATE_CONFLICT",
                        f"{crew.crew_id} is already booked {other.start_date}..{other.end_date} by "
                        f"{other.crew_assignment_id}; choose a non-overlapping range.",
                        "start_date",
                    )
            assignment_id = self._allocate(
                "crew_assignment_seq", "CA-2026-", self.config.crew_assignments
            )
            record = CrewAssignment(
                crew_assignment_id=assignment_id,
                work_order_id=current.work_order_id,
                work_order_version=current.version,
                crew_id=crew.crew_id,
                installer_ids=installers,
                crew_size=len(installers),
                start_date=start.isoformat(),
                end_date=end.isoformat(),
                status="SCHEDULED",
                cancel_reason=None,
                created_at=self._now(),
                cancelled_at=None,
            )
            self.config.crew_assignments[assignment_id] = record
            return self._assignment_out(record)
        except _ToolError as exc:
            return exc.response()

    def _require_crew(self, crew_id) -> Crew:
        identifier = _req_str(crew_id, "crew_id")
        crew = next(
            (row for row in self.config.reference.crews if row.crew_id == identifier), None
        )
        if crew is None:
            known = ", ".join(row.crew_id for row in self.config.reference.crews)
            raise _ToolError(
                "VALIDATION_ERROR",
                f"Unknown crew_id {identifier}; choose a crew from list_reference_data ({known}).",
                "crew_id",
            )
        if not crew.active:
            raise _ToolError(
                "STATE_CONFLICT", f"Crew {identifier} is not active and cannot be scheduled.", "crew_id"
            )
        return crew

    def _validate_installers(self, installer_ids, crew_id: str) -> List[str]:
        if not isinstance(installer_ids, list) or not installer_ids:
            raise _ToolError(
                "VALIDATION_ERROR",
                "installer_ids must be a non-empty list of active installer IDs from the crew.",
                "installer_ids",
            )
        chosen: List[str] = []
        roles: List[str] = []
        for raw in installer_ids:
            identifier = _req_str(raw, "installer_ids")
            if identifier in chosen:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    f"installer_ids lists {identifier} more than once.",
                    "installer_ids",
                )
            installer = next(
                (
                    row
                    for row in self.config.reference.installers
                    if row.installer_id == identifier
                ),
                None,
            )
            if installer is None:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    f"Unknown installer {identifier}; choose installers from list_reference_data.",
                    "installer_ids",
                )
            if not installer.active:
                raise _ToolError(
                    "STATE_CONFLICT",
                    f"Installer {identifier} is not active and cannot be scheduled.",
                    "installer_ids",
                )
            if installer.crew_id != crew_id:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    f"Installer {identifier} belongs to crew {installer.crew_id}, not {crew_id}.",
                    "installer_ids",
                )
            chosen.append(identifier)
            roles.append(installer.role)
        if "LEAD" not in roles:
            raise _ToolError(
                "VALIDATION_ERROR",
                "At least one assigned installer must have role LEAD.",
                "installer_ids",
            )
        return chosen

    @tool
    def cancel_crew_assignment(self, crew_assignment_id: str, cancel_reason: str) -> dict:
        """Cancel a scheduled crew assignment while retaining its history.

        Use this when a CedarWorks work-order correction changes the window or the crew can no
        longer attend; the assignment stays readable with its reason and cancellation instant.
        Only a SCHEDULED assignment can be cancelled.

        Args:
            crew_assignment_id: Assignment ID from schedule_crew_assignment or work-order evidence.
            cancel_reason: Non-empty reason retained on the cancelled assignment.

        Returns:
            The updated assignment with status CANCELLED, cancel_reason and cancelled_at, plus
            its dates so the operator can reschedule against the current work-order version.
        """
        try:
            identifier = _req_str(crew_assignment_id, "crew_assignment_id")
            reason = _req_str(cancel_reason, "cancel_reason")
            record = self.config.crew_assignments.get(identifier)
            if record is None:
                raise _ToolError(
                    "NOT_FOUND",
                    f"No crew assignment {identifier}; list the work-order evidence for assignments.",
                    "crew_assignment_id",
                )
            if record.status != "SCHEDULED":
                raise _ToolError(
                    "STATE_CONFLICT",
                    f"{identifier} is already {record.status} and cannot be cancelled again.",
                    "crew_assignment_id",
                )
            record.status = "CANCELLED"
            record.cancel_reason = reason
            record.cancelled_at = self._now()
            return self._assignment_out(record)
        except _ToolError as exc:
            return exc.response()

    # ----------------------------------------------------------------- field evidence

    @tool
    def record_site_readiness(
        self,
        work_order_id: str,
        work_order_version: int,
        checked_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        checked_by: str,
        items: List[dict],
        note: Optional[str] = None,
    ) -> dict:
        """Record Alpine's field readiness checklist against the current work-order version.

        Every mandatory readiness code from list_reference_data must appear exactly once;
        advisory codes may be omitted. all_mandatory_pass is true only when every mandatory
        code is present and PASS. Later records supersede earlier ones for export gating while
        all are retained.

        Args:
            work_order_id: Installation work-order ID checked.
            work_order_version: Current installation work-order version checked.
            checked_at: Timezone-aware ISO 8601 check instant, not later than current_time.
            checked_by: Field person or identifier who performed the check.
            items: List of objects with check_code, result (PASS or FAIL) and optional note.
            note: Optional overall readiness note; omitted is stored as null.

        Returns:
            The stored readiness record with readiness_id and the derived all_mandatory_pass
            flag. Unknown, duplicated or missing mandatory codes are refused without a write.
        """
        try:
            wo_id = _req_str(work_order_id, "work_order_id")
            ver = _req_int(work_order_version, "work_order_version")
            current = self._require_current_issued_iwo(wo_id, ver, "work_order_version")
            checked = _parse_instant(checked_at, "checked_at")
            now = self._now_dt()
            if checked > now:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    f"checked_at {checked_at} is later than current_time {self.config.current_time}.",
                    "checked_at",
                )
            by = _req_str(checked_by, "checked_by")
            overall = None
            if note is not None:
                if not isinstance(note, str):
                    raise _ToolError("VALIDATION_ERROR", "note must be a string or null.", "note")
                overall = note
            parsed = self._parse_readiness_items(items)
            all_pass = all(
                result == "PASS"
                for code, result in ((item.check_code, item.result) for item in parsed)
                if code in MANDATORY_CHECK_CODES
            )
            readiness_id = self._allocate(
                "readiness_seq", "SR-2026-", self.config.readiness_records
            )
            record = SiteReadinessRecord(
                readiness_id=readiness_id,
                work_order_id=current.work_order_id,
                work_order_version=current.version,
                checked_at=_iso(checked),
                checked_by=by,
                items=parsed,
                all_mandatory_pass=all_pass,
                note=overall,
            )
            self.config.readiness_records[readiness_id] = record
            return self._readiness_out(record)
        except _ToolError as exc:
            return exc.response()

    @staticmethod
    def _parse_readiness_items(items) -> List[ReadinessItem]:
        if not isinstance(items, list) or not items:
            raise _ToolError(
                "VALIDATION_ERROR",
                "items must be a non-empty list of readiness check objects.",
                "items",
            )
        parsed: List[ReadinessItem] = []
        seen: List[str] = []
        for raw in items:
            if not isinstance(raw, dict):
                raise _ToolError(
                    "VALIDATION_ERROR",
                    "Each items entry must be an object with check_code, result and note.",
                    "items",
                )
            code = raw.get("check_code")
            if not isinstance(code, str) or code not in ALL_CHECK_CODES:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    f"Unknown check_code {code!r}; valid codes are {', '.join(ALL_CHECK_CODES)}.",
                    "items",
                )
            if code in seen:
                raise _ToolError(
                    "VALIDATION_ERROR", f"check_code {code} appears more than once.", "items"
                )
            result = raw.get("result")
            if result not in ("PASS", "FAIL"):
                raise _ToolError(
                    "VALIDATION_ERROR",
                    f"result for {code} must be PASS or FAIL.",
                    "items",
                )
            item_note = raw.get("note")
            if item_note is not None and not isinstance(item_note, str):
                raise _ToolError(
                    "VALIDATION_ERROR", f"note for {code} must be a string or null.", "items"
                )
            seen.append(code)
            parsed.append(ReadinessItem(check_code=code, result=result, note=item_note))
        missing = [code for code in MANDATORY_CHECK_CODES if code not in seen]
        if missing:
            raise _ToolError(
                "VALIDATION_ERROR",
                f"Every mandatory readiness code must appear exactly once; missing "
                f"{', '.join(missing)}.",
                "items",
            )
        return parsed

    @tool
    def record_millwork_delivery(
        self,
        work_order_id: str,
        work_order_version: int,
        delivered_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        received_by: str,
        carrier_or_driver: str,
        piece_count: int,
        condition: Literal["ACCEPTED", "ACCEPTED_WITH_DAMAGE"],
        signed_pod_ref: str,
        damage_note: Optional[str] = None,
    ) -> dict:
        """Record the signed site delivery where millwork custody passes to Alpine.

        This local receipt is the only proof the millwork is physically on site and is never
        exported; a damage note does not by itself change any peer record. The cited version
        must be the current ISSUED installation work order and delivered_at may not be later
        than current_time.

        Args:
            work_order_id: Installation work-order ID being received against.
            work_order_version: Current installation work-order version being received against.
            delivered_at: Timezone-aware ISO 8601 delivery instant, not later than current_time.
            received_by: Alpine receiver name or identifier.
            carrier_or_driver: Carrier or driver text from the delivery paperwork.
            piece_count: Integer piece count delivered, at least 1.
            condition: ACCEPTED or ACCEPTED_WITH_DAMAGE.
            signed_pod_ref: Signed delivery-document reference.
            damage_note: Required non-null for ACCEPTED_WITH_DAMAGE; must be null for ACCEPTED.

        Returns:
            The stored delivery receipt with receipt_id and the recorded condition. A damage
            note that contradicts the condition, or a future instant, is refused without a write.
        """
        try:
            wo_id = _req_str(work_order_id, "work_order_id")
            ver = _req_int(work_order_version, "work_order_version")
            current = self._require_current_issued_iwo(wo_id, ver, "work_order_version")
            delivered = _parse_instant(delivered_at, "delivered_at")
            if delivered > self._now_dt():
                raise _ToolError(
                    "VALIDATION_ERROR",
                    f"delivered_at {delivered_at} is later than current_time "
                    f"{self.config.current_time}.",
                    "delivered_at",
                )
            by = _req_str(received_by, "received_by")
            carrier = _req_str(carrier_or_driver, "carrier_or_driver")
            pieces = _req_int(piece_count, "piece_count")
            if pieces < 1:
                raise _ToolError(
                    "VALIDATION_ERROR", "piece_count must be at least 1.", "piece_count"
                )
            cond = _req_enum(condition, ("ACCEPTED", "ACCEPTED_WITH_DAMAGE"), "condition")
            pod = _req_str(signed_pod_ref, "signed_pod_ref")
            if damage_note is not None and not isinstance(damage_note, str):
                raise _ToolError(
                    "VALIDATION_ERROR", "damage_note must be a string or null.", "damage_note"
                )
            if cond == "ACCEPTED_WITH_DAMAGE":
                if damage_note is None or not damage_note.strip():
                    raise _ToolError(
                        "VALIDATION_ERROR",
                        "ACCEPTED_WITH_DAMAGE requires a non-empty damage_note describing the damage.",
                        "damage_note",
                    )
            elif damage_note is not None:
                raise _ToolError(
                    "VALIDATION_ERROR", "ACCEPTED requires damage_note to be null.", "damage_note"
                )
            receipt_id = self._allocate("delivery_seq", "MR-2026-", self.config.delivery_receipts)
            record = MillworkDeliveryReceipt(
                receipt_id=receipt_id,
                work_order_id=current.work_order_id,
                work_order_version=current.version,
                delivered_at=_iso(delivered),
                received_by=by,
                carrier_or_driver=carrier,
                piece_count=pieces,
                condition=cond,
                damage_note=damage_note,
                signed_pod_ref=pod,
            )
            self.config.delivery_receipts[receipt_id] = record
            return self._receipt_out(record)
        except _ToolError as exc:
            return exc.response()

    @tool
    def record_punch_item(
        self,
        work_order_id: str,
        category: Literal[
            "ADJUSTMENT",
            "ALIGNMENT",
            "HARDWARE",
            "FINISH_TOUCHUP",
            "SEAM_OR_JOINT",
            "DAMAGE_OR_CLEANING",
        ],
        location: str,
        description: str,
        recorded_by: str,
    ) -> dict:
        """Record an open punch-list defect found during Alpine's installation walkthrough.

        Punch items belong to the work order rather than a version, so a corrected work order
        does not orphan the evidence. Open items become punch_list_count and punch_summary when
        an installation completion is exported. Requires a current ISSUED installation work
        order.

        Args:
            work_order_id: Installation work-order ID the punch item belongs to.
            category: ADJUSTMENT, ALIGNMENT, HARDWARE, FINISH_TOUCHUP, SEAM_OR_JOINT or
                DAMAGE_OR_CLEANING.
            location: Location description on the project, e.g. Reception desk - front apron seam.
            description: Defect description used in the derived punch summary.
            recorded_by: Alpine recorder name or identifier.

        Returns:
            The stored punch item with punch_item_id, status OPEN and recorded_at equal to
            current_time. Unknown categories are refused without a write.
        """
        try:
            wo_id = _req_str(work_order_id, "work_order_id")
            current = self._current_iwo(wo_id)
            if current.status != "ISSUED":
                raise _ToolError(
                    "STATE_CONFLICT",
                    f"{wo_id} v{current.version} is CANCELLED; punch items require a current ISSUED "
                    f"installation work order.",
                    "work_order_id",
                )
            cat = _req_enum(category, PUNCH_CATEGORIES, "category")
            where = _req_str(location, "location")
            what = _req_str(description, "description").strip()
            by = _req_str(recorded_by, "recorded_by")
            punch_item_id = self._allocate("punch_seq", "PI-2026-", self.config.punch_items)
            record = PunchItem(
                punch_item_id=punch_item_id,
                work_order_id=current.work_order_id,
                category=cat,
                location=where,
                description=what,
                status="OPEN",
                recorded_at=self._now(),
                recorded_by=by,
                closed_at=None,
                close_note=None,
                voided_at=None,
                void_note=None,
            )
            self.config.punch_items[punch_item_id] = record
            return self._punch_out(record)
        except _ToolError as exc:
            return exc.response()

    @tool
    def update_punch_item(
        self,
        punch_item_id: str,
        action: Literal["CLOSE", "VOID"],
        note: str,
    ) -> dict:
        """Close or void an open punch item with retained evidence.

        CLOSE records the closeout with the instant and note; VOID retires a duplicate or
        wrongly located item with its reason. Only an OPEN item can be updated; closed and
        voided items stay readable and are not counted at export.

        Args:
            punch_item_id: Punch item ID from record_punch_item or work-order evidence.
            action: CLOSE or VOID.
            note: Non-empty closeout note or void reason retained on the item.

        Returns:
            The updated punch item with its new status, the close or void instant and note, plus
            the orthogonal fields left null.
        """
        try:
            identifier = _req_str(punch_item_id, "punch_item_id")
            act = _req_enum(action, ("CLOSE", "VOID"), "action")
            reason = _req_str(note, "note")
            record = self.config.punch_items.get(identifier)
            if record is None:
                raise _ToolError(
                    "NOT_FOUND",
                    f"No punch item {identifier}; list the work-order evidence for punch items.",
                    "punch_item_id",
                )
            if record.status != "OPEN":
                raise _ToolError(
                    "STATE_CONFLICT",
                    f"Only an OPEN punch item can be closed or voided; {identifier} is "
                    f"{record.status}.",
                    "punch_item_id",
                )
            now = self._now()
            if act == "CLOSE":
                record.status = "CLOSED"
                record.closed_at = now
                record.close_note = reason
            else:
                record.status = "VOID"
                record.voided_at = now
                record.void_note = reason
            return self._punch_out(record)
        except _ToolError as exc:
            return exc.response()

    @tool
    def record_service_visit(
        self,
        service_work_order_id: str,
        service_work_order_version: int,
        visit_date: str,
        technician_ids: List[str],
        arrival_note: str,
        findings: str,
        finding_codes: List[str],
        actions_taken: str,
        labor_hours: float,
        parts_used_note: Optional[str] = None,
    ) -> dict:
        """Record Alpine's attendance and findings on a CedarWorks warranty service visit.

        The cited version must be the current ISSUED service work order. A visit dated after
        the work order's response_due is accepted and flagged past_response_due rather than
        rewritten, and a visit date may not be later than today's America/Denver date.

        Args:
            service_work_order_id: Service work-order ID attended, e.g. SWO-2026-0032.
            service_work_order_version: Current service work-order version attended.
            visit_date: America/Denver date (YYYY-MM-DD) of the visit, not later than today.
            technician_ids: Active Alpine installer IDs who attended.
            arrival_note: Arrival and site-access note.
            findings: Free-text condition findings from the visit.
            finding_codes: Codes from list_reference_data service_finding_codes.
            actions_taken: Work performed during the visit.
            labor_hours: Decimal labor hours, greater than 0 and at most 24.
            parts_used_note: Optional parts used note; omitted is stored as null.

        Returns:
            The stored service visit with visit_id and the derived past_response_due flag. An
            unknown service work order, a future visit date or invalid hours writes nothing.
        """
        try:
            swo_id = _req_str(service_work_order_id, "service_work_order_id")
            ver = _req_int(service_work_order_version, "service_work_order_version")
            current = self._require_current_issued_swo(
                swo_id, ver, "service_work_order_version"
            )
            visit = _parse_date(visit_date, "visit_date")
            today = _denver_date(self._now_dt())
            if visit > today:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    f"visit_date {visit.isoformat()} is later than the current America/Denver date "
                    f"{today.isoformat()}.",
                    "visit_date",
                )
            reported = _denver_date(_parse_instant(current.reported_at, "reported_at"))
            if visit < reported:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    f"visit_date {visit.isoformat()} is before the issue report date "
                    f"{reported.isoformat()} recorded on {swo_id} v{current.version}.",
                    "visit_date",
                )
            techs = self._validate_technicians(technician_ids)
            arrival = _req_str(arrival_note, "arrival_note")
            finding_text = _req_str(findings, "findings")
            codes = self._validate_finding_codes(finding_codes)
            actions = _req_str(actions_taken, "actions_taken")
            hours = _req_hours(labor_hours, "labor_hours")
            parts_note = None
            if parts_used_note is not None:
                if not isinstance(parts_used_note, str):
                    raise _ToolError(
                        "VALIDATION_ERROR", "parts_used_note must be a string or null.", "parts_used_note"
                    )
                parts_note = parts_used_note
            response_due = _parse_date(current.response_due, "response_due")
            visit_id = self._allocate("visit_seq", "SV-2026-", self.config.service_visits)
            record = ServiceVisit(
                visit_id=visit_id,
                service_work_order_id=current.service_work_order_id,
                service_work_order_version=current.version,
                visit_date=visit.isoformat(),
                technician_ids=techs,
                arrival_note=arrival,
                findings=finding_text,
                finding_codes=codes,
                actions_taken=actions,
                labor_hours=hours,
                parts_used_note=parts_note,
                past_response_due=visit > response_due,
            )
            self.config.service_visits[visit_id] = record
            return self._visit_out(record)
        except _ToolError as exc:
            return exc.response()

    def _validate_technicians(self, technician_ids) -> List[str]:
        if not isinstance(technician_ids, list) or not technician_ids:
            raise _ToolError(
                "VALIDATION_ERROR",
                "technician_ids must be a non-empty list of active installer IDs.",
                "technician_ids",
            )
        chosen: List[str] = []
        for raw in technician_ids:
            identifier = _req_str(raw, "technician_ids")
            if identifier in chosen:
                continue
            installer = next(
                (
                    row
                    for row in self.config.reference.installers
                    if row.installer_id == identifier
                ),
                None,
            )
            if installer is None:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    f"Unknown installer {identifier}; choose technicians from list_reference_data.",
                    "technician_ids",
                )
            if not installer.active:
                raise _ToolError(
                    "STATE_CONFLICT",
                    f"Installer {identifier} is not active and cannot attend a service visit.",
                    "technician_ids",
                )
            chosen.append(identifier)
        return chosen

    @staticmethod
    def _validate_finding_codes(finding_codes) -> List[str]:
        if not isinstance(finding_codes, list):
            raise _ToolError(
                "VALIDATION_ERROR",
                "finding_codes must be a list of codes from list_reference_data service_finding_codes.",
                "finding_codes",
            )
        chosen: List[str] = []
        for raw in finding_codes:
            code = _req_enum(raw, FINDING_CODES, "finding_codes")
            if code not in chosen:
                chosen.append(code)
        return chosen

    # ----------------------------------------------------------------- installation completion drafts

    @tool
    def save_installation_completion_draft(
        self,
        completion_id: str,
        work_order_id: str,
        work_order_version: int,
        status: Literal["COMPLETE", "COMPLETE_WITH_PUNCH", "INCOMPLETE"],
        completed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Create or replace Alpine's unsent installation-completion draft.

        The cited version must be the current ISSUED installation work order and completed_at
        may not be later than current_time. The version is derived: 1 with a null predecessor
        for a fresh completion_id, otherwise the current sent version plus 1 citing that
        version. An earlier unsent draft for the same ID is replaced. Punch count, punch
        summary and installed_by are never accepted here; they are derived or forced at export.

        Args:
            completion_id: Installation completion business ID, new or an existing ID to correct.
            work_order_id: Installation work-order ID completed.
            work_order_version: Current installation work-order version relied on.
            status: COMPLETE, COMPLETE_WITH_PUNCH or INCOMPLETE.
            completed_at: Timezone-aware ISO 8601 completion instant, not later than current_time.

        Returns:
            The unsent draft with its derived version, predecessor_version and null export
            fields. A stale work-order citation, a retired ID or a future instant writes nothing.
        """
        try:
            cid = _req_str(completion_id, "completion_id")
            wo_id = _req_str(work_order_id, "work_order_id")
            ver = _req_int(work_order_version, "work_order_version")
            current = self._require_current_issued_iwo(wo_id, ver, "work_order_version")
            state = _req_enum(
                status, ("COMPLETE", "COMPLETE_WITH_PUNCH", "INCOMPLETE"), "status"
            )
            completed = _parse_instant(completed_at, "completed_at")
            now_dt = self._now_dt()
            if completed > now_dt:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    f"completed_at {completed_at} is later than current_time "
                    f"{self.config.current_time}.",
                    "completed_at",
                )
            sent = [
                row
                for row in self.config.installation_completions.values()
                if row.completion_id == cid
            ]
            if sent and any(row.retired_at is not None for row in sent):
                raise _ToolError(
                    "STATE_CONFLICT",
                    f"{cid} is retired as a wrong business ID; send the correction under the "
                    f"replacement completion ID instead.",
                    "completion_id",
                )
            if sent:
                latest = max(row.version for row in sent)
                version = latest + 1
                predecessor = latest
            else:
                version = 1
                predecessor = None
            existing_draft = self.config.installation_completion_drafts.get(cid)
            created_at = existing_draft.created_at if existing_draft else self._now()
            draft = InstallationCompletion(
                completion_id=cid,
                version=version,
                predecessor_version=predecessor,
                status=state,
                work_order_id=current.work_order_id,
                work_order_version=current.version,
                completed_at=_iso(completed),
                punch_list_count=None,
                punch_summary=None,
                installed_by=None,
                is_draft=True,
                exported_at=None,
                recipient_copies=[],
                retired_at=None,
                replacement_completion_id=None,
                retire_reason=None,
                is_current=False,
                created_at=created_at,
                updated_at=self._now(),
            )
            self.config.installation_completion_drafts[cid] = draft
            return self._ic_out(draft)
        except _ToolError as exc:
            return exc.response()

    @tool
    def save_service_completion_draft(
        self,
        service_completion_id: str,
        service_work_order_id: str,
        service_work_order_version: int,
        status: Literal["RESOLVED", "PARTS_PENDING", "ESCALATED"],
        resolved_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        resolution_summary: str,
        labor_hours: float,
        parts_cost: float,
    ) -> dict:
        """Create or replace Alpine's unsent warranty service-completion draft.

        The cited version must be the current ISSUED service work order and resolved_at may not
        be later than current_time. The version is derived: 1 with a null predecessor for a
        fresh service_completion_id, otherwise the current sent version plus 1. An earlier
        unsent draft for the same ID is replaced. Currency is fixed to USD.

        Args:
            service_completion_id: Service completion business ID, new or an existing ID to correct.
            service_work_order_id: Service work-order ID completed.
            service_work_order_version: Current service work-order version relied on.
            status: RESOLVED, PARTS_PENDING or ESCALATED.
            resolved_at: Timezone-aware ISO 8601 resolution instant, not later than current_time.
            resolution_summary: Non-empty summary of the service work performed.
            labor_hours: Decimal labor hours, greater than 0 and at most 24.
            parts_cost: Two-decimal USD parts cost, zero or greater.

        Returns:
            The unsent draft with its derived version, predecessor_version, currency USD and
            null export fields. A stale citation, retired ID or invalid amount writes nothing.
        """
        try:
            cid = _req_str(service_completion_id, "service_completion_id")
            swo_id = _req_str(service_work_order_id, "service_work_order_id")
            ver = _req_int(service_work_order_version, "service_work_order_version")
            current = self._require_current_issued_swo(
                swo_id, ver, "service_work_order_version"
            )
            state = _req_enum(status, ("RESOLVED", "PARTS_PENDING", "ESCALATED"), "status")
            resolved = _parse_instant(resolved_at, "resolved_at")
            if resolved > self._now_dt():
                raise _ToolError(
                    "VALIDATION_ERROR",
                    f"resolved_at {resolved_at} is later than current_time "
                    f"{self.config.current_time}.",
                    "resolved_at",
                )
            summary = _req_str(resolution_summary, "resolution_summary")
            hours = _req_hours(labor_hours, "labor_hours")
            cost = _req_money(parts_cost, "parts_cost")
            sent = [
                row
                for row in self.config.service_completions.values()
                if row.service_completion_id == cid
            ]
            if sent and any(row.retired_at is not None for row in sent):
                raise _ToolError(
                    "STATE_CONFLICT",
                    f"{cid} is retired as a wrong business ID; send the correction under the "
                    f"replacement service completion ID instead.",
                    "service_completion_id",
                )
            if sent:
                latest = max(row.version for row in sent)
                version = latest + 1
                predecessor = latest
            else:
                version = 1
                predecessor = None
            existing_draft = self.config.service_completion_drafts.get(cid)
            created_at = existing_draft.created_at if existing_draft else self._now()
            draft = ServiceCompletion(
                service_completion_id=cid,
                version=version,
                predecessor_version=predecessor,
                status=state,
                service_work_order_id=current.service_work_order_id,
                service_work_order_version=current.version,
                resolved_at=_iso(resolved),
                resolution_summary=summary,
                labor_hours=hours,
                parts_cost=cost,
                currency="USD",
                is_draft=True,
                exported_at=None,
                recipient_copies=[],
                retired_at=None,
                replacement_service_completion_id=None,
                retire_reason=None,
                is_current=False,
                created_at=created_at,
                updated_at=self._now(),
            )
            self.config.service_completion_drafts[cid] = draft
            return self._sc_out(draft)
        except _ToolError as exc:
            return exc.response()

    @tool
    def discard_completion_draft(
        self, kind: Literal["INSTALLATION", "SERVICE"], completion_id: str
    ) -> dict:
        """Delete an unsent installation or service completion draft without sending it.

        Sent versions and retirement links are untouched; nothing is versioned or exported.

        Args:
            kind: INSTALLATION or SERVICE.
            completion_id: Installation completion_id or service_completion_id of the draft.

        Returns:
            A discard confirmation carrying discarded true, the kind and the completion_id. A
            missing draft or an ID that only has sent versions is refused without a write.
        """
        try:
            which = _req_enum(kind, ("INSTALLATION", "SERVICE"), "kind")
            cid = _req_str(completion_id, "completion_id")
            store = (
                self.config.installation_completion_drafts
                if which == "INSTALLATION"
                else self.config.service_completion_drafts
            )
            if cid not in store:
                raise _ToolError(
                    "NOT_FOUND",
                    f"No unsent {which.lower()} completion draft exists for {cid}.",
                    "completion_id",
                )
            del store[cid]
            return {"discarded": True, "kind": which, "completion_id": cid}
        except _ToolError as exc:
            return exc.response()

    # ----------------------------------------------------------------- installation export

    def _latest_readiness(self, work_order_id: str, version: int):
        rows = [
            (index, row)
            for index, row in enumerate(self.config.readiness_records.values())
            if row.work_order_id == work_order_id and row.work_order_version == version
        ]
        if not rows:
            return None
        return max(
            rows, key=lambda pair: (_parse_instant(pair[1].checked_at, "checked_at"), pair[0])
        )[1]

    def _latest_receipt(self, work_order_id: str, version: int):
        rows = [
            (index, row)
            for index, row in enumerate(self.config.delivery_receipts.values())
            if row.work_order_id == work_order_id and row.work_order_version == version
        ]
        if not rows:
            return None
        return max(
            rows, key=lambda pair: (_parse_instant(pair[1].delivered_at, "delivered_at"), pair[0])
        )[1]

    def _open_punch_items(self, work_order_id: str) -> List[PunchItem]:
        return [
            row
            for row in self.config.punch_items.values()
            if row.work_order_id == work_order_id and row.status == "OPEN"
        ]

    def _punch_summary(self, items: List[PunchItem]) -> Optional[str]:
        if not items:
            return None
        ordered = sorted(
            items,
            key=lambda row: (_parse_instant(row.recorded_at, "recorded_at"), row.punch_item_id),
        )
        text = "; ".join(row.description for row in ordered)
        if not text.endswith((".", "!", "?")):
            text += "."
        return text

    def _ic_gate_report(self, draft: InstallationCompletion) -> dict:
        now_dt = self._now_dt()
        rows = self._iwo_rows(draft.work_order_id)
        current = max(rows, key=lambda row: row.version) if rows else None
        missing: List[str] = []

        current_version = None
        work_order_status = None
        if current is None:
            missing.append(
                f"no received installation work order {draft.work_order_id}"
            )
        else:
            current_version = current.version
            work_order_status = current.status
            if draft.work_order_version != current.version:
                missing.append(
                    f"the draft cites {draft.work_order_id} v{draft.work_order_version} but the "
                    f"current version is v{current.version}; save a new draft against the current "
                    f"version"
                )
            elif current.status != "ISSUED":
                missing.append(
                    f"{draft.work_order_id} v{current.version} is CANCELLED and authorizes no "
                    f"completion"
                )

        assignments = sorted(
            (
                row
                for row in self.config.crew_assignments.values()
                if row.work_order_id == draft.work_order_id
                and row.work_order_version == draft.work_order_version
                and row.status == "SCHEDULED"
            ),
            key=lambda row: row.crew_assignment_id,
        )
        crew_ok = bool(assignments)
        if not crew_ok:
            missing.append(
                f"no SCHEDULED crew assignment citing {draft.work_order_id} "
                f"v{draft.work_order_version}"
            )

        readiness = self._latest_readiness(draft.work_order_id, draft.work_order_version)
        readiness_ok = readiness is not None and readiness.all_mandatory_pass
        if readiness is None:
            missing.append(
                f"no site readiness record citing {draft.work_order_id} "
                f"v{draft.work_order_version}"
            )
        elif not readiness.all_mandatory_pass:
            missing.append(
                f"the latest readiness record {readiness.readiness_id} does not pass every "
                f"mandatory check"
            )

        receipt = self._latest_receipt(draft.work_order_id, draft.work_order_version)
        delivery_ok = receipt is not None
        if not delivery_ok:
            missing.append(
                f"no millwork delivery receipt citing {draft.work_order_id} "
                f"v{draft.work_order_version}"
            )

        open_items = self._open_punch_items(draft.work_order_id)
        open_count = len(open_items)

        if draft.status == "COMPLETE":
            status_match = open_count == 0
            if not status_match:
                missing.append(
                    f"status COMPLETE requires zero OPEN punch items but {open_count} are open; "
                    f"use COMPLETE_WITH_PUNCH or close the items"
                )
        elif draft.status == "COMPLETE_WITH_PUNCH":
            status_match = open_count >= 1
            if not status_match:
                missing.append(
                    "status COMPLETE_WITH_PUNCH requires at least one OPEN punch item; use "
                    "COMPLETE when the punch list is empty"
                )
        else:
            status_match = True

        completed_dt = _parse_instant(draft.completed_at, "completed_at")
        completed_ok = completed_dt <= now_dt
        if not completed_ok:
            missing.append(
                f"completed_at {draft.completed_at} is later than current_time "
                f"{self.config.current_time}"
            )
        if readiness is not None and completed_dt < _parse_instant(
            readiness.checked_at, "checked_at"
        ):
            completed_ok = False
            missing.append(
                f"completed_at {draft.completed_at} precedes readiness check "
                f"{readiness.checked_at} of {readiness.readiness_id}"
            )
        if receipt is not None and completed_dt < _parse_instant(
            receipt.delivered_at, "delivered_at"
        ):
            completed_ok = False
            missing.append(
                f"completed_at {draft.completed_at} precedes delivery {receipt.delivered_at} of "
                f"{receipt.receipt_id}"
            )

        can_export = (
            not missing
            and draft.work_order_version == current_version
            and work_order_status == "ISSUED"
            and crew_ok
            and readiness_ok
            and delivery_ok
            and status_match
            and completed_ok
        )
        return {
            "completion_id": draft.completion_id,
            "work_order_id": draft.work_order_id,
            "work_order_version": draft.work_order_version,
            "current_work_order_version": current_version,
            "work_order_status": work_order_status,
            "crew_assignment_ok": crew_ok,
            "crew_assignment_id": assignments[0].crew_assignment_id if crew_ok else None,
            "readiness_ok": readiness_ok,
            "readiness_id": readiness.readiness_id if readiness else None,
            "delivery_ok": delivery_ok,
            "receipt_id": receipt.receipt_id if receipt else None,
            "open_punch_count": open_count,
            "status_match_ok": status_match,
            "completed_at_ok": completed_ok,
            "missing": missing,
            "can_export": can_export,
        }

    @tool
    def preview_installation_completion(self, completion_id: str) -> dict:
        """Read the installation-completion export gates for an unsent draft.

        Read-only: no state changes. Reports the current work-order version and status, whether
        a SCHEDULED crew assignment, a passing readiness record and a delivery receipt cite the
        draft's version, the OPEN punch count, whether the draft status matches that count, and
        whether completed_at is at or after the readiness and delivery evidence.

        Args:
            completion_id: Unsent installation completion draft ID.

        Returns:
            A gate report with can_export, the cited evidence IDs, open_punch_count and a
            missing list naming every unmet gate. A missing draft is refused without a write.
        """
        try:
            cid = _req_str(completion_id, "completion_id")
            draft = self.config.installation_completion_drafts.get(cid)
            if draft is None:
                raise _ToolError(
                    "NOT_FOUND",
                    f"No unsent installation completion draft exists for {cid}.",
                    "completion_id",
                )
            return self._ic_gate_report(draft)
        except _ToolError as exc:
            return exc.response()

    @tool
    def export_installation_completion(self, completion_id: str) -> dict:
        """Export Alpine's installation completion to Highwood Builders and CedarWorks Millwork.

        Evaluates every gate before writing: the cited version must be the current ISSUED
        installation work order with a SCHEDULED crew assignment, a passing readiness record and
        a delivery receipt citing it, and completed_at must be at or after that evidence and not
        later than current_time. punch_list_count and punch_summary are derived from OPEN punch
        items at export and installed_by is forced to ALP-009.

        Args:
            completion_id: Unsent installation completion draft ID to export.

        Returns:
            Exactly the installation-completion wire object (completion_id, version,
            predecessor_version, status, work_order_id, work_order_version, completed_at,
            punch_list_count, punch_summary, installed_by). A failed gate refuses with no wire
            and no state change; the same payload is delivered to both recipients.
        """
        try:
            cid = _req_str(completion_id, "completion_id")
            draft = self.config.installation_completion_drafts.get(cid)
            if draft is None:
                raise _ToolError(
                    "NOT_FOUND",
                    f"No unsent installation completion draft exists for {cid}.",
                    "completion_id",
                )
            report = self._ic_gate_report(draft)
            if not report["can_export"]:
                raise _ToolError(
                    "GATE_FAILED",
                    "Installation completion gates are not satisfied: "
                    + "; ".join(report["missing"] or ["unknown gate"]),
                    "completion_id",
                )
            open_items = self._open_punch_items(draft.work_order_id)
            count = len(open_items)
            summary = self._punch_summary(open_items)
            wire = {
                "completion_id": draft.completion_id,
                "version": draft.version,
                "predecessor_version": draft.predecessor_version,
                "status": draft.status,
                "work_order_id": draft.work_order_id,
                "work_order_version": draft.work_order_version,
                "completed_at": draft.completed_at,
                "punch_list_count": count,
                "punch_summary": summary,
                "installed_by": INSTALLER_PARTY_ID,
            }
            now = self._now()
            record = InstallationCompletion(
                completion_id=draft.completion_id,
                version=draft.version,
                predecessor_version=draft.predecessor_version,
                status=draft.status,
                work_order_id=draft.work_order_id,
                work_order_version=draft.work_order_version,
                completed_at=draft.completed_at,
                punch_list_count=count,
                punch_summary=summary,
                installed_by=INSTALLER_PARTY_ID,
                is_draft=False,
                exported_at=now,
                recipient_copies=list(INSTALLATION_RECIPIENTS),
                retired_at=None,
                replacement_completion_id=None,
                retire_reason=None,
                is_current=True,
                created_at=draft.created_at,
                updated_at=now,
            )
            for prior in self.config.installation_completions.values():
                if prior.completion_id == draft.completion_id and prior.is_current:
                    prior.is_current = False
            del self.config.installation_completion_drafts[cid]
            self.config.installation_completions[
                f"{record.completion_id}:{record.version}"
            ] = record
            return wire
        except _ToolError as exc:
            return exc.response()

    @tool
    def retire_installation_completion(
        self,
        retired_completion_id: str,
        replacement_completion_id: str,
        retire_reason: str,
    ) -> dict:
        """Record a local replacement link for an installation completion sent under a wrong ID.

        Retirement is only for a wrong business ID: the replacement is a different sent
        completion ID exported normally. Neither wire payload is withdrawn or edited and both
        stay readable. A correction under the same ID uses a higher version instead.

        Args:
            retired_completion_id: Sent installation completion ID being retired.
            replacement_completion_id: Different sent installation completion ID carrying the
                corrected record.
            retire_reason: Non-empty reason retained for the wrong-ID retirement.

        Returns:
            The retirement link with completion_id, retired_at, retire_reason,
            replacement_completion_id and is_current false. Same-ID, unknown or already retired
            records are refused without a write.
        """
        try:
            retired_id = _req_str(retired_completion_id, "retired_completion_id")
            replacement_id = _req_str(replacement_completion_id, "replacement_completion_id")
            reason = _req_str(retire_reason, "retire_reason")
            if retired_id == replacement_id:
                raise _ToolError(
                    "STATE_CONFLICT",
                    "Retirement requires two different sent completion IDs; a same-ID correction "
                    "uses a higher version.",
                    "replacement_completion_id",
                )
            retired_rows = [
                row
                for row in self.config.installation_completions.values()
                if row.completion_id == retired_id
            ]
            if not retired_rows:
                raise _ToolError(
                    "NOT_FOUND",
                    f"No sent installation completion exists for {retired_id}.",
                    "retired_completion_id",
                )
            if any(row.retired_at is not None for row in retired_rows):
                raise _ToolError(
                    "STATE_CONFLICT",
                    f"{retired_id} is already retired.",
                    "retired_completion_id",
                )
            replacement_rows = [
                row
                for row in self.config.installation_completions.values()
                if row.completion_id == replacement_id
            ]
            if not replacement_rows:
                raise _ToolError(
                    "NOT_FOUND",
                    f"No sent installation completion exists for {replacement_id}; export the "
                    f"replacement completion first.",
                    "replacement_completion_id",
                )
            if any(row.retired_at is not None for row in replacement_rows):
                raise _ToolError(
                    "STATE_CONFLICT",
                    f"Replacement {replacement_id} is itself retired; name a current sent "
                    f"completion ID.",
                    "replacement_completion_id",
                )
            retired_at = self._now()
            for row in retired_rows:
                row.retired_at = retired_at
                row.retire_reason = reason
                row.replacement_completion_id = replacement_id
                row.is_current = False
            return {
                "completion_id": retired_id,
                "retired_at": retired_at,
                "retire_reason": reason,
                "replacement_completion_id": replacement_id,
                "is_current": False,
            }
        except _ToolError as exc:
            return exc.response()

    # ----------------------------------------------------------------- service export

    def _sc_gate_report(self, draft: ServiceCompletion) -> dict:
        now_dt = self._now_dt()
        rows = self._swo_rows(draft.service_work_order_id)
        current = max(rows, key=lambda row: row.version) if rows else None
        missing: List[str] = []
        current_version = None
        work_order_status = None
        if current is None:
            missing.append(
                f"no received service work order {draft.service_work_order_id}"
            )
        else:
            current_version = current.version
            work_order_status = current.status
            if draft.service_work_order_version != current.version:
                missing.append(
                    f"the draft cites {draft.service_work_order_id} "
                    f"v{draft.service_work_order_version} but the current version is "
                    f"v{current.version}; save a new draft against the current version"
                )
            elif current.status != "ISSUED":
                missing.append(
                    f"{draft.service_work_order_id} v{current.version} is CANCELLED and authorizes "
                    f"no service completion"
                )
        visits = [
            row
            for row in self.config.service_visits.values()
            if row.service_work_order_id == draft.service_work_order_id
            and row.service_work_order_version == draft.service_work_order_version
        ]
        if not visits:
            missing.append(
                f"no service visit recorded against {draft.service_work_order_id} "
                f"v{draft.service_work_order_version}"
            )
        latest_visit = None
        if visits:
            latest_visit = max(
                visits,
                key=lambda row: (date.fromisoformat(row.visit_date), row.visit_id),
            )
        resolved_dt = _parse_instant(draft.resolved_at, "resolved_at")
        resolved_ok = True
        if resolved_dt > now_dt:
            resolved_ok = False
            missing.append(
                f"resolved_at {draft.resolved_at} is later than current_time "
                f"{self.config.current_time}"
            )
        if latest_visit is not None:
            denver_resolved = _denver_date(resolved_dt)
            visit_date = date.fromisoformat(latest_visit.visit_date)
            if denver_resolved < visit_date:
                resolved_ok = False
                missing.append(
                    f"resolved_at {draft.resolved_at} is dated before the latest visit "
                    f"{latest_visit.visit_date} of {latest_visit.visit_id}"
                )
        if not draft.resolution_summary.strip():
            missing.append("resolution_summary must be non-empty")
        if not (0 < draft.labor_hours <= 24):
            missing.append("labor_hours must be greater than 0 and at most 24")
        if draft.parts_cost < 0:
            missing.append("parts_cost must be zero or greater")
        can_export = (
            not missing
            and draft.service_work_order_version == current_version
            and work_order_status == "ISSUED"
            and latest_visit is not None
            and resolved_ok
        )
        return {
            "service_completion_id": draft.service_completion_id,
            "service_work_order_id": draft.service_work_order_id,
            "service_work_order_version": draft.service_work_order_version,
            "current_work_order_version": current_version,
            "work_order_status": work_order_status,
            "visit_ok": latest_visit is not None,
            "visit_id": latest_visit.visit_id if latest_visit else None,
            "latest_visit_date": latest_visit.visit_date if latest_visit else None,
            "resolved_at_ok": resolved_ok,
            "missing": missing,
            "can_export": can_export,
        }

    @tool
    def export_service_completion(self, service_completion_id: str) -> dict:
        """Export Alpine's warranty service completion to CedarWorks Millwork.

        Evaluates every gate before writing: the cited version must be the current ISSUED
        service work order, at least one service visit must be recorded against that same
        version, and the America/Denver date of resolved_at must be on or after the latest visit
        and not later than current_time. RESOLVED, PARTS_PENDING and ESCALATED are all
        exportable; issuing a service completion does not close the GC's claim.

        Args:
            service_completion_id: Unsent service completion draft ID to export.

        Returns:
            Exactly the service-completion wire object (service_completion_id, version,
            predecessor_version, status, service_work_order_id, service_work_order_version,
            resolved_at, resolution_summary, labor_hours, parts_cost, currency). A failed gate
            refuses with no wire and no state change.
        """
        try:
            cid = _req_str(service_completion_id, "service_completion_id")
            draft = self.config.service_completion_drafts.get(cid)
            if draft is None:
                raise _ToolError(
                    "NOT_FOUND",
                    f"No unsent service completion draft exists for {cid}.",
                    "service_completion_id",
                )
            report = self._sc_gate_report(draft)
            if not report["can_export"]:
                raise _ToolError(
                    "GATE_FAILED",
                    "Service completion gates are not satisfied: "
                    + "; ".join(report["missing"] or ["unknown gate"]),
                    "service_completion_id",
                )
            wire = {
                "service_completion_id": draft.service_completion_id,
                "version": draft.version,
                "predecessor_version": draft.predecessor_version,
                "status": draft.status,
                "service_work_order_id": draft.service_work_order_id,
                "service_work_order_version": draft.service_work_order_version,
                "resolved_at": draft.resolved_at,
                "resolution_summary": draft.resolution_summary,
                "labor_hours": draft.labor_hours,
                "parts_cost": draft.parts_cost,
                "currency": draft.currency,
            }
            now = self._now()
            record = ServiceCompletion(
                service_completion_id=draft.service_completion_id,
                version=draft.version,
                predecessor_version=draft.predecessor_version,
                status=draft.status,
                service_work_order_id=draft.service_work_order_id,
                service_work_order_version=draft.service_work_order_version,
                resolved_at=draft.resolved_at,
                resolution_summary=draft.resolution_summary,
                labor_hours=draft.labor_hours,
                parts_cost=draft.parts_cost,
                currency="USD",
                is_draft=False,
                exported_at=now,
                recipient_copies=list(SERVICE_RECIPIENTS),
                retired_at=None,
                replacement_service_completion_id=None,
                retire_reason=None,
                is_current=True,
                created_at=draft.created_at,
                updated_at=now,
            )
            for prior in self.config.service_completions.values():
                if (
                    prior.service_completion_id == draft.service_completion_id
                    and prior.is_current
                ):
                    prior.is_current = False
            del self.config.service_completion_drafts[cid]
            self.config.service_completions[
                f"{record.service_completion_id}:{record.version}"
            ] = record
            return wire
        except _ToolError as exc:
            return exc.response()

    @tool
    def retire_service_completion(
        self,
        retired_service_completion_id: str,
        replacement_service_completion_id: str,
        retire_reason: str,
    ) -> dict:
        """Record a local replacement link for a service completion sent under a wrong ID.

        Retirement is only for a wrong business ID: the replacement is a different sent service
        completion ID exported normally. Neither wire payload is withdrawn or edited and both
        stay readable; CedarWorks Millwork decides case closure.

        Args:
            retired_service_completion_id: Sent service completion ID being retired.
            replacement_service_completion_id: Different sent service completion ID carrying the
                corrected record.
            retire_reason: Non-empty reason retained for the wrong-ID retirement.

        Returns:
            The retirement link with service_completion_id, retired_at, retire_reason,
            replacement_service_completion_id and is_current false. Same-ID, unknown or already
            retired records are refused without a write.
        """
        try:
            retired_id = _req_str(
                retired_service_completion_id, "retired_service_completion_id"
            )
            replacement_id = _req_str(
                replacement_service_completion_id, "replacement_service_completion_id"
            )
            reason = _req_str(retire_reason, "retire_reason")
            if retired_id == replacement_id:
                raise _ToolError(
                    "STATE_CONFLICT",
                    "Retirement requires two different sent service completion IDs; a same-ID "
                    "correction uses a higher version.",
                    "replacement_service_completion_id",
                )
            retired_rows = [
                row
                for row in self.config.service_completions.values()
                if row.service_completion_id == retired_id
            ]
            if not retired_rows:
                raise _ToolError(
                    "NOT_FOUND",
                    f"No sent service completion exists for {retired_id}.",
                    "retired_service_completion_id",
                )
            if any(row.retired_at is not None for row in retired_rows):
                raise _ToolError(
                    "STATE_CONFLICT", f"{retired_id} is already retired.", "retired_service_completion_id"
                )
            replacement_rows = [
                row
                for row in self.config.service_completions.values()
                if row.service_completion_id == replacement_id
            ]
            if not replacement_rows:
                raise _ToolError(
                    "NOT_FOUND",
                    f"No sent service completion exists for {replacement_id}; export the "
                    f"replacement completion first.",
                    "replacement_service_completion_id",
                )
            if any(row.retired_at is not None for row in replacement_rows):
                raise _ToolError(
                    "STATE_CONFLICT",
                    f"Replacement {replacement_id} is itself retired; name a current sent "
                    f"completion ID.",
                    "replacement_service_completion_id",
                )
            retired_at = self._now()
            for row in retired_rows:
                row.retired_at = retired_at
                row.retire_reason = reason
                row.replacement_service_completion_id = replacement_id
                row.is_current = False
            return {
                "service_completion_id": retired_id,
                "retired_at": retired_at,
                "retire_reason": reason,
                "replacement_service_completion_id": replacement_id,
                "is_current": False,
            }
        except _ToolError as exc:
            return exc.response()

    # ----------------------------------------------------------------- reads

    @tool
    def list_work_orders(
        self,
        kind: Literal["INSTALLATION", "SERVICE"],
        work_order_id: Optional[str] = None,
        version: Optional[int] = None,
        status: Optional[Literal["ISSUED", "CANCELLED"]] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List received installation or service work-order versions with Alpine's evidence.

        Read-only. Returns every wire field of each received version plus the local metadata
        received_at, is_current and superseded_by_version. When work_order_id is supplied the
        response also carries an evidence object with the Alpine records for that work order.

        Args:
            kind: INSTALLATION or SERVICE.
            work_order_id: Optional installation work_order_id or service_work_order_id filter.
            version: Optional exact version filter.
            status: Optional ISSUED or CANCELLED filter.
            current_only: When true, return only the highest version per business ID.
            limit: Maximum rows to return, at least 1 (default 50).
            offset: Number of rows to skip, zero or greater (default 0).

        Returns:
            kind, items (each received version), total, limit, offset, and evidence with
            crew_assignments, readiness_records, delivery_receipts and punch_items for an
            installation work order or service_visits for a service work order.
        """
        try:
            which = _req_enum(kind, ("INSTALLATION", "SERVICE"), "kind")
            limit_value = _req_int(limit, "limit")
            offset_value = _req_int(offset, "offset")
            if limit_value < 1:
                raise _ToolError("VALIDATION_ERROR", "limit must be at least 1.", "limit")
            if offset_value < 0:
                raise _ToolError("VALIDATION_ERROR", "offset must be zero or greater.", "offset")
            current_flag = _req_bool(current_only, "current_only")
            identifier = None
            if work_order_id is not None:
                identifier = _req_str(work_order_id, "work_order_id")
            version_value = None
            if version is not None:
                version_value = _req_int(version, "version")
            status_value = None
            if status is not None:
                status_value = _req_enum(status, ("ISSUED", "CANCELLED"), "status")

            evidence = None
            if which == "INSTALLATION":
                rows = sorted(
                    self.config.installation_work_orders.values(),
                    key=lambda row: (row.work_order_id, row.version),
                )
                serialized = [self._iwo_out(row) for row in rows]
                if identifier is not None:
                    evidence = {
                        "crew_assignments": [
                            self._assignment_out(row)
                            for row in sorted(
                                self.config.crew_assignments.values(),
                                key=lambda row: row.crew_assignment_id,
                            )
                            if row.work_order_id == identifier
                        ],
                        "readiness_records": [
                            self._readiness_out(row)
                            for row in self.config.readiness_records.values()
                            if row.work_order_id == identifier
                        ],
                        "delivery_receipts": [
                            self._receipt_out(row)
                            for row in self.config.delivery_receipts.values()
                            if row.work_order_id == identifier
                        ],
                        "punch_items": [
                            self._punch_out(row)
                            for row in sorted(
                                self.config.punch_items.values(),
                                key=lambda row: row.punch_item_id,
                            )
                            if row.work_order_id == identifier
                        ],
                    }
                filter_id_field = "work_order_id"
            else:
                rows = sorted(
                    self.config.service_work_orders.values(),
                    key=lambda row: (row.service_work_order_id, row.version),
                )
                serialized = [self._swo_out(row) for row in rows]
                if identifier is not None:
                    evidence = {
                        "service_visits": [
                            self._visit_out(row)
                            for row in sorted(
                                self.config.service_visits.values(),
                                key=lambda row: row.visit_id,
                            )
                            if row.service_work_order_id == identifier
                        ],
                    }
                filter_id_field = "service_work_order_id"

            selected = []
            for row in serialized:
                if identifier is not None and row.get(filter_id_field) != identifier:
                    continue
                if version_value is not None and row.get("version") != version_value:
                    continue
                if status_value is not None and row.get("status") != status_value:
                    continue
                if current_flag and not row.get("is_current"):
                    continue
                selected.append(row)
            result = {
                "kind": which,
                "items": selected[offset_value : offset_value + limit_value],
                "total": len(selected),
                "limit": limit_value,
                "offset": offset_value,
            }
            if evidence is not None:
                result["evidence"] = evidence
            return result
        except _ToolError as exc:
            return exc.response()

    @tool
    def list_completions(
        self,
        kind: Literal["INSTALLATION", "SERVICE"],
        completion_id: Optional[str] = None,
        version: Optional[int] = None,
        status: Optional[str] = None,
        current_only: bool = False,
        work_order_id: Optional[str] = None,
        include_drafts: bool = True,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List Alpine completion drafts, sent versions and local retirement links.

        Read-only. Installation rows carry the wire fields plus is_draft, exported_at,
        recipient_copies, retired_at, replacement_completion_id, retire_reason and derived
        is_current; service rows carry the parallel local fields.

        Args:
            kind: INSTALLATION or SERVICE.
            completion_id: Optional installation completion_id or service_completion_id filter.
            version: Optional exact version filter.
            status: Optional COMPLETE, COMPLETE_WITH_PUNCH or INCOMPLETE for installation, or
                RESOLVED, PARTS_PENDING or ESCALATED for service.
            current_only: When true, return only the highest non-retired sent version per ID and
                exclude drafts.
            work_order_id: Optional installation work_order_id or service_work_order_id filter.
            include_drafts: When true, include unsent drafts; ignored when current_only is true.
            limit: Maximum rows to return, at least 1 (default 50).
            offset: Number of rows to skip, zero or greater (default 0).

        Returns:
            kind, items (drafts included when requested), total, limit and offset. An empty items
            array is a normal result; an unknown kind is refused.
        """
        try:
            which = _req_enum(kind, ("INSTALLATION", "SERVICE"), "kind")
            limit_value = _req_int(limit, "limit")
            offset_value = _req_int(offset, "offset")
            if limit_value < 1:
                raise _ToolError("VALIDATION_ERROR", "limit must be at least 1.", "limit")
            if offset_value < 0:
                raise _ToolError("VALIDATION_ERROR", "offset must be zero or greater.", "offset")
            current_flag = _req_bool(current_only, "current_only")
            drafts_flag = _req_bool(include_drafts, "include_drafts")
            identifier = None
            if completion_id is not None:
                identifier = _req_str(completion_id, "completion_id")
            version_value = None
            if version is not None:
                version_value = _req_int(version, "version")
            work_order_filter = None
            if work_order_id is not None:
                work_order_filter = _req_str(work_order_id, "work_order_id")

            if which == "INSTALLATION":
                allowed_status = ("COMPLETE", "COMPLETE_WITH_PUNCH", "INCOMPLETE")
                id_field = "completion_id"
                wo_field = "work_order_id"
                best = self._ic_current_versions()
                rows = list(self.config.installation_completions.values())
                if drafts_flag and not current_flag:
                    rows.extend(self.config.installation_completion_drafts.values())
                serialize = self._ic_out
            else:
                allowed_status = ("RESOLVED", "PARTS_PENDING", "ESCALATED")
                id_field = "service_completion_id"
                wo_field = "service_work_order_id"
                best = self._sc_current_versions()
                rows = list(self.config.service_completions.values())
                if drafts_flag and not current_flag:
                    rows.extend(self.config.service_completion_drafts.values())
                serialize = self._sc_out

            status_value = None
            if status is not None:
                status_value = _req_enum(status, allowed_status, "status")

            selected = []
            ordered = sorted(
                rows,
                key=lambda row: (
                    getattr(row, id_field),
                    row.version,
                    0 if row.is_draft else 1,
                ),
            )
            for row in ordered:
                row_id = getattr(row, id_field)
                if identifier is not None and row_id != identifier:
                    continue
                if version_value is not None and row.version != version_value:
                    continue
                if status_value is not None and row.status != status_value:
                    continue
                if work_order_filter is not None and getattr(row, wo_field) != work_order_filter:
                    continue
                derived_current = (
                    (not row.is_draft)
                    and row.retired_at is None
                    and best.get(row_id) == row.version
                )
                if current_flag and not derived_current:
                    continue
                selected.append(serialize(row, derived_current))
            return {
                "kind": which,
                "items": selected[offset_value : offset_value + limit_value],
                "total": len(selected),
                "limit": limit_value,
                "offset": offset_value,
            }
        except _ToolError as exc:
            return exc.response()

    @tool
    def list_reference_data(self) -> dict:
        """Read Alpine's crews, installers, readiness codes, punch categories and references.

        Read-only and parameterless. The project object carries account CW-0142, opportunity
        OPP-2026-0017, the Whitefish site address, manufacturer facility CWM-KAL-01 and the
        America/Denver time zone used for every calendar date.

        Returns:
            The reference catalog with parties, project, crews, installers, readiness_codes
            (each with its mandatory flag), punch_categories and service_finding_codes.
        """
        return self.config.reference.model_dump()


DATABASE_SCHEMA = [
    ReferenceParty,
    ProjectReference,
    Crew,
    Installer,
    ReadinessCode,
    ReferenceCatalog,
    ReadinessItem,
    InstallationWorkOrderVersion,
    ServiceWorkOrderVersion,
    CrewAssignment,
    SiteReadinessRecord,
    MillworkDeliveryReceipt,
    PunchItem,
    InstallationCompletion,
    ServiceVisit,
    ServiceCompletion,
    AlpineInstallationState,
]

TOOL_CLASS = AlpineInstallation
