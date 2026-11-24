"""Cascade Retail Group store-development project-manager desk for SITE-MD-14.

Bend, Oregon Mill District storefront signage build-out (2026 season).  This member
owns the tenant sign order, its design approval, the acceptance and punch list, and
reads the versioned permit decisions, contractor completions and closeout packages
produced by the other four members of the ecosystem.
"""

import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Tuple
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, ValidationError, field_validator

from src.utils.decorator import tool


LA_TZ = ZoneInfo("America/Los_Angeles")
DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"
TIMESTAMP_PATTERN = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$"
CODE_PATTERN = r"^[A-Z][A-Z0-9_]*$"

SIGN_TYPES = ("ILLUMINATED_CHANNEL_LETTER",)
MOUNTINGS = ("WALL",)
PERMIT_DECISION_STATUSES = (
    "APPROVED",
    "DENIED",
    "REVISION_REQUIRED",
    "EXPIRED",
    "CANCELLED",
    "WITHDRAWN",
)
ACCEPTANCE_EXPORT_STATUSES = ("ACCEPTED", "ACCEPTED_WITH_PUNCH_LIST")

LIMITATIONS = [
    "PERMIT_APPLICATION_TO_SIGN_ORDER_LINKAGE_NOT_VERIFIABLE",
    "INSTALLATION_ORDER_TO_SIGN_ORDER_LINKAGE_NOT_VERIFIABLE",
    "PERMIT_CONDITIONS_NOT_CLEARABLE_HERE",
]

SIGN_ORDER_WIRE = (
    "sign_order_id",
    "version",
    "status",
    "store_id",
    "sign_package_id",
    "sign_type",
    "width_mm",
    "height_mm",
    "depth_mm",
    "electrical_load_watts",
    "mounting",
    "requested_install_date",
    "design_file_ref",
    "submitted_at",
    "supersedes_version",
)

PERMIT_DECISION_WIRE = (
    "permit_decision_id",
    "version",
    "status",
    "permit_application_id",
    "permit_application_version",
    "site_id",
    "sign_package_id",
    "approved_width_mm",
    "approved_height_mm",
    "approved_electrical_load_watts",
    "conditions",
    "denial_reason",
    "valid_through",
    "decided_at",
    "supersedes_version",
)

ELECTRICAL_COMPLETION_WIRE = (
    "electrical_completion_id",
    "version",
    "status",
    "electrical_work_order_id",
    "electrical_work_order_version",
    "permit_decision_id",
    "permit_decision_version",
    "completed_at",
    "circuit_count",
    "measured_load_watts",
    "inspection_status",
    "notes",
    "supersedes_version",
)

INSTALLATION_COMPLETION_WIRE = (
    "installation_completion_id",
    "version",
    "status",
    "installation_order_id",
    "installation_order_version",
    "permit_decision_id",
    "permit_decision_version",
    "completed_at",
    "sign_condition",
    "photo_refs",
    "punch_list",
    "supersedes_version",
)

CLOSEOUT_PACKAGE_WIRE = (
    "closeout_package_id",
    "version",
    "status",
    "sign_order_id",
    "sign_order_version",
    "permit_decision_id",
    "permit_decision_version",
    "electrical_completion_id",
    "electrical_completion_version",
    "installation_completion_id",
    "installation_completion_version",
    "warranty_start",
    "warranty_months",
    "issued_at",
    "supersedes_version",
)

ACCEPTANCE_WIRE = (
    "acceptance_id",
    "version",
    "status",
    "closeout_package_id",
    "closeout_package_version",
    "site_id",
    "accepted_at",
    "punch_list",
    "notes",
    "supersedes_version",
)


# --------------------------------------------------------------------------- #
# Validation helpers
# --------------------------------------------------------------------------- #


class _Refusal(Exception):
    """A controlled business refusal; nothing has been written when it is raised."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"success": False, "error": error}


def parse_timestamp(value: str) -> datetime:
    """Parse an ISO 8601 UTC wire timestamp into an aware UTC datetime."""
    if not isinstance(value, str):
        raise ValueError("must be an ISO 8601 UTC string")
    text = value.strip()
    if not re.fullmatch(TIMESTAMP_PATTERN, text):
        raise ValueError("must be ISO 8601 UTC such as 2026-04-06T15:30:00Z")
    candidate = text[:-1] + "+00:00" if text.endswith("Z") else text
    parsed = datetime.fromisoformat(candidate)
    if parsed.utcoffset() != timedelta(0):
        raise ValueError("must carry the UTC offset (Z or +00:00)")
    return parsed.astimezone(timezone.utc)


def parse_runtime_instant(value: str) -> datetime:
    """Parse the runtime clock; a value without an offset is read as UTC."""
    if not isinstance(value, str):
        raise ValueError("must be an ISO 8601 string")
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def parse_calendar_date(value: str) -> date:
    """Parse a YYYY-MM-DD calendar date evaluated in America/Los_Angeles."""
    if not isinstance(value, str):
        raise ValueError("must be a YYYY-MM-DD string")
    text = value.strip()
    if not re.fullmatch(DATE_PATTERN, text):
        raise ValueError("must use YYYY-MM-DD")
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise ValueError("is not a real calendar date")


def la_date(instant: datetime) -> date:
    """Return the America/Los_Angeles calendar date of a UTC instant."""
    return instant.astimezone(LA_TZ).date()


def iso_z(instant: datetime) -> str:
    """Render a UTC instant in the canonical wire form."""
    return instant.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _text(value, field: str, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a string.", field)
    if not allow_empty and not value.strip():
        raise _Refusal("INVALID_ARGUMENT", f"{field} must not be empty.", field)
    return value


def _integer(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be an integer.", field)
    if minimum is not None and value < minimum:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be at least {minimum}.", field)
    return value


def _enum_text(value, field: str, allowed: Tuple[str, ...]) -> str:
    text = _text(value, field)
    if text not in allowed:
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be one of {', '.join(allowed)}.",
            field,
        )
    return text


def _timestamp(value, field: str) -> datetime:
    try:
        return parse_timestamp(value)
    except ValueError as exc:
        raise _Refusal("INVALID_TIMESTAMP", f"{field} {exc}.", field)


def _calendar_date(value, field: str) -> date:
    try:
        return parse_calendar_date(value)
    except ValueError as exc:
        raise _Refusal("INVALID_DATE", f"{field} {exc}.", field)


def _code_list(values, field: str) -> List[str]:
    if not isinstance(values, list):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a list of uppercase codes.", field)
    codes: List[str] = []
    for index, value in enumerate(values):
        if not isinstance(value, str) or not re.fullmatch(CODE_PATTERN, value):
            raise _Refusal(
                "INVALID_ARGUMENT",
                f"{field}[{index}] must be an uppercase code such as PROVIDE_ENGINEER_STAMP_BEFORE_INSTALL.",
                field,
            )
        codes.append(value)
    return codes


def _text_list(values, field: str) -> List[str]:
    if not isinstance(values, list):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a list of strings.", field)
    out: List[str] = []
    for index, value in enumerate(values):
        if not isinstance(value, str):
            raise _Refusal("INVALID_ARGUMENT", f"{field}[{index}] must be a string.", field)
        out.append(value)
    return out


def _received_punch_list(values, field: str) -> List[Dict[str, str]]:
    if not isinstance(values, list):
        raise _Refusal("INVALID_PUNCH_LIST", f"{field} must be a list of objects.", field)
    out: List[Dict[str, str]] = []
    for index, entry in enumerate(values):
        if not isinstance(entry, dict):
            raise _Refusal("INVALID_PUNCH_LIST", f"{field}[{index}] must be an object.", field)
        cleaned: Dict[str, str] = {}
        for key, value in entry.items():
            if not isinstance(key, str) or not isinstance(value, str):
                raise _Refusal(
                    "INVALID_PUNCH_LIST",
                    f"{field}[{index}] must map string keys to string values.",
                    field,
                )
            cleaned[key] = value
        out.append(cleaned)
    return out


def _wire(model: BaseModel, fields: Tuple[str, ...]) -> dict:
    """Serialize exactly the documented wire fields of a stored record."""
    payload = {}
    for name in fields:
        value = getattr(model, name)
        if isinstance(value, list):
            payload[name] = [
                item.model_dump() if isinstance(item, BaseModel) else item for item in value
            ]
        else:
            payload[name] = value
    return payload


# --------------------------------------------------------------------------- #
# Database schema
# --------------------------------------------------------------------------- #


class Party(BaseModel):
    party_id: str = Field(description="Shared party identifier, e.g. PARTY-CRG.")
    name: str = Field(description="Party display name.")
    role: Literal[
        "TENANT",
        "FABRICATOR",
        "ELECTRICAL_CONTRACTOR",
        "INSTALLATION_CONTRACTOR",
        "PERMIT_AUTHORITY",
    ] = Field(description="Role of the party in the sign package.")


class ProjectReference(BaseModel):
    site_id: str = Field(default="SITE-MD-14", description="Fixed site identifier.")
    site_name: str = Field(
        default="Cascade Retail Group Mill District Store",
        description="Site display name.",
    )
    site_address: str = Field(
        default="850 NW Mill Street, Bend, OR 97701",
        description="Site street address in Bend, Deschutes County, Oregon.",
    )
    time_zone: str = Field(
        default="America/Los_Angeles",
        description="IANA time zone used for permit deadlines, install dates and season windows.",
    )
    sign_package_id: str = Field(
        default="PKG-MD14-STOREFRONT",
        description="Fixed sign package identifier.",
    )
    sign_package_name: str = Field(
        default="Mill District illuminated storefront sign package",
        description="Sign package display name.",
    )
    jurisdiction_id: str = Field(
        default="JUR-BEND-SIGN",
        description="Sign permit jurisdiction identifier.",
    )
    jurisdiction_name: str = Field(
        default="City of Bend Sign Permit Office",
        description="Sign permit jurisdiction name.",
    )
    season_start_date: str = Field(
        default="2026-03-01",
        description="First date of the 2026 Mill District build-out season (YYYY-MM-DD).",
    )
    season_end_date: str = Field(
        default="2026-10-31",
        description="Last date of the 2026 Mill District build-out season (YYYY-MM-DD).",
    )
    currency: str = Field(default="USD", description="Currency of record for the package.")
    parties: List[Party] = Field(
        default_factory=lambda: [
            Party(party_id="PARTY-CRG", name="Cascade Retail Group", role="TENANT"),
            Party(party_id="PARTY-SSW", name="Summit Sign Works", role="FABRICATOR"),
            Party(
                party_id="PARTY-VLE",
                name="VoltLine Electrical",
                role="ELECTRICAL_CONTRACTOR",
            ),
            Party(
                party_id="PARTY-ASI",
                name="Apex Sign Install",
                role="INSTALLATION_CONTRACTOR",
            ),
            Party(
                party_id="PARTY-BSP",
                name="City of Bend Sign Permit Office",
                role="PERMIT_AUTHORITY",
            ),
        ],
        description="Counterparty reference records used to identify wire producers and recipients.",
    )

    @field_validator("season_start_date", "season_end_date")
    @classmethod
    def _check_season_date(cls, value: str) -> str:
        parse_calendar_date(value)
        return value


class SignOrder(BaseModel):
    record_key: str = Field(description="Local record key '<sign_order_id>#<version>'.")
    sign_order_id: str = Field(description="Business ID, SO-2026-0017 in this scope.")
    version: int = Field(ge=1, description="Integer version; the highest version is current.")
    status: Literal["SUBMITTED"] = Field(description="Uppercase status; SUBMITTED in this scope.")
    store_id: str = Field(description="Store reference, fixed to SITE-MD-14.")
    sign_package_id: str = Field(
        description="Sign package reference, fixed to PKG-MD14-STOREFRONT."
    )
    sign_type: Literal["ILLUMINATED_CHANNEL_LETTER"] = Field(description="Sign type.")
    width_mm: int = Field(gt=0, description="Sign width in integer millimetres.")
    height_mm: int = Field(gt=0, description="Sign height in integer millimetres.")
    depth_mm: int = Field(gt=0, description="Sign depth in integer millimetres.")
    electrical_load_watts: int = Field(gt=0, description="Electrical load in integer watts.")
    mounting: Literal["WALL"] = Field(description="Mounting type.")
    requested_install_date: str = Field(
        pattern=DATE_PATTERN,
        description="Tenant-requested install date YYYY-MM-DD; not the scheduled install date.",
    )
    design_file_ref: str = Field(description="Tenant design file reference cited by this version.")
    submitted_at: str = Field(description="ISO 8601 UTC instant this version was submitted.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately prior version, or null when no predecessor."
    )

    @field_validator("requested_install_date")
    @classmethod
    def _check_install_date(cls, value: str) -> str:
        parse_calendar_date(value)
        return value

    @field_validator("submitted_at")
    @classmethod
    def _check_submitted_at(cls, value: str) -> str:
        parse_timestamp(value)
        return value


class DesignApproval(BaseModel):
    design_approval_id: str = Field(description="Local approval identifier.")
    sign_order_id: str = Field(description="Sign order business ID approved.")
    sign_order_version: int = Field(ge=1, description="Sign order version approved.")
    design_file_ref: str = Field(description="Approved design file reference.")
    approved_by: Literal["PARTY-CRG"] = Field(description="Approving party; fixed to PARTY-CRG.")
    approved_at: str = Field(description="ISO 8601 UTC approval instant.")
    note: Optional[str] = Field(default=None, description="Optional local note; null when omitted.")

    @field_validator("approved_at")
    @classmethod
    def _check_approved_at(cls, value: str) -> str:
        parse_timestamp(value)
        return value


class ReceivedPermitDecision(BaseModel):
    record_key: str = Field(description="Local record key '<permit_decision_id>#<version>'.")
    permit_decision_id: str = Field(description="Permit decision business ID.")
    version: int = Field(ge=1, description="Integer version; the highest version is current.")
    status: Literal[
        "APPROVED",
        "DENIED",
        "REVISION_REQUIRED",
        "EXPIRED",
        "CANCELLED",
        "WITHDRAWN",
    ] = Field(description="Uppercase decision status as received on the wire.")
    permit_application_id: str = Field(description="Permit application business ID cited.")
    permit_application_version: int = Field(ge=1, description="Permit application version cited.")
    site_id: str = Field(description="Site reference carried on the decision.")
    sign_package_id: str = Field(description="Sign package reference carried on the decision.")
    approved_width_mm: int = Field(ge=0, description="Approved width in integer millimetres.")
    approved_height_mm: int = Field(ge=0, description="Approved height in integer millimetres.")
    approved_electrical_load_watts: int = Field(
        ge=0, description="Approved electrical load in integer watts."
    )
    conditions: List[str] = Field(
        default_factory=list, description="Uppercase condition codes; may be empty."
    )
    denial_reason: Optional[str] = Field(
        default=None, description="Denial reason; null means no denial."
    )
    valid_through: str = Field(
        pattern=DATE_PATTERN, description="Last valid date YYYY-MM-DD in America/Los_Angeles."
    )
    decided_at: str = Field(description="ISO 8601 UTC decision instant.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately prior version, or null when no predecessor."
    )

    @field_validator("valid_through")
    @classmethod
    def _check_valid_through(cls, value: str) -> str:
        parse_calendar_date(value)
        return value

    @field_validator("decided_at")
    @classmethod
    def _check_decided_at(cls, value: str) -> str:
        parse_timestamp(value)
        return value

    @field_validator("conditions")
    @classmethod
    def _check_conditions(cls, value: List[str]) -> List[str]:
        for code in value:
            if not re.fullmatch(CODE_PATTERN, code):
                raise ValueError("condition codes must be uppercase tokens")
        return value


class ReceivedElectricalCompletion(BaseModel):
    record_key: str = Field(description="Local record key '<electrical_completion_id>#<version>'.")
    electrical_completion_id: str = Field(description="Electrical completion business ID.")
    version: int = Field(ge=1, description="Integer version; the highest version is current.")
    status: str = Field(
        pattern=CODE_PATTERN,
        description="Uppercase status as received; COMPLETED is the usable value.",
    )
    electrical_work_order_id: str = Field(description="Electrical work order business ID cited.")
    electrical_work_order_version: int = Field(
        ge=1, description="Electrical work order version cited."
    )
    permit_decision_id: str = Field(description="Permit decision business ID cited.")
    permit_decision_version: int = Field(ge=1, description="Permit decision version cited.")
    completed_at: str = Field(description="ISO 8601 UTC completion instant.")
    circuit_count: int = Field(ge=0, description="Number of electrical circuits.")
    measured_load_watts: int = Field(ge=0, description="Measured load in integer watts.")
    inspection_status: str = Field(pattern=CODE_PATTERN, description="Electrical inspection status.")
    notes: str = Field(description="Completion notes as supplied by VoltLine Electrical.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately prior version, or null when no predecessor."
    )

    @field_validator("completed_at")
    @classmethod
    def _check_completed_at(cls, value: str) -> str:
        parse_timestamp(value)
        return value


class ReceivedInstallationCompletion(BaseModel):
    record_key: str = Field(
        description="Local record key '<installation_completion_id>#<version>'."
    )
    installation_completion_id: str = Field(description="Installation completion business ID.")
    version: int = Field(ge=1, description="Integer version; the highest version is current.")
    status: str = Field(
        pattern=CODE_PATTERN,
        description="Uppercase status as received; COMPLETED is the usable value.",
    )
    installation_order_id: str = Field(description="Installation order business ID cited.")
    installation_order_version: int = Field(ge=1, description="Installation order version cited.")
    permit_decision_id: str = Field(description="Permit decision business ID cited.")
    permit_decision_version: int = Field(ge=1, description="Permit decision version cited.")
    completed_at: str = Field(description="ISO 8601 UTC physical installation completion instant.")
    sign_condition: str = Field(pattern=CODE_PATTERN, description="Installed sign condition code.")
    photo_refs: List[str] = Field(
        default_factory=list, description="Photo reference strings supplied by the installer."
    )
    punch_list: List[Dict[str, str]] = Field(
        default_factory=list,
        description="Defect entries supplied by Apex Sign Install; empty means no defects.",
    )
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately prior version, or null when no predecessor."
    )

    @field_validator("completed_at")
    @classmethod
    def _check_completed_at(cls, value: str) -> str:
        parse_timestamp(value)
        return value


class ReceivedCloseoutPackage(BaseModel):
    record_key: str = Field(description="Local record key '<closeout_package_id>#<version>'.")
    closeout_package_id: str = Field(description="Closeout package business ID.")
    version: int = Field(ge=1, description="Integer version; the highest version is current.")
    status: str = Field(
        pattern=CODE_PATTERN,
        description="Uppercase status as received; ISSUED is the usable value.",
    )
    sign_order_id: str = Field(description="Sign order business ID cited.")
    sign_order_version: int = Field(ge=1, description="Sign order version cited.")
    permit_decision_id: str = Field(description="Permit decision business ID cited.")
    permit_decision_version: int = Field(ge=1, description="Permit decision version cited.")
    electrical_completion_id: str = Field(description="Electrical completion business ID cited.")
    electrical_completion_version: int = Field(
        ge=1, description="Electrical completion version cited."
    )
    installation_completion_id: str = Field(description="Installation completion business ID cited.")
    installation_completion_version: int = Field(
        ge=1, description="Installation completion version cited."
    )
    warranty_start: str = Field(
        pattern=DATE_PATTERN, description="Warranty start date YYYY-MM-DD."
    )
    warranty_months: int = Field(ge=0, description="Warranty length in months.")
    issued_at: str = Field(description="ISO 8601 UTC issuance instant.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately prior version, or null when no predecessor."
    )

    @field_validator("warranty_start")
    @classmethod
    def _check_warranty_start(cls, value: str) -> str:
        parse_calendar_date(value)
        return value

    @field_validator("issued_at")
    @classmethod
    def _check_issued_at(cls, value: str) -> str:
        parse_timestamp(value)
        return value


class PunchListItem(BaseModel):
    item: str = Field(
        min_length=1, description="Punch-list item token, e.g. LETTER_G_ALIGNMENT."
    )
    due_date: str = Field(
        pattern=DATE_PATTERN, description="Date the punch item is due, YYYY-MM-DD."
    )

    @field_validator("due_date")
    @classmethod
    def _check_due_date(cls, value: str) -> str:
        parse_calendar_date(value)
        return value


class Acceptance(BaseModel):
    record_key: str = Field(description="Local record key '<acceptance_id>#<version>'.")
    acceptance_id: str = Field(description="Acceptance business ID.")
    version: int = Field(ge=1, description="Integer version; the highest version is current.")
    status: Literal["ACCEPTED", "ACCEPTED_WITH_PUNCH_LIST", "SUPERSEDED"] = Field(
        description="ACCEPTED, ACCEPTED_WITH_PUNCH_LIST, or the local terminal SUPERSEDED."
    )
    closeout_package_id: str = Field(description="Closeout package business ID cited.")
    closeout_package_version: int = Field(ge=1, description="Closeout package version cited.")
    site_id: str = Field(description="Site reference, fixed to SITE-MD-14.")
    accepted_at: str = Field(description="ISO 8601 UTC acceptance instant.")
    punch_list: List[PunchListItem] = Field(
        default_factory=list, description="Punch list entries; empty means no defects."
    )
    notes: str = Field(default="", description="Acceptance notes; may be empty.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately prior version, or null for version 1."
    )

    @field_validator("accepted_at")
    @classmethod
    def _check_accepted_at(cls, value: str) -> str:
        parse_timestamp(value)
        return value


def _opening_sign_orders() -> Dict[str, SignOrder]:
    """Opening fixture: SO-2026-0017 v1, already sent and processed by Summit Sign Works."""
    order = SignOrder(
        record_key="SO-2026-0017#1",
        sign_order_id="SO-2026-0017",
        version=1,
        status="SUBMITTED",
        store_id="SITE-MD-14",
        sign_package_id="PKG-MD14-STOREFRONT",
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
    return {order.record_key: order}


def _opening_design_approvals() -> Dict[str, DesignApproval]:
    """Opening fixture: the tenant approval that the sent v1 order already cites."""
    approval = DesignApproval(
        design_approval_id="DA-SO-2026-0017-V1",
        sign_order_id="SO-2026-0017",
        sign_order_version=1,
        design_file_ref="CRG-MD14-SIGN-A3",
        approved_by="PARTY-CRG",
        approved_at="2026-04-06T15:00:00Z",
        note="Tenant design sign-off",
    )
    return {approval.design_approval_id: approval}


class MainModel(BaseModel):
    """Complete state of the Cascade Retail Group store-development desk."""

    current_time: str = Field(
        default="2026-04-06T16:00:00+00:00",
        description="Runtime-owned clock; ISO 8601 UTC instant. Tools never advance it.",
    )
    project_reference: ProjectReference = Field(
        default_factory=ProjectReference,
        description="Read-only shared reference data for SITE-MD-14 and PKG-MD14-STOREFRONT.",
    )
    sign_orders: Dict[str, SignOrder] = Field(
        default_factory=_opening_sign_orders,
        description="Sign order versions keyed by '<sign_order_id>#<version>'.",
    )
    design_approvals: Dict[str, DesignApproval] = Field(
        default_factory=_opening_design_approvals,
        description="Local design approvals keyed by design_approval_id.",
    )
    permit_decisions: Dict[str, ReceivedPermitDecision] = Field(
        default_factory=dict,
        description="Received permit decision versions keyed by '<permit_decision_id>#<version>'.",
    )
    electrical_completions: Dict[str, ReceivedElectricalCompletion] = Field(
        default_factory=dict,
        description="Received electrical completion versions keyed by '<id>#<version>'.",
    )
    installation_completions: Dict[str, ReceivedInstallationCompletion] = Field(
        default_factory=dict,
        description="Received installation completion versions keyed by '<id>#<version>'.",
    )
    closeout_packages: Dict[str, ReceivedCloseoutPackage] = Field(
        default_factory=dict,
        description="Received closeout package versions keyed by '<id>#<version>'.",
    )
    acceptances: Dict[str, Acceptance] = Field(
        default_factory=dict,
        description="Exported tenant acceptance versions keyed by '<acceptance_id>#<version>'.",
    )

    @field_validator("current_time")
    @classmethod
    def _check_current_time(cls, value: str) -> str:
        parse_runtime_instant(value)
        return value


DATABASE_SCHEMA = [
    Party,
    ProjectReference,
    SignOrder,
    DesignApproval,
    ReceivedPermitDecision,
    ReceivedElectricalCompletion,
    ReceivedInstallationCompletion,
    ReceivedCloseoutPackage,
    PunchListItem,
    Acceptance,
    MainModel,
]


# --------------------------------------------------------------------------- #
# Authoring policy
# --------------------------------------------------------------------------- #

AUTHORING_POLICY = {
    "seed": ["/sign_orders", "/design_approvals", "/project_reference"],
    "advance": [
        "/permit_decisions",
        "/electrical_completions",
        "/installation_completions",
        "/closeout_packages",
    ],
    "protected": [
        "/sign_orders/*/sign_order_id",
        "/sign_orders/*/store_id",
        "/sign_orders/*/sign_package_id",
        "/acceptances",
    ],
    "collections": {
        "/sign_orders": {"key": "record_key"},
        "/design_approvals": {"key": "design_approval_id"},
        "/permit_decisions": {"key": "record_key"},
        "/electrical_completions": {"key": "record_key"},
        "/installation_completions": {"key": "record_key"},
        "/closeout_packages": {"key": "record_key"},
        "/acceptances": {"key": "record_key"},
    },
}


def _validate_chain(rows, id_field: str, label: str) -> None:
    """Every business ID must hold versions 1..n with supersedes_version linking them."""
    grouped: Dict[str, List[dict]] = {}
    for row in rows:
        grouped.setdefault(row[id_field], []).append(row)
    for biz_id in sorted(grouped):
        versions = sorted(grouped[biz_id], key=lambda row: row["version"])
        first = versions[0]
        if first["version"] != 1 or first["supersedes_version"] is not None:
            raise ValueError(
                f"{label} {biz_id}: version {first['version']} must be version 1 with "
                f"supersedes_version null; accepted shape is version 1 with null, then 2, 3, ..."
            )
        for previous, current in zip(versions, versions[1:]):
            if (
                current["version"] != previous["version"] + 1
                or current["supersedes_version"] != previous["version"]
            ):
                raise ValueError(
                    f"{label} {biz_id}: version {current['version']} must follow version "
                    f"{previous['version']} with supersedes_version {previous['version']}; got "
                    f"version {current['version']} with supersedes_version "
                    f"{current['supersedes_version']}"
                )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring of this desk. Never mutates inputs."""
    sign_orders = after.get("sign_orders") or {}
    design_approvals = after.get("design_approvals") or {}
    permit_decisions = after.get("permit_decisions") or {}
    electrical_completions = after.get("electrical_completions") or {}
    installation_completions = after.get("installation_completions") or {}
    closeout_packages = after.get("closeout_packages") or {}
    acceptances = after.get("acceptances") or {}

    _validate_chain(sign_orders.values(), "sign_order_id", "sign order")
    _validate_chain(permit_decisions.values(), "permit_decision_id", "permit decision")
    _validate_chain(
        electrical_completions.values(),
        "electrical_completion_id",
        "electrical completion",
    )
    _validate_chain(
        installation_completions.values(),
        "installation_completion_id",
        "installation completion",
    )
    _validate_chain(closeout_packages.values(), "closeout_package_id", "closeout package")
    _validate_chain(acceptances.values(), "acceptance_id", "acceptance")

    identity: Dict[str, Tuple[str, str]] = {}
    for row in sign_orders.values():
        biz_id = row["sign_order_id"]
        pair = (row["store_id"], row["sign_package_id"])
        if biz_id in identity and identity[biz_id] != pair:
            raise ValueError(
                f"sign order {biz_id}: store_id/sign_package_id {pair[0]}/{pair[1]} conflicts "
                f"with {identity[biz_id][0]}/{identity[biz_id][1]} already used by the same "
                f"business ID; a change of site or sign package requires a new sign order "
                f"business ID"
            )
        identity[biz_id] = pair

    for row in design_approvals.values():
        key = f"{row['sign_order_id']}#{row['sign_order_version']}"
        order = sign_orders.get(key)
        if order is None:
            raise ValueError(
                f"design approval {row['design_approval_id']}: sign order "
                f"{row['sign_order_id']} version {row['sign_order_version']} does not exist; "
                f"add that sign order version first"
            )
        if order["design_file_ref"] != row["design_file_ref"]:
            raise ValueError(
                f"design approval {row['design_approval_id']}: design_file_ref "
                f"{row['design_file_ref']} does not match sign order version design_file_ref "
                f"{order['design_file_ref']}"
            )


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #


class CascadeRetailGroup:
    """Cascade Retail Group store-development desk for the Mill District signage build-out."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers --------------------------------------------------- #

    def _now(self) -> datetime:
        try:
            return parse_runtime_instant(self.config.current_time)
        except ValueError as exc:
            raise _Refusal("INVALID_CURRENT_TIME", f"current_time {exc}.", "current_time")

    def _install(self, candidate: MainModel) -> None:
        self.config = MainModel.model_validate(candidate.model_dump())

    def _schema_refusal(self, exc: ValidationError) -> dict:
        errors = exc.errors()
        message = "The supplied record values do not satisfy the schema."
        field = None
        if errors:
            location = ".".join(str(part) for part in errors[0].get("loc", ()))
            message = f"{location}: {errors[0].get('msg', 'invalid value')}" if location else message
            field = location or None
        error = {"code": "INVALID_ARGUMENT", "message": message}
        if field is not None:
            error["field"] = field
        return {"success": False, "error": error}

    def _pagination(self, limit, offset) -> Tuple[int, int]:
        limit_value = 50 if limit is None else _integer(limit, "limit", minimum=1)
        offset_value = 0 if offset is None else _integer(offset, "offset", minimum=0)
        if limit_value > 200:
            raise _Refusal("INVALID_PAGINATION", "limit must be between 1 and 200.", "limit")
        return limit_value, offset_value

    @staticmethod
    def _version_of(rows, id_field: str, biz_id: str, version: int):
        for row in rows.values():
            if getattr(row, id_field) == biz_id and row.version == version:
                return row
        return None

    @staticmethod
    def _current_version(rows, id_field: str, biz_id: str):
        current = None
        for row in rows.values():
            if getattr(row, id_field) != biz_id:
                continue
            if current is None or row.version > current.version:
                current = row
        return current

    @staticmethod
    def _is_current_version(rows, id_field: str, biz_id: str, version: int) -> bool:
        current = CascadeRetailGroup._current_version(rows, id_field, biz_id)
        return current is not None and current.version == version

    @staticmethod
    def _current_records(rows, id_field: str) -> List[BaseModel]:
        grouped: Dict[str, List[BaseModel]] = {}
        for row in rows.values():
            grouped.setdefault(getattr(row, id_field), []).append(row)
        current: List[BaseModel] = []
        for biz_id in sorted(grouped):
            current.append(max(grouped[biz_id], key=lambda row: row.version))
        return current

    def _ensure_free(self, rows, record_key: str, label: str) -> None:
        if record_key in rows:
            raise _Refusal(
                "RECORD_KEY_CONFLICT",
                f"{label} record key {record_key} is already used by another record.",
                "version",
            )

    def _check_version_chain(
        self,
        rows,
        id_field: str,
        biz_id: str,
        version: int,
        supersedes,
        wire: dict,
        fields: Tuple[str, ...],
        label: str,
    ) -> None:
        """Refuse duplicates, conflicting duplicates and out-of-sequence imports."""
        held = {}
        for row in rows.values():
            if getattr(row, id_field) == biz_id:
                held[row.version] = row
        if version in held:
            if _wire(held[version], fields) == wire:
                raise _Refusal(
                    "DUPLICATE_IMPORT",
                    f"{label} {biz_id} version {version} is already held with identical values; "
                    f"nothing was stored.",
                    "version",
                )
            raise _Refusal(
                "CONFLICTING_DUPLICATE",
                f"{label} {biz_id} version {version} is already held with different values; a "
                f"held version cannot be overwritten, send a later version instead.",
                "version",
            )
        expected = max(held) + 1 if held else 1
        if version != expected:
            if version < expected:
                raise _Refusal(
                    "VERSION_NOT_CURRENT_NEXT",
                    f"{label} {biz_id} version {version} is not the next version; version "
                    f"{expected} is the only acceptable next version because version "
                    f"{expected - 1} is currently held.",
                    "version",
                )
            raise _Refusal(
                "MISSING_PREDECESSOR",
                f"{label} {biz_id} version {version} cannot be stored before version {expected}.",
                "version",
            )
        if expected == 1:
            if supersedes is not None:
                raise _Refusal(
                    "MISSING_PREDECESSOR",
                    f"{label} {biz_id} version 1 must carry supersedes_version null because no "
                    f"predecessor version is held.",
                    "supersedes_version",
                )
        elif supersedes != expected - 1:
            raise _Refusal(
                "MISSING_PREDECESSOR",
                f"{label} {biz_id} version {version} must carry supersedes_version {expected - 1}, "
                f"the currently held version.",
                "supersedes_version",
            )

    # -- acceptance gate ---------------------------------------------------- #

    def _permit_test(self, record: ReceivedPermitDecision, order: SignOrder, today: date):
        conditions = list(record.conditions)
        if record.status != "APPROVED":
            return False, f"PERMIT_{record.status}", {
                "status": record.status,
                "denial_reason": record.denial_reason,
                "outstanding_conditions": conditions,
            }
        if record.denial_reason is not None:
            return False, "PERMIT_DENIAL_REASON_PRESENT", {
                "status": record.status,
                "denial_reason": record.denial_reason,
                "outstanding_conditions": conditions,
            }
        if record.site_id != order.store_id or record.sign_package_id != order.sign_package_id:
            return False, "PERMIT_SITE_OR_PACKAGE_MISMATCH", {
                "site_id": record.site_id,
                "sign_package_id": record.sign_package_id,
            }
        if (
            record.approved_width_mm,
            record.approved_height_mm,
            record.approved_electrical_load_watts,
        ) != (order.width_mm, order.height_mm, order.electrical_load_watts):
            return False, "PERMIT_DIMENSIONS_OR_LOAD_MISMATCH", {
                "approved_width_mm": record.approved_width_mm,
                "approved_height_mm": record.approved_height_mm,
                "approved_electrical_load_watts": record.approved_electrical_load_watts,
                "sign_order_width_mm": order.width_mm,
                "sign_order_height_mm": order.height_mm,
                "sign_order_electrical_load_watts": order.electrical_load_watts,
            }
        if parse_calendar_date(record.valid_through) < today:
            return False, "PERMIT_EXPIRED", {
                "valid_through": record.valid_through,
                "evaluated_on": today.isoformat(),
            }
        return True, None, {
            "permit_application_id": record.permit_application_id,
            "permit_application_version": record.permit_application_version,
            "approved_width_mm": record.approved_width_mm,
            "approved_height_mm": record.approved_height_mm,
            "approved_electrical_load_watts": record.approved_electrical_load_watts,
            "outstanding_conditions": conditions,
            "valid_through": record.valid_through,
        }

    def _cited_permit_passes(
        self,
        decision_id: str,
        decision_version: int,
        order: SignOrder,
        today: date,
    ):
        record = self._version_of(
            self.config.permit_decisions, "permit_decision_id", decision_id, decision_version
        )
        if record is None:
            return False, "CITED_PERMIT_DECISION_NOT_HELD", {
                "permit_decision_id": decision_id,
                "permit_decision_version": decision_version,
            }
        if not self._is_current_version(
            self.config.permit_decisions, "permit_decision_id", decision_id, decision_version
        ):
            return False, "CITED_PERMIT_DECISION_SUPERSEDED", {
                "permit_decision_id": decision_id,
                "permit_decision_version": decision_version,
            }
        return self._permit_test(record, order, today)

    def _evaluate_permit(self, order: SignOrder, today: date):
        current = self._current_records(self.config.permit_decisions, "permit_decision_id")
        if not current:
            return False, None, None, "NO_CURRENT_APPROVED_PERMIT_DECISION", {}
        passing = []
        failures = []
        for record in current:
            passed, reason, details = self._permit_test(record, order, today)
            if passed:
                passing.append((record, details))
            else:
                failures.append((record, reason, details))
        if passing:
            record, details = max(
                passing,
                key=lambda item: (
                    parse_timestamp(item[0].decided_at),
                    item[0].permit_decision_id,
                ),
            )
            return True, record.permit_decision_id, record.version, None, details
        record, reason, details = max(
            failures,
            key=lambda item: (
                parse_timestamp(item[0].decided_at),
                item[0].permit_decision_id,
            ),
        )
        return False, record.permit_decision_id, record.version, reason, details

    def _evaluate_electrical(self, order: SignOrder, today: date):
        current = self._current_records(
            self.config.electrical_completions, "electrical_completion_id"
        )
        if not current:
            return False, None, None, "NO_CURRENT_COMPLETED_ELECTRICAL_COMPLETION", {}
        passing = []
        failures = []
        for record in current:
            if record.status != "COMPLETED":
                failures.append(
                    (record, f"ELECTRICAL_COMPLETION_{record.status}", {"status": record.status})
                )
                continue
            passed, reason, details = self._cited_permit_passes(
                record.permit_decision_id, record.permit_decision_version, order, today
            )
            if not passed:
                failures.append((record, reason, details))
                continue
            passing.append(
                (
                    record,
                    {
                        "electrical_work_order_id": record.electrical_work_order_id,
                        "electrical_work_order_version": record.electrical_work_order_version,
                        "permit_decision_id": record.permit_decision_id,
                        "permit_decision_version": record.permit_decision_version,
                        "completed_at": record.completed_at,
                        "circuit_count": record.circuit_count,
                        "measured_load_watts": record.measured_load_watts,
                        "inspection_status": record.inspection_status,
                        "notes": record.notes,
                    },
                )
            )
        if passing:
            record, details = max(
                passing,
                key=lambda item: (
                    parse_timestamp(item[0].completed_at),
                    item[0].electrical_completion_id,
                ),
            )
            return True, record.electrical_completion_id, record.version, None, details
        record, reason, details = max(
            failures,
            key=lambda item: (
                parse_timestamp(item[0].completed_at),
                item[0].electrical_completion_id,
            ),
        )
        return False, record.electrical_completion_id, record.version, reason, details

    def _evaluate_installation(self, order: SignOrder, today: date):
        current = self._current_records(
            self.config.installation_completions, "installation_completion_id"
        )
        if not current:
            return False, None, None, "NO_CURRENT_COMPLETED_INSTALLATION_COMPLETION", {}
        passing = []
        failures = []
        for record in current:
            if record.status != "COMPLETED":
                failures.append(
                    (record, f"INSTALLATION_COMPLETION_{record.status}", {"status": record.status})
                )
                continue
            passed, reason, details = self._cited_permit_passes(
                record.permit_decision_id, record.permit_decision_version, order, today
            )
            if not passed:
                failures.append((record, reason, details))
                continue
            passing.append(
                (
                    record,
                    {
                        "installation_order_id": record.installation_order_id,
                        "installation_order_version": record.installation_order_version,
                        "permit_decision_id": record.permit_decision_id,
                        "permit_decision_version": record.permit_decision_version,
                        "completed_at": record.completed_at,
                        "sign_condition": record.sign_condition,
                        "photo_refs": list(record.photo_refs),
                        "punch_list": [dict(entry) for entry in record.punch_list],
                    },
                )
            )
        if passing:
            record, details = max(
                passing,
                key=lambda item: (
                    parse_timestamp(item[0].completed_at),
                    item[0].installation_completion_id,
                ),
            )
            return True, record.installation_completion_id, record.version, None, details
        record, reason, details = max(
            failures,
            key=lambda item: (
                parse_timestamp(item[0].completed_at),
                item[0].installation_completion_id,
            ),
        )
        return False, record.installation_completion_id, record.version, reason, details

    def _evaluate_closeout(self, order: SignOrder):
        current = self._current_records(self.config.closeout_packages, "closeout_package_id")
        if not current:
            return False, None, None, "NO_CURRENT_ISSUED_CLOSEOUT_PACKAGE", {}
        passing = []
        failures = []
        for record in current:
            if record.status != "ISSUED":
                failures.append((record, f"CLOSEOUT_{record.status}", {"status": record.status}))
                continue
            if record.sign_order_id != order.sign_order_id:
                failures.append(
                    (record, "CLOSEOUT_SIGN_ORDER_MISMATCH", {"sign_order_id": record.sign_order_id})
                )
                continue
            if record.sign_order_version != order.version:
                failures.append(
                    (
                        record,
                        "CLOSEOUT_SIGN_ORDER_VERSION_NOT_CURRENT",
                        {
                            "sign_order_version": record.sign_order_version,
                            "current_sign_order_version": order.version,
                        },
                    )
                )
                continue
            cited = {
                "permit_decision": self._is_current_version(
                    self.config.permit_decisions,
                    "permit_decision_id",
                    record.permit_decision_id,
                    record.permit_decision_version,
                ),
                "electrical_completion": self._is_current_version(
                    self.config.electrical_completions,
                    "electrical_completion_id",
                    record.electrical_completion_id,
                    record.electrical_completion_version,
                ),
                "installation_completion": self._is_current_version(
                    self.config.installation_completions,
                    "installation_completion_id",
                    record.installation_completion_id,
                    record.installation_completion_version,
                ),
            }
            if not all(cited.values()):
                failures.append(
                    (record, "CLOSEOUT_CITED_RECORDS_NOT_CURRENT", {"cited_records_current": cited})
                )
                continue
            passing.append(
                (
                    record,
                    {
                        "sign_order_version": record.sign_order_version,
                        "issued_at": record.issued_at,
                        "warranty_start": record.warranty_start,
                        "warranty_months": record.warranty_months,
                        "cited_records_current": cited,
                    },
                )
            )
        if passing:
            record, details = max(
                passing,
                key=lambda item: (
                    parse_timestamp(item[0].issued_at),
                    item[0].closeout_package_id,
                ),
            )
            return True, record.closeout_package_id, record.version, None, details
        record, reason, details = max(
            failures,
            key=lambda item: (
                parse_timestamp(item[0].issued_at),
                item[0].closeout_package_id,
            ),
        )
        return False, record.closeout_package_id, record.version, reason, details

    @staticmethod
    def _criterion(name, passed, record_id, record_version, reason, details) -> dict:
        entry = {
            "name": name,
            "passed": passed,
            "reason": reason,
            "record_id": record_id,
            "record_version": record_version,
        }
        if details:
            entry["details"] = details
        return entry

    def _evaluate(self, sign_order_id: str) -> dict:
        order = self._current_version(self.config.sign_orders, "sign_order_id", sign_order_id)
        if order is None:
            raise _Refusal(
                "SIGN_ORDER_NOT_FOUND",
                f"No sign order exists for sign_order_id {sign_order_id}.",
                "sign_order_id",
            )
        today = la_date(self._now())
        criteria = [
            self._criterion("PERMIT", *self._evaluate_permit(order, today)),
            self._criterion("ELECTRICAL_COMPLETION", *self._evaluate_electrical(order, today)),
            self._criterion("INSTALLATION_COMPLETION", *self._evaluate_installation(order, today)),
            self._criterion("CLOSEOUT", *self._evaluate_closeout(order)),
        ]
        return {
            "evaluated_at": iso_z(self._now()),
            "sign_order_id": sign_order_id,
            "sign_order_version": order.version,
            "ready": all(item["passed"] for item in criteria),
            "criteria": criteria,
            "limitations": list(LIMITATIONS),
        }

    def _normalize_punch_list(self, raw, acceptance_date: date) -> List[PunchListItem]:
        if not isinstance(raw, list):
            raise _Refusal(
                "INVALID_PUNCH_LIST",
                "punch_list must be a list of {item, due_date} objects.",
                "punch_list",
            )
        entries: List[PunchListItem] = []
        for index, entry in enumerate(raw):
            if not isinstance(entry, dict):
                raise _Refusal(
                    "INVALID_PUNCH_LIST",
                    f"punch_list[{index}] must be an object with item and due_date.",
                    "punch_list",
                )
            if set(entry.keys()) != {"item", "due_date"}:
                raise _Refusal(
                    "INVALID_PUNCH_LIST",
                    f"punch_list[{index}] must contain exactly item and due_date; got "
                    f"{sorted(str(key) for key in entry.keys())}.",
                    "punch_list",
                )
            token = _text(entry["item"], f"punch_list[{index}].item")
            due = _calendar_date(entry["due_date"], f"punch_list[{index}].due_date")
            if due < acceptance_date:
                raise _Refusal(
                    "PUNCH_ITEM_DUE_BEFORE_ACCEPTANCE",
                    f"punch_list[{index}].due_date {entry['due_date']} is earlier than the "
                    f"acceptance date {acceptance_date.isoformat()} in {self.config.project_reference.time_zone}.",
                    "punch_list",
                )
            entries.append(PunchListItem(item=token, due_date=entry["due_date"]))
        return entries

    # -- producer tools ----------------------------------------------------- #

    @tool
    def export_sign_order(
        self,
        sign_order_id: str,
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
    ) -> dict:
        """Issue the next version of a tenant sign order to Summit Sign Works.

        Creates version current+1 of the existing business ID with status SUBMITTED and
        supersedes_version equal to the prior version. The store and sign package are fixed
        for this business ID; at least one business value must change. Nothing is written on
        refusal.

        Args:
            sign_order_id: Existing sign order business ID, e.g. SO-2026-0017.
            store_id: Store reference; must equal the existing store_id SITE-MD-14.
            sign_package_id: Sign package reference; must equal PKG-MD14-STOREFRONT.
            sign_type: Sign type; ILLUMINATED_CHANNEL_LETTER.
            width_mm: Sign width in integer millimetres; positive.
            height_mm: Sign height in integer millimetres; positive.
            depth_mm: Sign depth in integer millimetres; positive.
            electrical_load_watts: Electrical load in integer watts; positive.
            mounting: Mounting type; WALL.
            requested_install_date: Tenant-requested install date YYYY-MM-DD inside the
                2026-03-01..2026-10-31 season window (America/Los_Angeles).
            design_file_ref: Tenant design file reference cited by this version.
            submitted_at: ISO 8601 UTC submission instant; not before the prior version and
                not after current_time.

        Returns:
            The 15-key sign_order wire object of the new current version, or a refusal
            envelope with success=false and an error code plus the offending field.
        """
        try:
            sign_order_id = _text(sign_order_id, "sign_order_id")
            store_id = _text(store_id, "store_id")
            sign_package_id = _text(sign_package_id, "sign_package_id")
            design_file_ref = _text(design_file_ref, "design_file_ref")
            sign_type = _enum_text(sign_type, "sign_type", SIGN_TYPES)
            mounting = _enum_text(mounting, "mounting", MOUNTINGS)
            width_value = _integer(width_mm, "width_mm", minimum=1)
            height_value = _integer(height_mm, "height_mm", minimum=1)
            depth_value = _integer(depth_mm, "depth_mm", minimum=1)
            load_value = _integer(electrical_load_watts, "electrical_load_watts", minimum=1)
            submitted_dt = _timestamp(submitted_at, "submitted_at")
            install_date = _calendar_date(requested_install_date, "requested_install_date")

            current = self._current_version(
                self.config.sign_orders, "sign_order_id", sign_order_id
            )
            if current is None:
                raise _Refusal(
                    "SIGN_ORDER_NOT_FOUND",
                    f"No sign order {sign_order_id} is held by this desk.",
                    "sign_order_id",
                )
            if store_id != current.store_id:
                raise _Refusal(
                    "IDENTITY_CHANGE_REQUIRES_NEW_ID",
                    f"store_id {store_id} differs from the existing sign order store_id "
                    f"{current.store_id}; a new sign order business ID is required.",
                    "store_id",
                )
            if sign_package_id != current.sign_package_id:
                raise _Refusal(
                    "IDENTITY_CHANGE_REQUIRES_NEW_ID",
                    f"sign_package_id {sign_package_id} differs from the existing sign order "
                    f"sign_package_id {current.sign_package_id}; a new sign order business ID "
                    f"is required.",
                    "sign_package_id",
                )
            reference = self.config.project_reference
            season_start = parse_calendar_date(reference.season_start_date)
            season_end = parse_calendar_date(reference.season_end_date)
            if install_date < season_start or install_date > season_end:
                raise _Refusal(
                    "INSTALL_DATE_OUTSIDE_SEASON",
                    f"requested_install_date {requested_install_date} is outside the 2026 Mill "
                    f"District build-out window {reference.season_start_date}.."
                    f"{reference.season_end_date} in {reference.time_zone}.",
                    "requested_install_date",
                )
            prior_dt = parse_timestamp(current.submitted_at)
            if submitted_dt < prior_dt:
                raise _Refusal(
                    "SUBMITTED_AT_BEFORE_PRIOR_VERSION",
                    f"submitted_at {submitted_at} is before version {current.version} "
                    f"submitted_at {current.submitted_at}.",
                    "submitted_at",
                )
            now = self._now()
            if submitted_dt > now:
                raise _Refusal(
                    "SUBMITTED_AT_IN_FUTURE",
                    f"submitted_at {submitted_at} is after current_time {iso_z(now)}.",
                    "submitted_at",
                )
            business = (
                sign_type,
                width_value,
                height_value,
                depth_value,
                load_value,
                mounting,
                requested_install_date,
                design_file_ref,
            )
            existing = (
                current.sign_type,
                current.width_mm,
                current.height_mm,
                current.depth_mm,
                current.electrical_load_watts,
                current.mounting,
                current.requested_install_date,
                current.design_file_ref,
            )
            if business == existing:
                raise _Refusal(
                    "NO_CHANGE",
                    f"version {current.version} of {sign_order_id} already carries these "
                    f"values; change at least one of sign_type, dimensions, "
                    f"electrical_load_watts, mounting, requested_install_date or "
                    f"design_file_ref.",
                    "version",
                )
            candidate = self.config.model_copy(deep=True)
            new_version = current.version + 1
            record = SignOrder(
                record_key=f"{sign_order_id}#{new_version}",
                sign_order_id=sign_order_id,
                version=new_version,
                status="SUBMITTED",
                store_id=store_id,
                sign_package_id=sign_package_id,
                sign_type=sign_type,
                width_mm=width_value,
                height_mm=height_value,
                depth_mm=depth_value,
                electrical_load_watts=load_value,
                mounting=mounting,
                requested_install_date=requested_install_date,
                design_file_ref=design_file_ref,
                submitted_at=submitted_at,
                supersedes_version=current.version,
            )
            self._ensure_free(candidate.sign_orders, record.record_key, "sign order")
            candidate.sign_orders[record.record_key] = record
            self._install(candidate)
            return _wire(record, SIGN_ORDER_WIRE)
        except _Refusal as exc:
            return exc.envelope()
        except ValidationError as exc:
            return self._schema_refusal(exc)

    @tool
    def record_design_approval(
        self,
        sign_order_id: str,
        sign_order_version: int,
        design_file_ref: str,
        approved_at: str,
        note: Optional[str] = None,
    ) -> dict:
        """Record the tenant's design approval for one sign-order version.

        The approval is local commercial evidence, not a City of Bend determination. Repeat
        calls for the same order version correct the approval in place and keep its identifier.

        Args:
            sign_order_id: Sign order business ID whose version is being approved.
            sign_order_version: Existing sign order version being approved.
            design_file_ref: Approved design file reference; must equal that order version's
                design_file_ref.
            approved_at: ISO 8601 UTC approval instant; not after the order version's
                submitted_at and not after current_time.
            note: Optional local note; null when omitted.

        Returns:
            The stored design approval with design_approval_id, sign_order_id,
            sign_order_version, design_file_ref, approved_by PARTY-CRG, approved_at and note.
        """
        try:
            sign_order_id = _text(sign_order_id, "sign_order_id")
            version_value = _integer(sign_order_version, "sign_order_version", minimum=1)
            design_file_ref = _text(design_file_ref, "design_file_ref")
            approved_dt = _timestamp(approved_at, "approved_at")
            if note is not None:
                note = _text(note, "note", allow_empty=True)
            record = self._version_of(
                self.config.sign_orders, "sign_order_id", sign_order_id, version_value
            )
            if record is None:
                raise _Refusal(
                    "SIGN_ORDER_VERSION_NOT_FOUND",
                    f"Sign order {sign_order_id} version {version_value} is not held by this desk.",
                    "sign_order_version",
                )
            if design_file_ref != record.design_file_ref:
                raise _Refusal(
                    "DESIGN_REF_MISMATCH",
                    f"design_file_ref {design_file_ref} does not match the cited sign order "
                    f"version design_file_ref {record.design_file_ref}.",
                    "design_file_ref",
                )
            if approved_dt > parse_timestamp(record.submitted_at):
                raise _Refusal(
                    "APPROVAL_AFTER_ORDER_EXPORT",
                    f"approved_at {approved_at} is after sign order version {record.version} "
                    f"submitted_at {record.submitted_at}; approve the design before that "
                    f"version was exported.",
                    "approved_at",
                )
            now = self._now()
            if approved_dt > now:
                raise _Refusal(
                    "APPROVAL_IN_FUTURE",
                    f"approved_at {approved_at} is after current_time {iso_z(now)}.",
                    "approved_at",
                )
            approval_id = f"DA-{sign_order_id}-V{version_value}"
            approval = DesignApproval(
                design_approval_id=approval_id,
                sign_order_id=sign_order_id,
                sign_order_version=version_value,
                design_file_ref=design_file_ref,
                approved_by="PARTY-CRG",
                approved_at=approved_at,
                note=note,
            )
            candidate = self.config.model_copy(deep=True)
            candidate.design_approvals[approval_id] = approval
            self._install(candidate)
            return {
                "design_approval_id": approval.design_approval_id,
                "sign_order_id": approval.sign_order_id,
                "sign_order_version": approval.sign_order_version,
                "design_file_ref": approval.design_file_ref,
                "approved_by": approval.approved_by,
                "approved_at": approval.approved_at,
                "note": approval.note,
            }
        except _Refusal as exc:
            return exc.envelope()
        except ValidationError as exc:
            return self._schema_refusal(exc)

    @tool
    def export_acceptance(
        self,
        acceptance_id: str,
        closeout_package_id: str,
        closeout_package_version: int,
        site_id: str,
        accepted_at: str,
        status: Literal["ACCEPTED", "ACCEPTED_WITH_PUNCH_LIST"],
        punch_list: list,
        notes: str,
        supersede_acceptance_id: Optional[str] = None,
    ) -> dict:
        """Emit the tenant acceptance and punch list to Summit Sign Works.

        Acceptance is only emitted when the current permit decision, electrical completion,
        installation completion and closeout package all pass the acceptance gate for the
        current sign-order version. An existing acceptance_id gets the next version while
        keeping accepted_at and site_id; a wrong event time, site or subject needs a new
        acceptance_id plus supersede_acceptance_id. Acceptance is not payment.

        Args:
            acceptance_id: Acceptance business ID; an existing ID creates a later version, a
                new ID creates version 1.
            closeout_package_id: Current closeout package business ID being accepted.
            closeout_package_version: Current closeout package version being accepted.
            site_id: Site reference; must equal SITE-MD-14 and the sign order's store_id.
            accepted_at: ISO 8601 UTC acceptance instant; not before the closeout package's
                issued_at and not after current_time.
            status: ACCEPTED or ACCEPTED_WITH_PUNCH_LIST.
            punch_list: List of {item, due_date} objects; empty only for ACCEPTED, and each
                due_date is YYYY-MM-DD not earlier than the acceptance date.
            notes: Acceptance notes; may be empty.
            supersede_acceptance_id: Optional existing acceptance ID to retire locally as
                SUPERSEDED when issuing a new acceptance ID; the retired ID then has no
                current version, and both records stay readable.

        Returns:
            The 10-key acceptance wire object of the emitted version, or a refusal envelope
            naming the unmet prerequisite or invalid field; state is unchanged on refusal.
        """
        try:
            acceptance_id = _text(acceptance_id, "acceptance_id")
            closeout_package_id = _text(closeout_package_id, "closeout_package_id")
            closeout_version = _integer(
                closeout_package_version, "closeout_package_version", minimum=1
            )
            site_id = _text(site_id, "site_id")
            accepted_dt = _timestamp(accepted_at, "accepted_at")
            if status not in ACCEPTANCE_EXPORT_STATUSES:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "status must be ACCEPTED or ACCEPTED_WITH_PUNCH_LIST.",
                    "status",
                )
            notes = _text(notes, "notes", allow_empty=True)
            if supersede_acceptance_id is not None:
                supersede_acceptance_id = _text(
                    supersede_acceptance_id, "supersede_acceptance_id"
                )

            closeout = self._version_of(
                self.config.closeout_packages,
                "closeout_package_id",
                closeout_package_id,
                closeout_version,
            )
            if closeout is None:
                raise _Refusal(
                    "CLOSEOUT_PACKAGE_NOT_FOUND",
                    f"No closeout package {closeout_package_id} version {closeout_version} is "
                    f"held by this desk.",
                    "closeout_package_id",
                )
            if not self._is_current_version(
                self.config.closeout_packages,
                "closeout_package_id",
                closeout_package_id,
                closeout_version,
            ):
                raise _Refusal(
                    "CLOSEOUT_PACKAGE_NOT_CURRENT",
                    f"Closeout package {closeout_package_id} version {closeout_version} is not "
                    f"the current version held by this desk; a later closeout package version "
                    f"has arrived.",
                    "closeout_package_version",
                )

            evaluation = self._evaluate(closeout.sign_order_id)
            if not evaluation["ready"]:
                blocking = "; ".join(
                    f"{entry['name']}={entry['reason']}"
                    for entry in evaluation["criteria"]
                    if not entry["passed"]
                )
                raise _Refusal(
                    "ACCEPTANCE_PREREQUISITES_NOT_MET",
                    f"Current permit, electrical, installation and closeout evidence does not "
                    f"satisfy the acceptance gate: {blocking}.",
                    "closeout_package_id",
                )
            closeout_criterion = next(
                entry for entry in evaluation["criteria"] if entry["name"] == "CLOSEOUT"
            )
            if (
                closeout_criterion["record_id"] != closeout_package_id
                or closeout_criterion["record_version"] != closeout_version
            ):
                raise _Refusal(
                    "ACCEPTANCE_PREREQUISITES_NOT_MET",
                    f"The cited closeout package {closeout_package_id} version "
                    f"{closeout_version} is not the current passing closeout package "
                    f"({closeout_criterion['record_id']} version "
                    f"{closeout_criterion['record_version']}).",
                    "closeout_package_id",
                )
            order = self._current_version(
                self.config.sign_orders, "sign_order_id", closeout.sign_order_id
            )
            if site_id != self.config.project_reference.site_id or site_id != order.store_id:
                raise _Refusal(
                    "SITE_MISMATCH",
                    f"site_id {site_id} must equal {order.store_id} for sign order "
                    f"{order.sign_order_id}.",
                    "site_id",
                )
            now = self._now()
            if accepted_dt < parse_timestamp(closeout.issued_at):
                raise _Refusal(
                    "ACCEPTANCE_BEFORE_CLOSEOUT",
                    f"accepted_at {accepted_at} is before closeout package "
                    f"{closeout.closeout_package_id} version {closeout.version} issued_at "
                    f"{closeout.issued_at}.",
                    "accepted_at",
                )
            if accepted_dt > now:
                raise _Refusal(
                    "ACCEPTANCE_IN_FUTURE",
                    f"accepted_at {accepted_at} is after current_time {iso_z(now)}.",
                    "accepted_at",
                )

            entries = self._normalize_punch_list(punch_list, la_date(accepted_dt))
            if status == "ACCEPTED" and entries:
                raise _Refusal(
                    "PUNCH_LIST_NOT_ALLOWED",
                    "status ACCEPTED requires an empty punch_list; use "
                    "ACCEPTED_WITH_PUNCH_LIST when defects remain.",
                    "punch_list",
                )
            if status == "ACCEPTED_WITH_PUNCH_LIST" and not entries:
                raise _Refusal(
                    "PUNCH_LIST_REQUIRED",
                    "status ACCEPTED_WITH_PUNCH_LIST requires at least one {item, due_date} "
                    "entry.",
                    "punch_list",
                )

            candidate = self.config.model_copy(deep=True)
            held = sorted(
                (
                    row
                    for row in candidate.acceptances.values()
                    if row.acceptance_id == acceptance_id
                ),
                key=lambda row: row.version,
            )
            if supersede_acceptance_id is not None:
                if held:
                    raise _Refusal(
                        "ACCEPTANCE_ID_EXISTS",
                        f"acceptance_id {acceptance_id} already exists; retiring another "
                        f"acceptance requires a new acceptance_id.",
                        "acceptance_id",
                    )
                target = self._current_version(
                    candidate.acceptances, "acceptance_id", supersede_acceptance_id
                )
                if target is None:
                    raise _Refusal(
                        "ACCEPTANCE_NOT_FOUND",
                        f"No acceptance {supersede_acceptance_id} is held by this desk.",
                        "supersede_acceptance_id",
                    )
                if target.status == "SUPERSEDED":
                    raise _Refusal(
                        "SUPERSEDED_ACCEPTANCE_NOT_CURRENT",
                        f"Acceptance {supersede_acceptance_id} is already SUPERSEDED and cannot "
                        f"be retired again.",
                        "supersede_acceptance_id",
                    )
                candidate.acceptances[target.record_key] = target.model_copy(
                    update={"status": "SUPERSEDED"}
                )
                new_version = 1
                supersedes = None
            elif held:
                current = held[-1]
                if current.status == "SUPERSEDED":
                    raise _Refusal(
                        "SUPERSEDED_ACCEPTANCE_NOT_CURRENT",
                        f"Acceptance {acceptance_id} is SUPERSEDED and cannot take a new "
                        f"version; issue a new acceptance_id with supersede_acceptance_id.",
                        "acceptance_id",
                    )
                if accepted_dt != parse_timestamp(current.accepted_at):
                    raise _Refusal(
                        "EVENT_TIME_CHANGE_REQUIRES_NEW_ID",
                        f"accepted_at {accepted_at} differs from version {current.version} "
                        f"accepted_at {current.accepted_at}; a wrong acceptance event time "
                        f"requires a new acceptance_id with supersede_acceptance_id.",
                        "accepted_at",
                    )
                if site_id != current.site_id:
                    raise _Refusal(
                        "SUBJECT_CHANGE_REQUIRES_NEW_ID",
                        f"site_id {site_id} differs from version {current.version} site_id "
                        f"{current.site_id}; a wrong site or subject requires a new "
                        f"acceptance_id with supersede_acceptance_id.",
                        "site_id",
                    )
                new_version = current.version + 1
                supersedes = current.version
            else:
                new_version = 1
                supersedes = None

            record = Acceptance(
                record_key=f"{acceptance_id}#{new_version}",
                acceptance_id=acceptance_id,
                version=new_version,
                status=status,
                closeout_package_id=closeout_package_id,
                closeout_package_version=closeout_version,
                site_id=site_id,
                accepted_at=accepted_at,
                punch_list=entries,
                notes=notes,
                supersedes_version=supersedes,
            )
            self._ensure_free(candidate.acceptances, record.record_key, "acceptance")
            candidate.acceptances[record.record_key] = record
            self._install(candidate)
            return _wire(record, ACCEPTANCE_WIRE)
        except _Refusal as exc:
            return exc.envelope()
        except ValidationError as exc:
            return self._schema_refusal(exc)

    # -- receiving tools ---------------------------------------------------- #

    @tool
    def import_permit_decision(
        self,
        permit_decision_id: str,
        version: int,
        status: str,
        permit_application_id: str,
        permit_application_version: int,
        site_id: str,
        sign_package_id: str,
        approved_width_mm: int,
        approved_height_mm: int,
        approved_electrical_load_watts: int,
        conditions: list,
        denial_reason: Optional[str],
        valid_through: str,
        decided_at: str,
        supersedes_version: Optional[int],
    ) -> dict:
        """Receive and preserve a versioned City of Bend sign-permit decision wire.

        Every legitimate version is stored verbatim, including DENIED, REVISION_REQUIRED and
        EXPIRED decisions; the highest version is current. Version 1 requires
        supersedes_version null and a later version must be exactly current+1 superseding the
        version held here. An exact duplicate, a conflicting same-version duplicate and an
        out-of-sequence version are refused without writing.

        Args:
            permit_decision_id: Permit decision business ID, e.g. PD-2026-0042.
            version: Integer version; highest version is current.
            status: APPROVED, DENIED, REVISION_REQUIRED, EXPIRED, CANCELLED or WITHDRAWN.
            permit_application_id: Permit application business ID cited by the decision.
            permit_application_version: Permit application version cited by the decision.
            site_id: Site reference on the decision, SITE-MD-14 for this package.
            sign_package_id: Sign package reference on the decision.
            approved_width_mm: Approved width in integer millimetres.
            approved_height_mm: Approved height in integer millimetres.
            approved_electrical_load_watts: Approved electrical load in integer watts.
            conditions: List of uppercase condition codes; may be empty.
            denial_reason: Denial reason text, or null when the decision denies nothing.
            valid_through: Last valid date YYYY-MM-DD in America/Los_Angeles.
            decided_at: ISO 8601 UTC decision instant.
            supersedes_version: Immediately prior version, or null for version 1.

        Returns:
            The stored permit decision wire fields plus is_current, or a refusal envelope with
            DUPLICATE_IMPORT, CONFLICTING_DUPLICATE, VERSION_NOT_CURRENT_NEXT or
            MISSING_PREDECESSOR and no state change.
        """
        try:
            permit_decision_id = _text(permit_decision_id, "permit_decision_id")
            version_value = _integer(version, "version", minimum=1)
            status_value = _enum_text(status, "status", PERMIT_DECISION_STATUSES)
            permit_application_id = _text(permit_application_id, "permit_application_id")
            application_version = _integer(
                permit_application_version, "permit_application_version", minimum=1
            )
            site_id = _text(site_id, "site_id")
            sign_package_id = _text(sign_package_id, "sign_package_id")
            width_value = _integer(approved_width_mm, "approved_width_mm", minimum=0)
            height_value = _integer(approved_height_mm, "approved_height_mm", minimum=0)
            load_value = _integer(
                approved_electrical_load_watts, "approved_electrical_load_watts", minimum=0
            )
            condition_codes = _code_list(conditions, "conditions")
            if denial_reason is not None:
                denial_reason = _text(denial_reason, "denial_reason")
            _calendar_date(valid_through, "valid_through")
            _timestamp(decided_at, "decided_at")
            if supersedes_version is not None:
                supersedes_version = _integer(
                    supersedes_version, "supersedes_version", minimum=1
                )

            record = ReceivedPermitDecision(
                record_key=f"{permit_decision_id}#{version_value}",
                permit_decision_id=permit_decision_id,
                version=version_value,
                status=status_value,
                permit_application_id=permit_application_id,
                permit_application_version=application_version,
                site_id=site_id,
                sign_package_id=sign_package_id,
                approved_width_mm=width_value,
                approved_height_mm=height_value,
                approved_electrical_load_watts=load_value,
                conditions=condition_codes,
                denial_reason=denial_reason,
                valid_through=valid_through,
                decided_at=decided_at,
                supersedes_version=supersedes_version,
            )
            wire = _wire(record, PERMIT_DECISION_WIRE)
            candidate = self.config.model_copy(deep=True)
            self._check_version_chain(
                candidate.permit_decisions,
                "permit_decision_id",
                permit_decision_id,
                version_value,
                supersedes_version,
                wire,
                PERMIT_DECISION_WIRE,
                "permit decision",
            )
            candidate.permit_decisions[record.record_key] = record
            self._install(candidate)
            payload = dict(wire)
            payload["is_current"] = True
            return payload
        except _Refusal as exc:
            return exc.envelope()
        except ValidationError as exc:
            return self._schema_refusal(exc)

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
        """Receive and preserve a versioned VoltLine Electrical completion wire.

        Every legitimate version is stored verbatim, including non-COMPLETED statuses; the
        highest version is current. Version 1 requires supersedes_version null and a later
        version must be exactly current+1 superseding the version held here. Exact duplicates,
        conflicting same-version duplicates and out-of-sequence versions are refused without
        writing.

        Args:
            electrical_completion_id: Electrical completion business ID, e.g. EC-2026-0009.
            version: Integer version; highest version is current.
            status: Uppercase status; COMPLETED is the value usable for acceptance.
            electrical_work_order_id: Electrical work order business ID cited.
            electrical_work_order_version: Electrical work order version cited.
            permit_decision_id: Permit decision business ID cited.
            permit_decision_version: Permit decision version cited.
            completed_at: ISO 8601 UTC completion instant.
            circuit_count: Number of electrical circuits; recorded evidence, not a gate.
            measured_load_watts: Measured load in integer watts; recorded evidence.
            inspection_status: Electrical inspection status code; recorded evidence.
            notes: Completion notes as supplied by VoltLine Electrical; may be empty.
            supersedes_version: Immediately prior version, or null for version 1.

        Returns:
            The stored completion wire fields plus is_current and cited_permit_decision_held,
            or a refusal envelope with a duplicate or out-of-sequence error code and no state
            change.
        """
        try:
            electrical_completion_id = _text(
                electrical_completion_id, "electrical_completion_id"
            )
            version_value = _integer(version, "version", minimum=1)
            status_value = _text(status, "status")
            if not re.fullmatch(CODE_PATTERN, status_value):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "status must be an uppercase code such as COMPLETED.",
                    "status",
                )
            work_order_id = _text(electrical_work_order_id, "electrical_work_order_id")
            work_order_version = _integer(
                electrical_work_order_version, "electrical_work_order_version", minimum=1
            )
            permit_decision_id = _text(permit_decision_id, "permit_decision_id")
            permit_decision_version = _integer(
                permit_decision_version, "permit_decision_version", minimum=1
            )
            _timestamp(completed_at, "completed_at")
            circuits = _integer(circuit_count, "circuit_count", minimum=0)
            measured = _integer(measured_load_watts, "measured_load_watts", minimum=0)
            inspection = _text(inspection_status, "inspection_status")
            if not re.fullmatch(CODE_PATTERN, inspection):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "inspection_status must be an uppercase code such as PASSED.",
                    "inspection_status",
                )
            notes = _text(notes, "notes", allow_empty=True)
            if supersedes_version is not None:
                supersedes_version = _integer(
                    supersedes_version, "supersedes_version", minimum=1
                )

            record = ReceivedElectricalCompletion(
                record_key=f"{electrical_completion_id}#{version_value}",
                electrical_completion_id=electrical_completion_id,
                version=version_value,
                status=status_value,
                electrical_work_order_id=work_order_id,
                electrical_work_order_version=work_order_version,
                permit_decision_id=permit_decision_id,
                permit_decision_version=permit_decision_version,
                completed_at=completed_at,
                circuit_count=circuits,
                measured_load_watts=measured,
                inspection_status=inspection,
                notes=notes,
                supersedes_version=supersedes_version,
            )
            wire = _wire(record, ELECTRICAL_COMPLETION_WIRE)
            candidate = self.config.model_copy(deep=True)
            self._check_version_chain(
                candidate.electrical_completions,
                "electrical_completion_id",
                electrical_completion_id,
                version_value,
                supersedes_version,
                wire,
                ELECTRICAL_COMPLETION_WIRE,
                "electrical completion",
            )
            candidate.electrical_completions[record.record_key] = record
            self._install(candidate)
            payload = dict(wire)
            payload["is_current"] = True
            payload["cited_permit_decision_held"] = (
                self._version_of(
                    self.config.permit_decisions,
                    "permit_decision_id",
                    permit_decision_id,
                    permit_decision_version,
                )
                is not None
            )
            return payload
        except _Refusal as exc:
            return exc.envelope()
        except ValidationError as exc:
            return self._schema_refusal(exc)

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
        photo_refs: list,
        punch_list: list,
        supersedes_version: Optional[int],
    ) -> dict:
        """Receive and preserve a versioned Apex Sign Install completion wire.

        This is the record of the physical installation event. Every legitimate version is
        stored verbatim, including non-COMPLETED statuses and any punch-list entries; the
        highest version is current. Version 1 requires supersedes_version null and a later
        version must be exactly current+1 superseding the version held here.

        Args:
            installation_completion_id: Installation completion business ID, IC-2026-0017.
            version: Integer version; highest version is current.
            status: Uppercase status; COMPLETED is the value usable for acceptance.
            installation_order_id: Installation order business ID cited.
            installation_order_version: Installation order version cited.
            permit_decision_id: Permit decision business ID cited.
            permit_decision_version: Permit decision version cited.
            completed_at: ISO 8601 UTC physical installation completion instant.
            sign_condition: Installed sign condition code, e.g. INSTALLED_NO_DEFECTS.
            photo_refs: List of photo reference strings.
            punch_list: List of defect objects supplied by the installer; empty means none.
            supersedes_version: Immediately prior version, or null for version 1.

        Returns:
            The stored completion wire fields plus is_current and cited_permit_decision_held,
            or a refusal envelope with a duplicate or out-of-sequence error code and no state
            change.
        """
        try:
            installation_completion_id = _text(
                installation_completion_id, "installation_completion_id"
            )
            version_value = _integer(version, "version", minimum=1)
            status_value = _text(status, "status")
            if not re.fullmatch(CODE_PATTERN, status_value):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "status must be an uppercase code such as COMPLETED.",
                    "status",
                )
            order_id = _text(installation_order_id, "installation_order_id")
            order_version = _integer(
                installation_order_version, "installation_order_version", minimum=1
            )
            permit_decision_id = _text(permit_decision_id, "permit_decision_id")
            permit_decision_version = _integer(
                permit_decision_version, "permit_decision_version", minimum=1
            )
            _timestamp(completed_at, "completed_at")
            condition = _text(sign_condition, "sign_condition")
            if not re.fullmatch(CODE_PATTERN, condition):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "sign_condition must be an uppercase code such as INSTALLED_NO_DEFECTS.",
                    "sign_condition",
                )
            photos = _text_list(photo_refs, "photo_refs")
            defects = _received_punch_list(punch_list, "punch_list")
            if supersedes_version is not None:
                supersedes_version = _integer(
                    supersedes_version, "supersedes_version", minimum=1
                )

            record = ReceivedInstallationCompletion(
                record_key=f"{installation_completion_id}#{version_value}",
                installation_completion_id=installation_completion_id,
                version=version_value,
                status=status_value,
                installation_order_id=order_id,
                installation_order_version=order_version,
                permit_decision_id=permit_decision_id,
                permit_decision_version=permit_decision_version,
                completed_at=completed_at,
                sign_condition=condition,
                photo_refs=photos,
                punch_list=defects,
                supersedes_version=supersedes_version,
            )
            wire = _wire(record, INSTALLATION_COMPLETION_WIRE)
            candidate = self.config.model_copy(deep=True)
            self._check_version_chain(
                candidate.installation_completions,
                "installation_completion_id",
                installation_completion_id,
                version_value,
                supersedes_version,
                wire,
                INSTALLATION_COMPLETION_WIRE,
                "installation completion",
            )
            candidate.installation_completions[record.record_key] = record
            self._install(candidate)
            payload = dict(wire)
            payload["is_current"] = True
            payload["cited_permit_decision_held"] = (
                self._version_of(
                    self.config.permit_decisions,
                    "permit_decision_id",
                    permit_decision_id,
                    permit_decision_version,
                )
                is not None
            )
            return payload
        except _Refusal as exc:
            return exc.envelope()
        except ValidationError as exc:
            return self._schema_refusal(exc)

    @tool
    def import_closeout_package(
        self,
        closeout_package_id: str,
        version: int,
        status: str,
        sign_order_id: str,
        sign_order_version: int,
        permit_decision_id: str,
        permit_decision_version: int,
        electrical_completion_id: str,
        electrical_completion_version: int,
        installation_completion_id: str,
        installation_completion_version: int,
        warranty_start: str,
        warranty_months: int,
        issued_at: str,
        supersedes_version: Optional[int],
    ) -> dict:
        """Receive and preserve a versioned Summit Sign Works closeout package wire.

        Every legitimate version is stored verbatim and the highest version is current.
        Version 1 requires supersedes_version null and a later version must be exactly
        current+1 superseding the version held here. Exact duplicates, conflicting
        same-version duplicates and out-of-sequence versions are refused without writing.

        Args:
            closeout_package_id: Closeout package business ID, e.g. CP-2026-0017.
            version: Integer version; highest version is current.
            status: Uppercase status; ISSUED is the value usable for acceptance.
            sign_order_id: Sign order business ID cited by the closeout.
            sign_order_version: Sign order version cited; must be current for acceptance.
            permit_decision_id: Permit decision business ID cited.
            permit_decision_version: Permit decision version cited.
            electrical_completion_id: Electrical completion business ID cited.
            electrical_completion_version: Electrical completion version cited.
            installation_completion_id: Installation completion business ID cited.
            installation_completion_version: Installation completion version cited.
            warranty_start: Warranty start date YYYY-MM-DD.
            warranty_months: Warranty length in integer months.
            issued_at: ISO 8601 UTC issuance instant.
            supersedes_version: Immediately prior version, or null for version 1.

        Returns:
            The stored closeout wire fields plus is_current and cited_records_current, which
            flags whether each cited permit, electrical and installation version is the one
            currently held here.
        """
        try:
            closeout_package_id = _text(closeout_package_id, "closeout_package_id")
            version_value = _integer(version, "version", minimum=1)
            status_value = _text(status, "status")
            if not re.fullmatch(CODE_PATTERN, status_value):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "status must be an uppercase code such as ISSUED.",
                    "status",
                )
            sign_order_id = _text(sign_order_id, "sign_order_id")
            sign_order_version_value = _integer(
                sign_order_version, "sign_order_version", minimum=1
            )
            permit_decision_id = _text(permit_decision_id, "permit_decision_id")
            permit_decision_version = _integer(
                permit_decision_version, "permit_decision_version", minimum=1
            )
            electrical_completion_id = _text(
                electrical_completion_id, "electrical_completion_id"
            )
            electrical_completion_version = _integer(
                electrical_completion_version, "electrical_completion_version", minimum=1
            )
            installation_completion_id = _text(
                installation_completion_id, "installation_completion_id"
            )
            installation_completion_version = _integer(
                installation_completion_version, "installation_completion_version", minimum=1
            )
            _calendar_date(warranty_start, "warranty_start")
            months = _integer(warranty_months, "warranty_months", minimum=0)
            _timestamp(issued_at, "issued_at")
            if supersedes_version is not None:
                supersedes_version = _integer(
                    supersedes_version, "supersedes_version", minimum=1
                )

            record = ReceivedCloseoutPackage(
                record_key=f"{closeout_package_id}#{version_value}",
                closeout_package_id=closeout_package_id,
                version=version_value,
                status=status_value,
                sign_order_id=sign_order_id,
                sign_order_version=sign_order_version_value,
                permit_decision_id=permit_decision_id,
                permit_decision_version=permit_decision_version,
                electrical_completion_id=electrical_completion_id,
                electrical_completion_version=electrical_completion_version,
                installation_completion_id=installation_completion_id,
                installation_completion_version=installation_completion_version,
                warranty_start=warranty_start,
                warranty_months=months,
                issued_at=issued_at,
                supersedes_version=supersedes_version,
            )
            wire = _wire(record, CLOSEOUT_PACKAGE_WIRE)
            candidate = self.config.model_copy(deep=True)
            self._check_version_chain(
                candidate.closeout_packages,
                "closeout_package_id",
                closeout_package_id,
                version_value,
                supersedes_version,
                wire,
                CLOSEOUT_PACKAGE_WIRE,
                "closeout package",
            )
            candidate.closeout_packages[record.record_key] = record
            self._install(candidate)
            payload = dict(wire)
            payload["is_current"] = True
            payload["cited_records_current"] = {
                "permit_decision": self._is_current_version(
                    self.config.permit_decisions,
                    "permit_decision_id",
                    permit_decision_id,
                    permit_decision_version,
                ),
                "electrical_completion": self._is_current_version(
                    self.config.electrical_completions,
                    "electrical_completion_id",
                    electrical_completion_id,
                    electrical_completion_version,
                ),
                "installation_completion": self._is_current_version(
                    self.config.installation_completions,
                    "installation_completion_id",
                    installation_completion_id,
                    installation_completion_version,
                ),
            }
            return payload
        except _Refusal as exc:
            return exc.envelope()
        except ValidationError as exc:
            return self._schema_refusal(exc)

    # -- derived read ------------------------------------------------------- #

    @tool
    def check_acceptance_prerequisites(self, sign_order_id: str) -> dict:
        """Evaluate the held permit, electrical, installation and closeout evidence.

        Read-only. Tests each criterion against the current version of the supplied sign
        order: a current APPROVED permit decision matching the order's approved dimensions and
        load and unexpired in America/Los_Angeles, current COMPLETED electrical and
        installation completions citing that decision, and a current ISSUED closeout package
        citing the current versions and the current sign_order_version. Permit conditions and
        inspection evidence are reported but do not block.

        Args:
            sign_order_id: Sign order business ID whose current version is being tested,
                e.g. SO-2026-0017.

        Returns:
            ready plus evaluated_at, sign_order_version, one entry per criterion with passed,
            reason, record_id and optional details, and the limitations this desk cannot
            verify. A refusal envelope is returned when the sign order is unknown.
        """
        try:
            sign_order_id = _text(sign_order_id, "sign_order_id")
            return self._evaluate(sign_order_id)
        except _Refusal as exc:
            return exc.envelope()
        except ValidationError as exc:
            return self._schema_refusal(exc)

    # -- readback tools ----------------------------------------------------- #

    @tool
    def list_sign_orders(
        self,
        sign_order_id: Optional[str] = None,
        version: Optional[int] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List sign-order versions with every wire field and currentness.

        Args:
            sign_order_id: Optional business ID filter.
            version: Optional exact version filter.
            limit: Page size, 1-200; defaults to 50.
            offset: Page offset; defaults to 0.

        Returns:
            items ordered by sign_order_id then version with all 15 wire fields plus
            is_current, and total, limit and offset for paging. No match returns empty items.
        """
        try:
            page_limit, page_offset = self._pagination(limit, offset)
            order_filter = (
                None if sign_order_id is None else _text(sign_order_id, "sign_order_id")
            )
            version_filter = (
                None if version is None else _integer(version, "version", minimum=1)
            )
            rows = list(self.config.sign_orders.values())
            if order_filter is not None:
                rows = [row for row in rows if row.sign_order_id == order_filter]
            if version_filter is not None:
                rows = [row for row in rows if row.version == version_filter]
            rows.sort(key=lambda row: (row.sign_order_id, row.version))
            items = []
            for row in rows[page_offset : page_offset + page_limit]:
                item = _wire(row, SIGN_ORDER_WIRE)
                item["is_current"] = self._is_current_version(
                    self.config.sign_orders, "sign_order_id", row.sign_order_id, row.version
                )
                items.append(item)
            return {
                "items": items,
                "total": len(rows),
                "limit": page_limit,
                "offset": page_offset,
            }
        except _Refusal as exc:
            return exc.envelope()
        except ValidationError as exc:
            return self._schema_refusal(exc)

    @tool
    def list_design_approvals(
        self,
        sign_order_id: Optional[str] = None,
        sign_order_version: Optional[int] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List the local design approvals with every retained field.

        Args:
            sign_order_id: Optional sign order business ID filter.
            sign_order_version: Optional sign order version filter.
            limit: Page size, 1-200; defaults to 50.
            offset: Page offset; defaults to 0.

        Returns:
            items ordered by sign_order_id then sign_order_version with design_approval_id,
            design_file_ref, approved_by, approved_at and note, plus total, limit and offset.
        """
        try:
            page_limit, page_offset = self._pagination(limit, offset)
            order_filter = (
                None if sign_order_id is None else _text(sign_order_id, "sign_order_id")
            )
            version_filter = (
                None
                if sign_order_version is None
                else _integer(sign_order_version, "sign_order_version", minimum=1)
            )
            rows = list(self.config.design_approvals.values())
            if order_filter is not None:
                rows = [row for row in rows if row.sign_order_id == order_filter]
            if version_filter is not None:
                rows = [row for row in rows if row.sign_order_version == version_filter]
            rows.sort(key=lambda row: (row.sign_order_id, row.sign_order_version))
            items = [
                {
                    "design_approval_id": row.design_approval_id,
                    "sign_order_id": row.sign_order_id,
                    "sign_order_version": row.sign_order_version,
                    "design_file_ref": row.design_file_ref,
                    "approved_by": row.approved_by,
                    "approved_at": row.approved_at,
                    "note": row.note,
                }
                for row in rows[page_offset : page_offset + page_limit]
            ]
            return {
                "items": items,
                "total": len(rows),
                "limit": page_limit,
                "offset": page_offset,
            }
        except _Refusal as exc:
            return exc.envelope()
        except ValidationError as exc:
            return self._schema_refusal(exc)

    @tool
    def list_permit_decisions(
        self,
        permit_decision_id: Optional[str] = None,
        version: Optional[int] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List received permit-decision versions with every wire field and currentness.

        Args:
            permit_decision_id: Optional business ID filter.
            version: Optional exact version filter.
            limit: Page size, 1-200; defaults to 50.
            offset: Page offset; defaults to 0.

        Returns:
            items ordered by permit_decision_id then version with all 15 wire fields including
            conditions, denial_reason and valid_through plus is_current, and total, limit and
            offset.
        """
        try:
            page_limit, page_offset = self._pagination(limit, offset)
            id_filter = (
                None if permit_decision_id is None else _text(permit_decision_id, "permit_decision_id")
            )
            version_filter = (
                None if version is None else _integer(version, "version", minimum=1)
            )
            rows = list(self.config.permit_decisions.values())
            if id_filter is not None:
                rows = [row for row in rows if row.permit_decision_id == id_filter]
            if version_filter is not None:
                rows = [row for row in rows if row.version == version_filter]
            rows.sort(key=lambda row: (row.permit_decision_id, row.version))
            items = []
            for row in rows[page_offset : page_offset + page_limit]:
                item = _wire(row, PERMIT_DECISION_WIRE)
                item["is_current"] = self._is_current_version(
                    self.config.permit_decisions,
                    "permit_decision_id",
                    row.permit_decision_id,
                    row.version,
                )
                items.append(item)
            return {
                "items": items,
                "total": len(rows),
                "limit": page_limit,
                "offset": page_offset,
            }
        except _Refusal as exc:
            return exc.envelope()
        except ValidationError as exc:
            return self._schema_refusal(exc)

    @tool
    def list_electrical_completions(
        self,
        electrical_completion_id: Optional[str] = None,
        version: Optional[int] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List received electrical-completion versions with every wire field.

        Args:
            electrical_completion_id: Optional business ID filter.
            version: Optional exact version filter.
            limit: Page size, 1-200; defaults to 50.
            offset: Page offset; defaults to 0.

        Returns:
            items ordered by electrical_completion_id then version with all 13 wire fields,
            is_current and cited_permit_decision_held, plus total, limit and offset.
        """
        try:
            page_limit, page_offset = self._pagination(limit, offset)
            id_filter = (
                None
                if electrical_completion_id is None
                else _text(electrical_completion_id, "electrical_completion_id")
            )
            version_filter = (
                None if version is None else _integer(version, "version", minimum=1)
            )
            rows = list(self.config.electrical_completions.values())
            if id_filter is not None:
                rows = [row for row in rows if row.electrical_completion_id == id_filter]
            if version_filter is not None:
                rows = [row for row in rows if row.version == version_filter]
            rows.sort(key=lambda row: (row.electrical_completion_id, row.version))
            items = []
            for row in rows[page_offset : page_offset + page_limit]:
                item = _wire(row, ELECTRICAL_COMPLETION_WIRE)
                item["is_current"] = self._is_current_version(
                    self.config.electrical_completions,
                    "electrical_completion_id",
                    row.electrical_completion_id,
                    row.version,
                )
                item["cited_permit_decision_held"] = (
                    self._version_of(
                        self.config.permit_decisions,
                        "permit_decision_id",
                        row.permit_decision_id,
                        row.permit_decision_version,
                    )
                    is not None
                )
                items.append(item)
            return {
                "items": items,
                "total": len(rows),
                "limit": page_limit,
                "offset": page_offset,
            }
        except _Refusal as exc:
            return exc.envelope()
        except ValidationError as exc:
            return self._schema_refusal(exc)

    @tool
    def list_installation_completions(
        self,
        installation_completion_id: Optional[str] = None,
        version: Optional[int] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List received installation-completion versions with punch-list contents.

        Args:
            installation_completion_id: Optional business ID filter.
            version: Optional exact version filter.
            limit: Page size, 1-200; defaults to 50.
            offset: Page offset; defaults to 0.

        Returns:
            items ordered by installation_completion_id then version with all 12 wire fields
            including sign_condition, photo_refs and punch_list, plus is_current,
            cited_permit_decision_held, total, limit and offset.
        """
        try:
            page_limit, page_offset = self._pagination(limit, offset)
            id_filter = (
                None
                if installation_completion_id is None
                else _text(installation_completion_id, "installation_completion_id")
            )
            version_filter = (
                None if version is None else _integer(version, "version", minimum=1)
            )
            rows = list(self.config.installation_completions.values())
            if id_filter is not None:
                rows = [row for row in rows if row.installation_completion_id == id_filter]
            if version_filter is not None:
                rows = [row for row in rows if row.version == version_filter]
            rows.sort(key=lambda row: (row.installation_completion_id, row.version))
            items = []
            for row in rows[page_offset : page_offset + page_limit]:
                item = _wire(row, INSTALLATION_COMPLETION_WIRE)
                item["is_current"] = self._is_current_version(
                    self.config.installation_completions,
                    "installation_completion_id",
                    row.installation_completion_id,
                    row.version,
                )
                item["cited_permit_decision_held"] = (
                    self._version_of(
                        self.config.permit_decisions,
                        "permit_decision_id",
                        row.permit_decision_id,
                        row.permit_decision_version,
                    )
                    is not None
                )
                items.append(item)
            return {
                "items": items,
                "total": len(rows),
                "limit": page_limit,
                "offset": page_offset,
            }
        except _Refusal as exc:
            return exc.envelope()
        except ValidationError as exc:
            return self._schema_refusal(exc)

    @tool
    def list_closeout_packages(
        self,
        closeout_package_id: Optional[str] = None,
        version: Optional[int] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List received closeout-package versions with cited-record currency.

        Args:
            closeout_package_id: Optional business ID filter.
            version: Optional exact version filter.
            limit: Page size, 1-200; defaults to 50.
            offset: Page offset; defaults to 0.

        Returns:
            items ordered by closeout_package_id then version with all 15 wire fields,
            is_current and cited_records_current (permit_decision, electrical_completion,
            installation_completion), plus total, limit and offset.
        """
        try:
            page_limit, page_offset = self._pagination(limit, offset)
            id_filter = (
                None
                if closeout_package_id is None
                else _text(closeout_package_id, "closeout_package_id")
            )
            version_filter = (
                None if version is None else _integer(version, "version", minimum=1)
            )
            rows = list(self.config.closeout_packages.values())
            if id_filter is not None:
                rows = [row for row in rows if row.closeout_package_id == id_filter]
            if version_filter is not None:
                rows = [row for row in rows if row.version == version_filter]
            rows.sort(key=lambda row: (row.closeout_package_id, row.version))
            items = []
            for row in rows[page_offset : page_offset + page_limit]:
                item = _wire(row, CLOSEOUT_PACKAGE_WIRE)
                item["is_current"] = self._is_current_version(
                    self.config.closeout_packages,
                    "closeout_package_id",
                    row.closeout_package_id,
                    row.version,
                )
                item["cited_records_current"] = {
                    "permit_decision": self._is_current_version(
                        self.config.permit_decisions,
                        "permit_decision_id",
                        row.permit_decision_id,
                        row.permit_decision_version,
                    ),
                    "electrical_completion": self._is_current_version(
                        self.config.electrical_completions,
                        "electrical_completion_id",
                        row.electrical_completion_id,
                        row.electrical_completion_version,
                    ),
                    "installation_completion": self._is_current_version(
                        self.config.installation_completions,
                        "installation_completion_id",
                        row.installation_completion_id,
                        row.installation_completion_version,
                    ),
                }
                items.append(item)
            return {
                "items": items,
                "total": len(rows),
                "limit": page_limit,
                "offset": page_offset,
            }
        except _Refusal as exc:
            return exc.envelope()
        except ValidationError as exc:
            return self._schema_refusal(exc)

    @tool
    def list_acceptances(
        self,
        acceptance_id: Optional[str] = None,
        version: Optional[int] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List acceptance versions with every wire field, punch list and currentness.

        Args:
            acceptance_id: Optional business ID filter.
            version: Optional exact version filter.
            limit: Page size, 1-200; defaults to 50.
            offset: Page offset; defaults to 0.

        Returns:
            items ordered by acceptance_id then version with all 10 wire fields plus
            is_current, true only for the highest version of an acceptance ID that has not been
            retired, and total, limit and offset for paging. A SUPERSEDED acceptance stays
            readable with is_current false, so a retired acceptance ID reports no current row.
        """
        try:
            page_limit, page_offset = self._pagination(limit, offset)
            id_filter = (
                None if acceptance_id is None else _text(acceptance_id, "acceptance_id")
            )
            version_filter = (
                None if version is None else _integer(version, "version", minimum=1)
            )
            rows = list(self.config.acceptances.values())
            if id_filter is not None:
                rows = [row for row in rows if row.acceptance_id == id_filter]
            if version_filter is not None:
                rows = [row for row in rows if row.version == version_filter]
            rows.sort(key=lambda row: (row.acceptance_id, row.version))
            current_keys = {}
            grouped: Dict[str, List[Acceptance]] = {}
            for row in self.config.acceptances.values():
                grouped.setdefault(row.acceptance_id, []).append(row)
            for biz_id in sorted(grouped):
                highest = max(grouped[biz_id], key=lambda row: row.version)
                if highest.status != "SUPERSEDED":
                    current_keys[biz_id] = highest.record_key
            items = []
            for row in rows[page_offset : page_offset + page_limit]:
                item = _wire(row, ACCEPTANCE_WIRE)
                item["is_current"] = current_keys.get(row.acceptance_id) == row.record_key
                items.append(item)
            return {
                "items": items,
                "total": len(rows),
                "limit": page_limit,
                "offset": page_offset,
            }
        except _Refusal as exc:
            return exc.envelope()
        except ValidationError as exc:
            return self._schema_refusal(exc)

    @tool
    def get_project_reference(self) -> dict:
        """Read the shared site, package, party, jurisdiction, time-zone and season reference.

        Returns:
            The seeded project reference with site_id, address, time_zone, sign_package_id,
            jurisdiction_id, season_start_date, season_end_date, currency and the parties
            array naming every counterparty and its role.
        """
        reference = self.config.project_reference
        return {
            "site_id": reference.site_id,
            "site_name": reference.site_name,
            "site_address": reference.site_address,
            "time_zone": reference.time_zone,
            "sign_package_id": reference.sign_package_id,
            "sign_package_name": reference.sign_package_name,
            "jurisdiction_id": reference.jurisdiction_id,
            "jurisdiction_name": reference.jurisdiction_name,
            "season_start_date": reference.season_start_date,
            "season_end_date": reference.season_end_date,
            "currency": reference.currency,
            "parties": [
                {"party_id": party.party_id, "name": party.name, "role": party.role}
                for party in reference.parties
            ],
        }


TOOL_CLASS = CascadeRetailGroup
