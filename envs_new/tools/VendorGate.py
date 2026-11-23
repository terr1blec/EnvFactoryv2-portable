from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from src.utils.decorator import tool


NY = ZoneInfo("America/New_York")
OPENING_TIME = "2026-04-13T13:00:00+00:00"


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------

def _parse_instant_str(value: str, field: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a timezone-aware ISO 8601 string")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be a timezone-aware ISO 8601 string") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone offset")
    return parsed


def _parse_date_str(value: str, field: str) -> date:
    if not isinstance(value, str) or len(value) != 10 or value[4] != "-" or value[7] != "-":
        raise ValueError(f"{field} must be a YYYY-MM-DD calendar date")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{field} must be a valid YYYY-MM-DD calendar date") from exc
    if parsed.isoformat() != value:
        raise ValueError(f"{field} must be a YYYY-MM-DD calendar date")
    return parsed


def _local_date(instant: str, field: str = "instant") -> date:
    return _parse_instant_str(instant, field).astimezone(NY).date()


def _version_key(business_id: str, version: int) -> str:
    return f"{business_id}|v{version}"


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    error = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"error": error, "success": False}


def _require_str(value: str, field: str) -> str:
    if not isinstance(value, str) or value == "":
        raise ValueError(f"{field} must be a non-empty string")
    return value


def _require_optional_str(value: Optional[str], field: str) -> Optional[str]:
    if value is not None and not isinstance(value, str):
        raise ValueError(f"{field} must be a string or null")
    return value


def _require_int(value: int, field: str, minimum: int = 0) -> int:
    if type(value) is not int:
        raise ValueError(f"{field} must be an integer")
    if value < minimum:
        raise ValueError(f"{field} must be at least {minimum}")
    return value


def _require_bool(value: bool, field: str) -> bool:
    if type(value) is not bool:
        raise ValueError(f"{field} must be a boolean")
    return value


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------

class FWModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class VendorApplication(FWModel):
    application_id: str = Field(description="VOA business ID, reused for corrected versions.")
    version: int = Field(ge=1, description="Positive integer version; highest is current.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Immediately prior version; null only on version 1."
    )
    vendor_id: str = Field(description="Shared vendor reference ID supplied by the producer.")
    vendor_name: str = Field(description="Vendor legal name as supplied by the producer.")
    category: str = Field(description="Vendor category code supplied by the applicant.")
    site_id: str = Field(description="Shared site reference ID supplied by the producer.")
    submitted_at: Annotated[
        str,
        Field(
            description="Timezone-aware ISO 8601 instant when the producer submitted this version.",
            json_schema_extra={"format": "date-time"},
        ),
    ]
    contact_name: str = Field(description="Vendor contact name.")
    contact_email: str = Field(description="Vendor contact email address.")
    insurance_carrier: str = Field(description="Insurance carrier named on the certificate.")
    insurance_expiry: Annotated[
        str,
        Field(
            description="Certificate expiry date YYYY-MM-DD in America/New_York.",
            json_schema_extra={"format": "date"},
        ),
    ]
    safety_program: str = Field(description="Safety-program code declared by the vendor.")
    w9_received: bool = Field(description="Whether the producer declared a received W-9.")
    status: Literal["SUBMITTED", "CORRECTED", "WITHDRAWN"] = Field(
        description="VOA status: SUBMITTED, CORRECTED, or WITHDRAWN."
    )

    @field_validator("submitted_at")
    @classmethod
    def _validate_submitted_at(cls, value: str) -> str:
        _parse_instant_str(value, "submitted_at")
        return value

    @field_validator("insurance_expiry")
    @classmethod
    def _validate_insurance_expiry(cls, value: str) -> str:
        _parse_date_str(value, "insurance_expiry")
        return value

    @model_validator(mode="after")
    def _validate_supersedes(self) -> "VendorApplication":
        if self.version == 1 and self.supersedes_version is not None:
            raise ValueError("supersedes_version must be null on version 1")
        if self.version > 1 and self.supersedes_version != self.version - 1:
            raise ValueError("supersedes_version must equal version - 1")
        return self


class VendorApproval(FWModel):
    approval_id: str = Field(description="VAP business ID, reused for later versions of the same scope.")
    version: int = Field(ge=1, description="Positive integer version; highest is current.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Immediately prior version; null only on version 1."
    )
    vendor_id: str = Field(description="Vendor reference ID covered by this approval.")
    vendor_name: str = Field(description="Vendor legal name derived from the application.")
    category: str = Field(description="Category scope of this approval.")
    site_id: str = Field(description="Site scope of this approval.")
    application_id: str = Field(description="Application ID whose evidence was decided.")
    application_version: int = Field(ge=1, description="Exact application version pinned by this decision.")
    effective_start: Annotated[
        str,
        Field(
            description="Inclusive authorization start date YYYY-MM-DD in America/New_York.",
            json_schema_extra={"format": "date"},
        ),
    ]
    effective_end: Annotated[
        str,
        Field(
            description="Inclusive authorization end date YYYY-MM-DD in America/New_York.",
            json_schema_extra={"format": "date"},
        ),
    ]
    status: Literal["APPROVED", "DENIED", "WITHDRAWN"] = Field(
        description="VAP status: APPROVED, DENIED, or WITHDRAWN."
    )
    conditions: Optional[str] = Field(default=None, description="Conditions text; null when unconditional.")
    approved_by: Literal["EMP-5120"] = Field(description="Deciding vendor-compliance employee.")
    decided_at: Annotated[
        str,
        Field(
            description="Timezone-aware ISO 8601 instant of the decision event.",
            json_schema_extra={"format": "date-time"},
        ),
    ]

    @field_validator("effective_start", "effective_end")
    @classmethod
    def _validate_effective_date(cls, value: str) -> str:
        _parse_date_str(value, "effective date")
        return value

    @field_validator("decided_at")
    @classmethod
    def _validate_decided_at(cls, value: str) -> str:
        _parse_instant_str(value, "decided_at")
        return value

    @model_validator(mode="after")
    def _validate_version_pair(self) -> "VendorApproval":
        if self.version == 1 and self.supersedes_version is not None:
            raise ValueError("supersedes_version must be null on version 1")
        if self.version > 1 and self.supersedes_version != self.version - 1:
            raise ValueError("supersedes_version must equal version - 1")
        if _parse_date_str(self.effective_end, "effective_end") < _parse_date_str(
            self.effective_start, "effective_start"
        ):
            raise ValueError("effective_end must be on or after effective_start")
        return self


class AuthorizedVendorNotice(FWModel):
    notice_id: str = Field(description="AVN business ID, reused for later versions.")
    version: int = Field(ge=1, description="Positive integer version; highest is current.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Immediately prior version; null only on version 1."
    )
    vendor_id: str = Field(description="Vendor reference ID communicated by the notice.")
    vendor_name: str = Field(description="Vendor legal name copied from the approval.")
    category: str = Field(description="Category scope copied from the approval.")
    site_id: str = Field(description="Site scope copied from the approval.")
    approval_id: str = Field(description="VAP business ID being communicated.")
    approval_version: int = Field(ge=1, description="Exact VAP version being communicated.")
    effective_start: Annotated[
        str,
        Field(
            description="Inclusive authorization start date copied from the approval.",
            json_schema_extra={"format": "date"},
        ),
    ]
    effective_end: Annotated[
        str,
        Field(
            description="Inclusive authorization end date copied from the approval.",
            json_schema_extra={"format": "date"},
        ),
    ]
    status: Literal["AUTHORIZED", "WITHDRAWN"] = Field(
        description="AVN status: AUTHORIZED or WITHDRAWN."
    )
    issued_at: Annotated[
        str,
        Field(
            description="Timezone-aware ISO 8601 instant when this notice version was issued.",
            json_schema_extra={"format": "date-time"},
        ),
    ]

    @field_validator("effective_start", "effective_end")
    @classmethod
    def _validate_effective_date(cls, value: str) -> str:
        _parse_date_str(value, "effective date")
        return value

    @field_validator("issued_at")
    @classmethod
    def _validate_issued_at(cls, value: str) -> str:
        _parse_instant_str(value, "issued_at")
        return value

    @model_validator(mode="after")
    def _validate_version_pair(self) -> "AuthorizedVendorNotice":
        if self.version == 1 and self.supersedes_version is not None:
            raise ValueError("supersedes_version must be null on version 1")
        if self.version > 1 and self.supersedes_version != self.version - 1:
            raise ValueError("supersedes_version must equal version - 1")
        if _parse_date_str(self.effective_end, "effective_end") < _parse_date_str(
            self.effective_start, "effective_start"
        ):
            raise ValueError("effective_end must be on or after effective_start")
        return self


class ApprovalDecisionDraft(FWModel):
    draft_id: str = Field(description="Local draft identifier.")
    approval_id: Optional[str] = Field(
        default=None, description="Existing VAP ID for a correction or renewal; null for a new approval."
    )
    base_version: Optional[int] = Field(
        default=None, ge=1, description="Current VAP version being corrected or renewed; null for new."
    )
    decision_status: Literal["APPROVED", "DENIED", "WITHDRAWN"] = Field(
        description="Proposed decision status."
    )
    vendor_id: str = Field(description="Vendor scope of the decision.")
    vendor_name: str = Field(description="Vendor name derived from the application.")
    category: str = Field(description="Category scope of the decision.")
    site_id: str = Field(description="Site scope of the decision.")
    application_id: str = Field(description="Application ID whose evidence the decision cites.")
    application_version: int = Field(ge=1, description="Exact application version the decision cites.")
    effective_start: Annotated[
        str,
        Field(
            description="Proposed inclusive start date YYYY-MM-DD in America/New_York.",
            json_schema_extra={"format": "date"},
        ),
    ]
    effective_end: Annotated[
        str,
        Field(
            description="Proposed inclusive end date YYYY-MM-DD in America/New_York.",
            json_schema_extra={"format": "date"},
        ),
    ]
    conditions: Optional[str] = Field(default=None, description="Proposed conditions text; null when unconditional.")
    decided_at: Annotated[
        str,
        Field(
            description="Proposed or preserved decision instant.",
            json_schema_extra={"format": "date-time"},
        ),
    ]

    @field_validator("effective_start", "effective_end")
    @classmethod
    def _validate_effective_date(cls, value: str) -> str:
        _parse_date_str(value, "effective date")
        return value

    @field_validator("decided_at")
    @classmethod
    def _validate_decided_at(cls, value: str) -> str:
        _parse_instant_str(value, "decided_at")
        return value

    @model_validator(mode="after")
    def _validate_version_pair(self) -> "ApprovalDecisionDraft":
        if self.approval_id is None and self.base_version is not None:
            raise ValueError("base_version must be null when approval_id is null")
        if self.approval_id is not None and self.base_version is None:
            raise ValueError("base_version is required when approval_id is supplied")
        if _parse_date_str(self.effective_end, "effective_end") < _parse_date_str(
            self.effective_start, "effective_start"
        ):
            raise ValueError("effective_end must be on or after effective_start")
        return self


class VendorReference(FWModel):
    vendor_id: str = Field(description="Shared vendor reference ID.")
    vendor_name: str = Field(description="Vendor legal name.")
    category: str = Field(description="Opening vendor category code.")
    vendor_status: Literal["PENDING", "APPROVED"] = Field(
        description="Stable opening status; not the current authorization."
    )


class SiteReference(FWModel):
    site_id: str = Field(description="Shared site reference ID.")
    name: str = Field(description="Site name.")
    address: str = Field(description="Site address.")
    timezone: Literal["America/New_York"] = Field(
        description="IANA time zone used for calendar dates and local comparisons."
    )


class CategoryPolicy(FWModel):
    category: str = Field(description="Category code governed by this local policy.")
    accepted_safety_programs: List[str] = Field(
        description="Accepted safety-program code strings for the category."
    )
    requires_w9: bool = Field(description="Whether a received W-9 is required for approval.")
    requires_insurance: bool = Field(description="Whether current insurance is required for approval.")


def _opening_applications() -> Dict[str, VendorApplication]:
    application = VendorApplication(
        application_id="VOA-2026-0042",
        version=1,
        supersedes_version=None,
        vendor_id="VND-KEY-014",
        vendor_name="Keystone Machine Works LLC",
        category="MACHINE_TOOL_SERVICE",
        site_id="SITE-SAU-01",
        submitted_at="2026-04-10T18:22:00Z",
        contact_name="Marisol Vega",
        contact_email="mvega@keystonemachine.example",
        insurance_carrier="Harleysville Mutual",
        insurance_expiry="2027-01-31",
        safety_program="OSHA_1910_147",
        w9_received=True,
        status="SUBMITTED",
    )
    return {_version_key(application.application_id, application.version): application}


def _opening_vendors() -> Dict[str, VendorReference]:
    rows = [
        VendorReference(
            vendor_id="VND-KEY-014",
            vendor_name="Keystone Machine Works LLC",
            category="MACHINE_TOOL_SERVICE",
            vendor_status="PENDING",
        ),
        VendorReference(
            vendor_id="VND-SAU-002",
            vendor_name="Saucon Abrasives",
            category="ABRASIVES",
            vendor_status="APPROVED",
        ),
    ]
    return {row.vendor_id: row for row in rows}


def _opening_sites() -> Dict[str, SiteReference]:
    site = SiteReference(
        site_id="SITE-SAU-01",
        name="Saucon Mill",
        address="1401 Saucon Works Road, Bethlehem, Northampton County, Pennsylvania, United States",
        timezone="America/New_York",
    )
    return {site.site_id: site}


def _opening_category_policies() -> Dict[str, CategoryPolicy]:
    policy = CategoryPolicy(
        category="MACHINE_TOOL_SERVICE",
        accepted_safety_programs=["OSHA_1910_147"],
        requires_w9=True,
        requires_insurance=True,
    )
    return {policy.category: policy}


class MainModel(FWModel):
    current_time: Annotated[
        str,
        Field(
            description="Runtime-owned current instant.",
            json_schema_extra={"format": "date-time"},
        ),
    ] = OPENING_TIME
    vendor_applications: Dict[str, VendorApplication] = Field(
        default_factory=_opening_applications,
        description="Stored VOA wire versions keyed by application ID and version.",
    )
    vendor_approvals: Dict[str, VendorApproval] = Field(
        default_factory=dict,
        description="Stored VAP wire versions keyed by approval ID and version.",
    )
    authorized_vendor_notices: Dict[str, AuthorizedVendorNotice] = Field(
        default_factory=dict,
        description="Stored AVN wire versions keyed by notice ID and version.",
    )
    approval_drafts: Dict[str, ApprovalDecisionDraft] = Field(
        default_factory=dict,
        description="Local unsent decision drafts keyed by draft ID.",
    )
    vendors: Dict[str, VendorReference] = Field(
        default_factory=_opening_vendors,
        description="Read-only shared vendor reference rows.",
    )
    sites: Dict[str, SiteReference] = Field(
        default_factory=_opening_sites,
        description="Read-only shared site reference rows.",
    )
    category_policies: Dict[str, CategoryPolicy] = Field(
        default_factory=_opening_category_policies,
        description="Local category-to-evidence policy rows.",
    )
    approval_seq: int = Field(default=0, ge=0, description="Last allocated VAP numeric sequence.")
    notice_seq: int = Field(default=0, ge=0, description="Last allocated AVN numeric sequence.")
    draft_seq: int = Field(default=0, ge=0, description="Last allocated local draft numeric sequence.")

    @field_validator("current_time")
    @classmethod
    def _validate_current_time(cls, value: str) -> str:
        _parse_instant_str(value, "current_time")
        return value


DATABASE_SCHEMA = [
    VendorApplication,
    VendorApproval,
    AuthorizedVendorNotice,
    ApprovalDecisionDraft,
    VendorReference,
    SiteReference,
    CategoryPolicy,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/sites",
        "/vendors",
        "/category_policies",
        "/vendor_applications",
        "/vendor_approvals",
        "/authorized_vendor_notices",
        "/approval_drafts",
    ],
    "advance": ["/vendor_applications"],
    "protected": [
        "/current_time",
        "/approval_seq",
        "/notice_seq",
        "/draft_seq",
        "/vendor_applications/*/application_id",
        "/vendor_applications/*/version",
        "/vendor_applications/*/vendor_id",
        "/vendor_applications/*/site_id",
        "/vendor_approvals/*/approval_id",
        "/vendor_approvals/*/version",
        "/vendor_approvals/*/vendor_id",
        "/vendor_approvals/*/category",
        "/vendor_approvals/*/site_id",
        "/authorized_vendor_notices/*/notice_id",
        "/authorized_vendor_notices/*/version",
        "/authorized_vendor_notices/*/vendor_id",
        "/authorized_vendor_notices/*/category",
        "/authorized_vendor_notices/*/site_id",
        "/authorized_vendor_notices/*/approval_id",
        "/approval_drafts/*/draft_id",
    ],
    "collections": {
        "/sites": {"key": "site_id"},
        "/vendors": {"key": "vendor_id"},
        "/category_policies": {"key": "category"},
        "/approval_drafts": {
            "key": "draft_id",
            "counter": "/draft_seq",
            "counter_offset": 0,
        },
    },
}


def _current_applications_in(state: MainModel) -> List[VendorApplication]:
    groups: Dict[str, List[VendorApplication]] = {}
    for application in state.vendor_applications.values():
        groups.setdefault(application.application_id, []).append(application)
    return [max(rows, key=lambda row: row.version) for rows in groups.values()]


def _current_approvals_in(state: MainModel) -> List[VendorApproval]:
    groups: Dict[str, List[VendorApproval]] = {}
    for approval in state.vendor_approvals.values():
        groups.setdefault(approval.approval_id, []).append(approval)
    return [max(rows, key=lambda row: row.version) for rows in groups.values()]


def _current_notices_in(state: MainModel) -> List[AuthorizedVendorNotice]:
    groups: Dict[str, List[AuthorizedVendorNotice]] = {}
    for notice in state.authorized_vendor_notices.values():
        groups.setdefault(notice.notice_id, []).append(notice)
    return [max(rows, key=lambda row: row.version) for rows in groups.values()]


def _find_application_in(
    state: MainModel, application_id: str, version: int
) -> Optional[VendorApplication]:
    for application in state.vendor_applications.values():
        if application.application_id == application_id and application.version == version:
            return application
    return None


def _find_approval_in(state: MainModel, approval_id: str, version: int) -> Optional[VendorApproval]:
    for approval in state.vendor_approvals.values():
        if approval.approval_id == approval_id and approval.version == version:
            return approval
    return None


def _check_application_chains(records: Dict[str, VendorApplication]) -> None:
    groups: Dict[str, List[VendorApplication]] = {}
    for record in records.values():
        groups.setdefault(record.application_id, []).append(record)
    for business_id, rows in groups.items():
        rows = sorted(rows, key=lambda row: row.version)
        for index, row in enumerate(rows):
            expected_version = index + 1
            if row.version != expected_version:
                raise ValueError(
                    f"VOA {business_id}: versions must be contiguous from 1; found {row.version}, expected {expected_version}"
                )
            expected_supersedes = None if index == 0 else row.version - 1
            if row.supersedes_version != expected_supersedes:
                raise ValueError(
                    f"VOA {business_id} v{row.version}: supersedes_version must be {expected_supersedes}"
                )
            if index > 0:
                prior = rows[index - 1]
                for field in ("vendor_id", "site_id"):
                    if getattr(row, field) != getattr(prior, field):
                        raise ValueError(
                            f"VOA {business_id} v{row.version}: {field} must remain {getattr(prior, field)}"
                        )


def _check_approval_chains(records: Dict[str, VendorApproval]) -> None:
    groups: Dict[str, List[VendorApproval]] = {}
    for record in records.values():
        groups.setdefault(record.approval_id, []).append(record)
    for business_id, rows in groups.items():
        rows = sorted(rows, key=lambda row: row.version)
        for index, row in enumerate(rows):
            expected_version = index + 1
            if row.version != expected_version:
                raise ValueError(
                    f"VAP {business_id}: versions must be contiguous from 1; found {row.version}, expected {expected_version}"
                )
            expected_supersedes = None if index == 0 else row.version - 1
            if row.supersedes_version != expected_supersedes:
                raise ValueError(
                    f"VAP {business_id} v{row.version}: supersedes_version must be {expected_supersedes}"
                )
            if index > 0 and row.status == "DENIED":
                raise ValueError(
                    f"VAP {business_id} v{row.version}: DENIED must be a new decision at version 1; "
                    "use a new approval_id"
                )
            if index > 0 and rows[index - 1].status in ("WITHDRAWN", "DENIED"):
                raise ValueError(
                    f"VAP {business_id} v{row.version}: prior version v{rows[index - 1].version} is "
                    f"{rows[index - 1].status} and terminal"
                )
            if index > 0:
                prior = rows[index - 1]
                for field in ("vendor_id", "category", "site_id"):
                    if getattr(row, field) != getattr(prior, field):
                        raise ValueError(
                            f"VAP {business_id} v{row.version}: {field} must remain {getattr(prior, field)}"
                        )


def _check_notice_chains(records: Dict[str, AuthorizedVendorNotice]) -> None:
    groups: Dict[str, List[AuthorizedVendorNotice]] = {}
    for record in records.values():
        groups.setdefault(record.notice_id, []).append(record)
    for business_id, rows in groups.items():
        rows = sorted(rows, key=lambda row: row.version)
        for index, row in enumerate(rows):
            expected_version = index + 1
            if row.version != expected_version:
                raise ValueError(
                    f"AVN {business_id}: versions must be contiguous from 1; found {row.version}, expected {expected_version}"
                )
            expected_supersedes = None if index == 0 else row.version - 1
            if row.supersedes_version != expected_supersedes:
                raise ValueError(
                    f"AVN {business_id} v{row.version}: supersedes_version must be {expected_supersedes}"
                )
            if index > 0:
                prior = rows[index - 1]
                for field in ("vendor_id", "category", "site_id", "approval_id"):
                    if getattr(row, field) != getattr(prior, field):
                        raise ValueError(
                            f"AVN {business_id} v{row.version}: {field} must remain {getattr(prior, field)}"
                        )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain links and immutable version history for authored states."""
    if mode not in ("seed", "advance"):
        raise ValueError("mode must be 'seed' or 'advance'")
    try:
        old_state = MainModel(**before)
        new_state = MainModel(**after)
    except Exception as exc:
        raise ValueError(f"authoring state failed schema validation: {exc}") from exc

    for application in new_state.vendor_applications.values():
        if application.vendor_id not in new_state.vendors:
            raise ValueError(
                f"VOA {application.application_id} v{application.version}: vendor_id {application.vendor_id} is not a shared vendor row"
            )
        if application.site_id not in new_state.sites:
            raise ValueError(
                f"VOA {application.application_id} v{application.version}: site_id {application.site_id} is not a shared site row"
            )

    _check_application_chains(new_state.vendor_applications)
    _check_approval_chains(new_state.vendor_approvals)
    _check_notice_chains(new_state.authorized_vendor_notices)

    for approval in new_state.vendor_approvals.values():
        application = _find_application_in(
            new_state, approval.application_id, approval.application_version
        )
        if application is None:
            raise ValueError(
                f"VAP {approval.approval_id} v{approval.version}: application {approval.application_id} v{approval.application_version} is not stored"
            )
        for field in ("vendor_id", "vendor_name", "category", "site_id"):
            if getattr(approval, field) != getattr(application, field):
                raise ValueError(
                    f"VAP {approval.approval_id} v{approval.version}: {field} must match application value {getattr(application, field)}"
                )
        if approval.status == "APPROVED":
            policy = new_state.category_policies.get(approval.category)
            if policy is None:
                raise ValueError(
                    f"VAP {approval.approval_id} v{approval.version}: category {approval.category} has no local policy"
                )
            if policy.requires_insurance:
                if _parse_date_str(application.insurance_expiry, "insurance_expiry") < _parse_date_str(
                    approval.effective_end, "effective_end"
                ) and not approval.conditions:
                    raise ValueError(
                        f"VAP {approval.approval_id} v{approval.version}: insurance expires before effective_end; "
                        "conditions must record the certificate-renewal condition"
                    )

    for notice in new_state.authorized_vendor_notices.values():
        approval = _find_approval_in(new_state, notice.approval_id, notice.approval_version)
        if approval is None:
            raise ValueError(
                f"AVN {notice.notice_id} v{notice.version}: approval {notice.approval_id} v{notice.approval_version} is not stored"
            )
        for field in ("vendor_id", "vendor_name", "category", "site_id", "effective_start", "effective_end"):
            if getattr(notice, field) != getattr(approval, field):
                raise ValueError(
                    f"AVN {notice.notice_id} v{notice.version}: {field} must match approval value {getattr(approval, field)}"
                )

    for draft in new_state.approval_drafts.values():
        application = _find_application_in(
            new_state, draft.application_id, draft.application_version
        )
        if application is None:
            raise ValueError(
                f"draft {draft.draft_id}: application {draft.application_id} v{draft.application_version} is not stored"
            )
        for field in ("vendor_id", "vendor_name", "category", "site_id"):
            if getattr(draft, field) != getattr(application, field):
                raise ValueError(
                    f"draft {draft.draft_id}: {field} must match application value {getattr(application, field)}"
                )
        if draft.approval_id is not None:
            approval_versions = [
                approval
                for approval in new_state.vendor_approvals.values()
                if approval.approval_id == draft.approval_id
            ]
            if not approval_versions:
                raise ValueError(f"draft {draft.draft_id}: approval_id {draft.approval_id} is not stored")
            if not any(approval.version == draft.base_version for approval in approval_versions):
                raise ValueError(
                    f"draft {draft.draft_id}: base_version {draft.base_version} is not a stored version of {draft.approval_id}"
                )

    approved_current = [
        approval
        for approval in _current_approvals_in(new_state)
        if approval.status == "APPROVED"
    ]
    approved_current.sort(key=lambda row: row.approval_id)
    for index, first in enumerate(approved_current):
        for second in approved_current[index + 1 :]:
            if (
                first.vendor_id == second.vendor_id
                and first.category == second.category
                and first.site_id == second.site_id
                and _parse_date_str(first.effective_start, "effective_start")
                <= _parse_date_str(second.effective_end, "effective_end")
                and _parse_date_str(second.effective_start, "effective_start")
                <= _parse_date_str(first.effective_end, "effective_end")
            ):
                raise ValueError(
                    f"VAP {first.approval_id} and {second.approval_id} overlap for "
                    f"({first.vendor_id}, {first.category}, {first.site_id})"
                )

    if mode == "advance":
        for key, record in old_state.vendor_applications.items():
            if key not in new_state.vendor_applications:
                raise ValueError(f"advance may not delete stored VOA {record.application_id} v{record.version}")
            if new_state.vendor_applications[key].model_dump() != record.model_dump():
                raise ValueError(f"advance may not change stored VOA {record.application_id} v{record.version}")
        if old_state.vendor_approvals != new_state.vendor_approvals:
            raise ValueError("advance may not change VAP records; use export_vendor_approval")
        if old_state.authorized_vendor_notices != new_state.authorized_vendor_notices:
            raise ValueError("advance may not change AVN records; use export_authorized_vendor_notice")
        if old_state.approval_drafts != new_state.approval_drafts:
            raise ValueError("advance may not change local approval drafts")
        if old_state.vendors != new_state.vendors:
            raise ValueError("advance may not change vendor reference rows")
        if old_state.sites != new_state.sites:
            raise ValueError("advance may not change site reference rows")
        if old_state.category_policies != new_state.category_policies:
            raise ValueError("advance may not change category policy rows")


def advance(state: dict, new_time: str) -> dict:
    """Advance the runtime clock without applying a time-driven write."""
    _parse_instant_str(new_time, "new_time")
    current_time = state.get("current_time", OPENING_TIME)
    if _parse_instant_str(new_time, "new_time") < _parse_instant_str(current_time, "current_time"):
        raise ValueError("new_time must not precede current_time")
    result = {**state}
    result["current_time"] = new_time
    return result


# ---------------------------------------------------------------------------
# Environment tools
# ---------------------------------------------------------------------------

class VendorGate:
    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers -------------------------------------------------

    def _commit(self, **updates) -> None:
        data = self.config.model_dump()
        data.update(updates)
        self.config = MainModel(**data)

    def _now(self) -> datetime:
        return _parse_instant_str(self.config.current_time, "current_time")

    def _today(self) -> date:
        return self._now().astimezone(NY).date()

    def _find_application(self, application_id: str, version: int) -> Optional[VendorApplication]:
        return _find_application_in(self.config, application_id, version)

    def _current_application(self, application_id: str) -> Optional[VendorApplication]:
        rows = [
            application
            for application in self.config.vendor_applications.values()
            if application.application_id == application_id
        ]
        if not rows:
            return None
        return max(rows, key=lambda row: row.version)

    def _find_approval(self, approval_id: str, version: int) -> Optional[VendorApproval]:
        return _find_approval_in(self.config, approval_id, version)

    def _current_approval(self, approval_id: str) -> Optional[VendorApproval]:
        rows = [
            approval
            for approval in self.config.vendor_approvals.values()
            if approval.approval_id == approval_id
        ]
        if not rows:
            return None
        return max(rows, key=lambda row: row.version)

    def _current_notice(self, notice_id: str) -> Optional[AuthorizedVendorNotice]:
        rows = [
            notice
            for notice in self.config.authorized_vendor_notices.values()
            if notice.notice_id == notice_id
        ]
        if not rows:
            return None
        return max(rows, key=lambda row: row.version)

    def _alloc_draft_id(self) -> tuple[str, int]:
        sequence = self.config.draft_seq
        year = self._today().year
        while True:
            sequence += 1
            candidate = f"DRAFT-{year}-{sequence:04d}"
            if candidate not in self.config.approval_drafts:
                return candidate, sequence

    def _alloc_approval_id(self) -> tuple[str, int]:
        sequence = self.config.approval_seq
        year = self._today().year
        taken = {approval.approval_id for approval in self.config.vendor_approvals.values()}
        while True:
            sequence += 1
            candidate = f"VAP-{year}-{sequence:04d}"
            if candidate not in taken:
                return candidate, sequence

    def _alloc_notice_id(self) -> tuple[str, int]:
        sequence = self.config.notice_seq
        year = self._today().year
        taken = {notice.notice_id for notice in self.config.authorized_vendor_notices.values()}
        while True:
            sequence += 1
            candidate = f"AVN-{year}-{sequence:04d}"
            if candidate not in taken:
                return candidate, sequence

    def _evidence_error(self, application: VendorApplication, decided_at: str) -> Optional[dict]:
        policy = self.config.category_policies.get(application.category)
        if policy is None:
            return _error(
                "evidence_gate_failed",
                f"No local category policy exists for category {application.category}; accepted categories are "
                f"{', '.join(sorted(self.config.category_policies)) or 'none'}.",
                "category",
            )
        if policy.requires_w9 and not application.w9_received:
            return _error(
                "evidence_gate_failed",
                f"w9_received must be true for category {application.category} before an approved decision.",
                "w9_received",
            )
        if policy.requires_insurance:
            expiry = _parse_date_str(application.insurance_expiry, "insurance_expiry")
            decision_date = _local_date(decided_at, "decided_at")
            today = self._today()
            if expiry <= decision_date or expiry <= today:
                return _error(
                    "evidence_gate_failed",
                    f"insurance_expiry {application.insurance_expiry} must be after decision date "
                    f"{decision_date.isoformat()} and current date {today.isoformat()}.",
                    "insurance_expiry",
                )
        accepted = policy.accepted_safety_programs
        if application.safety_program not in accepted:
            return _error(
                "evidence_gate_failed",
                f"safety_program {application.safety_program} is not accepted for {application.category}; "
                f"accepted values are {', '.join(accepted) or 'none'}.",
                "safety_program",
            )
        return None

    def _conditions_error(
        self,
        application: VendorApplication,
        effective_end: str,
        conditions: Optional[str],
    ) -> Optional[dict]:
        policy = self.config.category_policies.get(application.category)
        if policy is None or not policy.requires_insurance:
            return None
        expiry = _parse_date_str(application.insurance_expiry, "insurance_expiry")
        end = _parse_date_str(effective_end, "effective_end")
        if expiry < end and not conditions:
            return _error(
                "conditions_required",
                f"Insurance expires {application.insurance_expiry} before effective_end {effective_end}; "
                "record the certificate-renewal condition in conditions.",
                "conditions",
            )
        return None

    def _term_error(self, effective_start: str, effective_end: str, decided_at: str) -> Optional[dict]:
        start = _parse_date_str(effective_start, "effective_start")
        end = _parse_date_str(effective_end, "effective_end")
        decision_date = _local_date(decided_at, "decided_at")
        if end < start:
            return _error(
                "invalid_term",
                f"effective_end {effective_end} must be on or after effective_start {effective_start}.",
                "effective_end",
            )
        if start < decision_date:
            return _error(
                "invalid_term",
                f"effective_start {effective_start} may not precede the decision date {decision_date.isoformat()}.",
                "effective_start",
            )
        return None

    def _overlap_error(
        self,
        vendor_id: str,
        category: str,
        site_id: str,
        effective_start: str,
        effective_end: str,
        exclude_approval_id: Optional[str],
    ) -> Optional[dict]:
        start = _parse_date_str(effective_start, "effective_start")
        end = _parse_date_str(effective_end, "effective_end")
        for approval in _current_approvals_in(self.config):
            if approval.status != "APPROVED" or approval.approval_id == exclude_approval_id:
                continue
            if (
                approval.vendor_id != vendor_id
                or approval.category != category
                or approval.site_id != site_id
            ):
                continue
            other_start = _parse_date_str(approval.effective_start, "effective_start")
            other_end = _parse_date_str(approval.effective_end, "effective_end")
            if start <= other_end and other_start <= end:
                return _error(
                    "overlapping_approval",
                    f"Current approval {approval.approval_id} v{approval.version} already covers "
                    f"({vendor_id}, {category}, {site_id}) from {approval.effective_start} to {approval.effective_end}.",
                    "effective_start",
                )
        return None

    def _validate_approved_draft(self, draft: ApprovalDecisionDraft) -> Optional[dict]:
        application = self._find_application(draft.application_id, draft.application_version)
        if application is None:
            return _error(
                "stale_application",
                f"Application {draft.application_id} v{draft.application_version} is not stored.",
                "application_version",
            )
        if application.status == "WITHDRAWN":
            return _error(
                "application_withdrawn",
                f"Application {draft.application_id} v{draft.application_version} is WITHDRAWN and cannot support an approval.",
                "application_version",
            )
        current_application = self._current_application(draft.application_id)
        if current_application is None or current_application.version != draft.application_version:
            current_version = None if current_application is None else current_application.version
            return _error(
                "stale_application",
                f"Application {draft.application_id} v{draft.application_version} is not current; current version is {current_version}.",
                "application_version",
            )
        for field in ("vendor_id", "vendor_name", "category", "site_id"):
            if getattr(draft, field) != getattr(application, field):
                return _error(
                    "subject_mismatch",
                    f"Draft {field} must match application value {getattr(application, field)}.",
                    field,
                )
        decided_dt = _parse_instant_str(draft.decided_at, "decided_at")
        submitted_dt = _parse_instant_str(application.submitted_at, "submitted_at")
        if decided_dt < submitted_dt:
            return _error(
                "decided_at_precedes_application",
                f"decided_at {draft.decided_at} must be on or after the cited application submitted_at {application.submitted_at}.",
                "decided_at",
            )
        if decided_dt > self._now():
            return _error(
                "decided_at_in_future",
                f"decided_at {draft.decided_at} may not be after current_time {self.config.current_time}.",
                "decided_at",
            )
        term_error = self._term_error(draft.effective_start, draft.effective_end, draft.decided_at)
        if term_error is not None:
            return term_error
        evidence_error = self._evidence_error(application, draft.decided_at)
        if evidence_error is not None:
            return evidence_error
        conditions_error = self._conditions_error(
            application, draft.effective_end, draft.conditions
        )
        if conditions_error is not None:
            return conditions_error
        return self._overlap_error(
            draft.vendor_id,
            draft.category,
            draft.site_id,
            draft.effective_start,
            draft.effective_end,
            draft.approval_id,
        )

    # -- inbound vendor applications -------------------------------------

    @tool
    def import_vendor_application(
        self,
        application_id: str,
        version: int,
        supersedes_version: Optional[int],
        vendor_id: str,
        vendor_name: str,
        category: str,
        site_id: str,
        submitted_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        contact_name: str,
        contact_email: str,
        insurance_carrier: str,
        insurance_expiry: Annotated[str, Field(json_schema_extra={"format": "date"})],
        safety_program: str,
        w9_received: bool,
        status: Literal["SUBMITTED", "CORRECTED", "WITHDRAWN"],
    ) -> dict:
        """Import one version of a vendor onboarding application from KeystoneMachineWorks.

        Stores the exact 15-key VOA wire object after validating version order, shared
        references and status. An exact duplicate, non-next version, changed subject key,
        future submitted_at or unknown vendor/site is refused without writing.

        Args:
            application_id: VOA business ID, e.g. VOA-2026-0042.
            version: Positive integer version; must be the next version for the application_id.
            supersedes_version: Immediately prior version; null on version 1.
            vendor_id: Shared vendor reference ID, e.g. VND-KEY-014.
            vendor_name: Vendor legal name as sent.
            category: Vendor category code as sent.
            site_id: Shared site reference ID, e.g. SITE-SAU-01.
            submitted_at: Timezone-aware ISO 8601 instant of submission.
            contact_name: Vendor contact name.
            contact_email: Vendor contact email.
            insurance_carrier: Carrier named on the insurance certificate.
            insurance_expiry: Certificate expiry date as YYYY-MM-DD.
            safety_program: Safety-program code declared by the vendor.
            w9_received: Whether the producer declared a received W-9.
            status: SUBMITTED, CORRECTED, or WITHDRAWN.

        Returns:
            The stored 15-key VOA object, or an error envelope with success false and a code/message.
        """
        try:
            _require_str(application_id, "application_id")
            _require_int(version, "version", 1)
            if supersedes_version is not None:
                _require_int(supersedes_version, "supersedes_version", 1)
            _require_str(vendor_id, "vendor_id")
            _require_str(vendor_name, "vendor_name")
            _require_str(category, "category")
            _require_str(site_id, "site_id")
            _parse_instant_str(submitted_at, "submitted_at")
            _require_str(contact_name, "contact_name")
            _require_str(contact_email, "contact_email")
            _require_str(insurance_carrier, "insurance_carrier")
            _parse_date_str(insurance_expiry, "insurance_expiry")
            _require_str(safety_program, "safety_program")
            _require_bool(w9_received, "w9_received")
            if status not in ("SUBMITTED", "CORRECTED", "WITHDRAWN"):
                raise ValueError("status must be SUBMITTED, CORRECTED, or WITHDRAWN")
        except ValueError as exc:
            return _error("invalid_argument", str(exc))

        if vendor_id not in self.config.vendors:
            return _error(
                "unknown_vendor",
                f"vendor_id {vendor_id} is not a shared vendor row; accepted values are "
                f"{', '.join(sorted(self.config.vendors))}.",
                "vendor_id",
            )
        if site_id not in self.config.sites:
            return _error(
                "unknown_site",
                f"site_id {site_id} is not a shared site row; accepted values are "
                f"{', '.join(sorted(self.config.sites))}.",
                "site_id",
            )
        submitted_dt = _parse_instant_str(submitted_at, "submitted_at")
        if submitted_dt > self._now():
            return _error(
                "submitted_at_in_future",
                f"submitted_at {submitted_at} may not be after current_time {self.config.current_time}.",
                "submitted_at",
            )

        existing = [
            application
            for application in self.config.vendor_applications.values()
            if application.application_id == application_id
        ]
        if not existing:
            if version != 1:
                return _error(
                    "non_next_version",
                    f"VOA {application_id} has no stored versions; the first version must be 1.",
                    "version",
                )
            if supersedes_version is not None:
                return _error(
                    "invalid_supersedes",
                    "supersedes_version must be null on version 1.",
                    "supersedes_version",
                )
        else:
            max_version = max(row.version for row in existing)
            prior = next((row for row in existing if row.version == version), None)
            if prior is not None:
                supplied = {
                    "application_id": application_id,
                    "version": version,
                    "supersedes_version": supersedes_version,
                    "vendor_id": vendor_id,
                    "vendor_name": vendor_name,
                    "category": category,
                    "site_id": site_id,
                    "submitted_at": submitted_at,
                    "contact_name": contact_name,
                    "contact_email": contact_email,
                    "insurance_carrier": insurance_carrier,
                    "insurance_expiry": insurance_expiry,
                    "safety_program": safety_program,
                    "w9_received": w9_received,
                    "status": status,
                }
                if prior.model_dump() == supplied:
                    return _error(
                        "duplicate_import",
                        "Application version already imported with identical values.",
                        "version",
                    )
                return _error(
                    "version_conflict",
                    f"VOA {application_id} v{version} already exists with different values.",
                    "version",
                )
            if version != max_version + 1:
                return _error(
                    "non_next_version",
                    f"VOA {application_id} v{version} is not the next version; next version is {max_version + 1}.",
                    "version",
                )
            if supersedes_version != max_version:
                return _error(
                    "invalid_supersedes",
                    f"VOA {application_id} v{version} must have supersedes_version {max_version}.",
                    "supersedes_version",
                )
            current = next(row for row in existing if row.version == max_version)
            if vendor_id != current.vendor_id or site_id != current.site_id:
                return _error(
                    "subject_key_change",
                    f"VOA {application_id} v{version} must keep vendor_id {current.vendor_id} and site_id "
                    f"{current.site_id}; changing either requires a new application_id.",
                    "vendor_id" if vendor_id != current.vendor_id else "site_id",
                )

        try:
            application = VendorApplication(
                application_id=application_id,
                version=version,
                supersedes_version=supersedes_version,
                vendor_id=vendor_id,
                vendor_name=vendor_name,
                category=category,
                site_id=site_id,
                submitted_at=submitted_at,
                contact_name=contact_name,
                contact_email=contact_email,
                insurance_carrier=insurance_carrier,
                insurance_expiry=insurance_expiry,
                safety_program=safety_program,
                w9_received=w9_received,
                status=status,
            )
            new_applications = dict(self.config.vendor_applications)
            new_applications[_version_key(application.application_id, application.version)] = application
            self._commit(vendor_applications=new_applications)
        except Exception as exc:
            return _error("invalid_application", f"Application was refused: {exc}")
        return application.model_dump()

    @tool
    def list_vendor_applications(
        self,
        application_id: Optional[str] = None,
        vendor_id: Optional[str] = None,
        version: Optional[int] = None,
    ) -> dict:
        """List stored vendor onboarding applications and every retained version.

        Args:
            application_id: Optional VOA business ID filter.
            vendor_id: Optional shared vendor reference ID filter.
            version: Optional exact integer version filter.

        Returns:
            An applications array of exact 15-key VOA objects ordered by application_id and
            descending version; unknown filters produce an empty array.
        """
        try:
            if application_id is not None:
                _require_str(application_id, "application_id")
            if vendor_id is not None:
                _require_str(vendor_id, "vendor_id")
            if version is not None:
                _require_int(version, "version", 1)
        except ValueError as exc:
            return _error("invalid_argument", str(exc))

        rows = []
        for application in self.config.vendor_applications.values():
            if application_id is not None and application.application_id != application_id:
                continue
            if vendor_id is not None and application.vendor_id != vendor_id:
                continue
            if version is not None and application.version != version:
                continue
            rows.append(application)
        rows.sort(key=lambda row: (row.application_id, -row.version))
        return {"applications": [row.model_dump() for row in rows]}

    # -- local decisions --------------------------------------------------

    @tool
    def record_vendor_approval_decision(
        self,
        application_id: str,
        application_version: int,
        decision_status: Literal["APPROVED", "DENIED"],
        effective_start: Annotated[str, Field(json_schema_extra={"format": "date"})],
        effective_end: Annotated[str, Field(json_schema_extra={"format": "date"})],
        conditions: Optional[str],
        approval_id: Optional[str] = None,
        decided_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
    ) -> dict:
        """Create or replace an unsent decision for one current application version.

        A new APPROVED or DENIED decision omits approval_id. Correcting or renewing an
        existing APPROVED VAP supplies approval_id and keeps the same vendor/category/site
        scope. APPROVED requires a received W-9 when policy requires it, insurance expiring
        after the decision and current local dates, an accepted safety program, a valid term
        starting on or after the decision date, and no overlapping current approval. If the
        certificate expires before effective_end, conditions must state the renewal condition.
        Nothing is sent until export_vendor_approval.

        Args:
            application_id: VOA business ID whose current evidence is cited.
            application_version: Exact current VOA version being decided.
            decision_status: APPROVED or DENIED.
            effective_start: Inclusive start date YYYY-MM-DD in America/New_York.
            effective_end: Inclusive end date YYYY-MM-DD in America/New_York.
            conditions: Conditions text, or null when unconditional; required when a certificate
                expires before effective_end.
            approval_id: Existing APPROVED VAP ID to correct or renew; omit for a new decision.
            decided_at: Optional corrected decision instant; omit for current_time or the
                preserved instant of an in-term correction.

        Returns:
            The local draft object with draft_id and decision fields; no VAP is sent until
            export_vendor_approval.
        """
        try:
            _require_str(application_id, "application_id")
            _require_int(application_version, "application_version", 1)
            if decision_status not in ("APPROVED", "DENIED"):
                raise ValueError("decision_status must be APPROVED or DENIED")
            _parse_date_str(effective_start, "effective_start")
            _parse_date_str(effective_end, "effective_end")
            _require_optional_str(conditions, "conditions")
            if approval_id is not None:
                _require_str(approval_id, "approval_id")
            if decided_at is not None:
                _parse_instant_str(decided_at, "decided_at")
        except ValueError as exc:
            return _error("invalid_argument", str(exc))

        application = self._find_application(application_id, application_version)
        if application is None:
            return _error(
                "application_not_found",
                f"Application {application_id} v{application_version} is not stored.",
                "application_version",
            )
        current_application = self._current_application(application_id)
        if current_application is None or current_application.version != application_version:
            current_version = None if current_application is None else current_application.version
            return _error(
                "stale_application",
                f"Application {application_id} v{application_version} is not current; current version is {current_version}.",
                "application_version",
            )
        if application.status == "WITHDRAWN":
            return _error(
                "application_withdrawn",
                f"Application {application_id} v{application_version} is WITHDRAWN and cannot be decided.",
                "application_version",
            )

        current_approval: Optional[VendorApproval] = None
        if approval_id is not None:
            current_approval = self._current_approval(approval_id)
            if current_approval is None:
                return _error(
                    "approval_not_found",
                    f"No VAP with approval_id {approval_id} is stored.",
                    "approval_id",
                )
            if current_approval.status != "APPROVED":
                return _error(
                    "approval_not_correctable",
                    f"Only a current APPROVED VAP can be corrected or renewed; {approval_id} is "
                    f"{current_approval.status}.",
                    "approval_id",
                )
            if decision_status == "DENIED":
                return _error(
                    "denial_requires_new_approval_id",
                    "A denial is a new decision; omit approval_id, or use record_vendor_approval_withdrawal "
                    "to revoke an existing approval.",
                    "approval_id",
                )
            for field in ("vendor_id", "category", "site_id"):
                if getattr(application, field) != getattr(current_approval, field):
                    return _error(
                        "subject_key_change",
                        f"Application {field} {getattr(application, field)} does not match current approval "
                        f"{getattr(current_approval, field)}; changing a subject key requires a new approval_id.",
                        field,
                    )
            effective_start_date = _parse_date_str(effective_start, "effective_start")
            current_end_date = _parse_date_str(current_approval.effective_end, "effective_end")
            if decided_at is None:
                if effective_start_date > current_end_date:
                    resolved_decided_at = self.config.current_time
                else:
                    resolved_decided_at = current_approval.decided_at
            else:
                resolved_decided_at = decided_at
        else:
            if decision_status == "DENIED":
                resolved_decided_at = decided_at if decided_at is not None else self.config.current_time
            else:
                resolved_decided_at = decided_at if decided_at is not None else self.config.current_time

        decided_dt = _parse_instant_str(resolved_decided_at, "decided_at")
        submitted_dt = _parse_instant_str(application.submitted_at, "submitted_at")
        if decided_dt < submitted_dt:
            return _error(
                "decided_at_precedes_application",
                f"decided_at {resolved_decided_at} must be on or after the cited application submitted_at "
                f"{application.submitted_at}; supply a corrected decided_at if needed.",
                "decided_at",
            )
        if decided_dt > self._now():
            return _error(
                "decided_at_in_future",
                f"decided_at {resolved_decided_at} may not be after current_time {self.config.current_time}.",
                "decided_at",
            )

        term_error = self._term_error(effective_start, effective_end, resolved_decided_at)
        if term_error is not None:
            return term_error

        if decision_status == "APPROVED":
            evidence_error = self._evidence_error(application, resolved_decided_at)
            if evidence_error is not None:
                return evidence_error
            conditions_error = self._conditions_error(application, effective_end, conditions)
            if conditions_error is not None:
                return conditions_error
            overlap_error = self._overlap_error(
                application.vendor_id,
                application.category,
                application.site_id,
                effective_start,
                effective_end,
                approval_id,
            )
            if overlap_error is not None:
                return overlap_error

        try:
            draft_id, draft_sequence = self._alloc_draft_id()
            draft = ApprovalDecisionDraft(
                draft_id=draft_id,
                approval_id=approval_id,
                base_version=None if current_approval is None else current_approval.version,
                decision_status=decision_status,
                vendor_id=application.vendor_id,
                vendor_name=application.vendor_name,
                category=application.category,
                site_id=application.site_id,
                application_id=application.application_id,
                application_version=application.version,
                effective_start=effective_start,
                effective_end=effective_end,
                conditions=conditions,
                decided_at=resolved_decided_at,
            )
            new_drafts = {}
            for existing_id, existing_draft in self.config.approval_drafts.items():
                if approval_id is not None:
                    if existing_draft.approval_id == approval_id:
                        continue
                elif existing_draft.approval_id is None and existing_draft.application_id == application_id:
                    continue
                new_drafts[existing_id] = existing_draft
            new_drafts[draft_id] = draft
            self._commit(approval_drafts=new_drafts, draft_seq=draft_sequence)
        except Exception as exc:
            return _error("invalid_decision", f"Decision draft was refused: {exc}")
        return draft.model_dump()

    @tool
    def record_vendor_approval_withdrawal(self, approval_id: str) -> dict:
        """Create an unsent terminal withdrawal for an existing current APPROVED VAP.

        The draft copies the current approval scope, evidence pin, term and conditions and
        sets decided_at to current_time. It becomes the next VAP version only when exported.

        Args:
            approval_id: VAP business ID whose current version is APPROVED.

        Returns:
            The local WITHDRAWN draft, or an error envelope when the approval is missing or
            already terminal.
        """
        try:
            _require_str(approval_id, "approval_id")
        except ValueError as exc:
            return _error("invalid_argument", str(exc))

        current = self._current_approval(approval_id)
        if current is None:
            return _error(
                "approval_not_found",
                f"No VAP with approval_id {approval_id} is stored.",
                "approval_id",
            )
        if current.status != "APPROVED":
            return _error(
                "approval_not_withdrawable",
                f"Only a current APPROVED VAP can be withdrawn; {approval_id} is {current.status}.",
                "approval_id",
            )
        if _parse_instant_str(self.config.current_time, "current_time") < _parse_instant_str(
            current.decided_at, "decided_at"
        ):
            return _error(
                "invalid_clock",
                f"current_time {self.config.current_time} precedes the approval decided_at {current.decided_at}.",
                "approval_id",
            )

        try:
            draft_id, draft_sequence = self._alloc_draft_id()
            draft = ApprovalDecisionDraft(
                draft_id=draft_id,
                approval_id=current.approval_id,
                base_version=current.version,
                decision_status="WITHDRAWN",
                vendor_id=current.vendor_id,
                vendor_name=current.vendor_name,
                category=current.category,
                site_id=current.site_id,
                application_id=current.application_id,
                application_version=current.application_version,
                effective_start=current.effective_start,
                effective_end=current.effective_end,
                conditions=current.conditions,
                decided_at=self.config.current_time,
            )
            new_drafts = {
                existing_id: existing_draft
                for existing_id, existing_draft in self.config.approval_drafts.items()
                if existing_draft.approval_id != approval_id
            }
            new_drafts[draft_id] = draft
            self._commit(approval_drafts=new_drafts, draft_seq=draft_sequence)
        except Exception as exc:
            return _error("invalid_decision", f"Withdrawal draft was refused: {exc}")
        return draft.model_dump()

    @tool
    def discard_vendor_approval_decision(self, draft_id: str) -> dict:
        """Discard an unsent approval, denial, or withdrawal draft.

        Args:
            draft_id: Local draft identifier returned by a record tool.

        Returns:
            The discarded draft_id and discarded true, or an error envelope for an unknown draft.
        """
        try:
            _require_str(draft_id, "draft_id")
        except ValueError as exc:
            return _error("invalid_argument", str(exc))
        if draft_id not in self.config.approval_drafts:
            return _error(
                "draft_not_found",
                f"No unsent draft exists for draft_id {draft_id}.",
                "draft_id",
            )
        try:
            new_drafts = {
                existing_id: existing_draft
                for existing_id, existing_draft in self.config.approval_drafts.items()
                if existing_id != draft_id
            }
            self._commit(approval_drafts=new_drafts)
        except Exception as exc:
            return _error("state_validation_failed", f"Draft removal was refused: {exc}")
        return {"draft_id": draft_id, "discarded": True}

    @tool
    def list_approval_drafts(
        self,
        draft_id: Optional[str] = None,
        approval_id: Optional[str] = None,
    ) -> dict:
        """List local unsent decision drafts for correction or discard before export.

        Args:
            draft_id: Optional local draft ID filter.
            approval_id: Optional existing VAP ID filter.

        Returns:
            A drafts array ordered by draft_id, each containing every local draft field;
            unknown filters produce an empty array.
        """
        try:
            if draft_id is not None:
                _require_str(draft_id, "draft_id")
            if approval_id is not None:
                _require_str(approval_id, "approval_id")
        except ValueError as exc:
            return _error("invalid_argument", str(exc))
        rows = []
        for draft in self.config.approval_drafts.values():
            if draft_id is not None and draft.draft_id != draft_id:
                continue
            if approval_id is not None and draft.approval_id != approval_id:
                continue
            rows.append(draft)
        rows.sort(key=lambda row: row.draft_id)
        return {"drafts": [row.model_dump() for row in rows]}

    @tool
    def export_vendor_approval(self, draft_id: str) -> dict:
        """Publish a recorded decision as the next VAP wire version to PurchasingDesk.

        Re-validates the draft against current state before writing. APPROVED drafts must
        still cite the current non-WITHDRAWN application and pass all evidence, term and
        overlap gates; DENIED drafts must have a valid term; WITHDRAWN drafts require the
        current VAP to still be APPROVED. The consumed draft is deleted on success.

        Args:
            draft_id: Local draft identifier to publish.

        Returns:
            The exact VAP wire object with no local fields, or an error envelope; refusals
            leave the draft and all state unchanged.
        """
        try:
            _require_str(draft_id, "draft_id")
        except ValueError as exc:
            return _error("invalid_argument", str(exc))

        draft = self.config.approval_drafts.get(draft_id)
        if draft is None:
            return _error(
                "draft_not_found",
                f"No unsent draft exists for draft_id {draft_id}.",
                "draft_id",
            )

        if draft.decision_status == "APPROVED":
            validation_error = self._validate_approved_draft(draft)
            if validation_error is not None:
                return validation_error
        elif draft.decision_status == "DENIED":
            if draft.approval_id is not None:
                return _error(
                    "denial_requires_new_approval_id",
                    "A denial cannot be a version of an existing approval; omit approval_id when recording it.",
                    "approval_id",
                )
            application = self._find_application(draft.application_id, draft.application_version)
            if application is None:
                return _error(
                    "stale_application",
                    f"Application {draft.application_id} v{draft.application_version} is not stored.",
                    "application_version",
                )
            for field in ("vendor_id", "vendor_name", "category", "site_id"):
                if getattr(draft, field) != getattr(application, field):
                    return _error(
                        "subject_mismatch",
                        f"Draft {field} must match application value {getattr(application, field)}.",
                        field,
                    )
            term_error = self._term_error(draft.effective_start, draft.effective_end, draft.decided_at)
            if term_error is not None:
                return term_error
            if _parse_instant_str(draft.decided_at, "decided_at") < _parse_instant_str(
                application.submitted_at, "submitted_at"
            ):
                return _error(
                    "decided_at_precedes_application",
                    f"decided_at {draft.decided_at} must be on or after application submitted_at {application.submitted_at}.",
                    "decided_at",
                )
            if _parse_instant_str(draft.decided_at, "decided_at") > self._now():
                return _error(
                    "decided_at_in_future",
                    f"decided_at {draft.decided_at} may not be after current_time {self.config.current_time}.",
                    "decided_at",
                )
        else:
            if draft.approval_id is None:
                return _error(
                    "approval_not_found",
                    "A withdrawal draft must name an existing approval_id.",
                    "approval_id",
                )
            current = self._current_approval(draft.approval_id)
            if current is None:
                return _error(
                    "approval_not_found",
                    f"No VAP with approval_id {draft.approval_id} is stored.",
                    "approval_id",
                )
            if draft.base_version != current.version:
                return _error(
                    "stale_draft",
                    f"Draft targets {draft.approval_id} v{draft.base_version}, but current version is "
                    f"{current.version}; record the decision again.",
                    "base_version",
                )
            if current.status != "APPROVED":
                return _error(
                    "approval_not_withdrawable",
                    f"Only a current APPROVED VAP can be withdrawn; {draft.approval_id} is {current.status}.",
                    "approval_id",
                )
            for field in (
                "vendor_id",
                "vendor_name",
                "category",
                "site_id",
                "application_id",
                "application_version",
                "effective_start",
                "effective_end",
                "conditions",
            ):
                if getattr(draft, field) != getattr(current, field):
                    return _error(
                        "withdrawal_copy_mismatch",
                        f"Withdrawal field {field} must match current approval value {getattr(current, field)}.",
                        field,
                    )
            if _parse_instant_str(draft.decided_at, "decided_at") < _parse_instant_str(
                current.decided_at, "decided_at"
            ):
                return _error(
                    "decided_at_precedes_approval",
                    f"Withdrawal decided_at {draft.decided_at} must be on or after approval decided_at {current.decided_at}.",
                    "decided_at",
                )
            if _parse_instant_str(draft.decided_at, "decided_at") > self._now():
                return _error(
                    "decided_at_in_future",
                    f"decided_at {draft.decided_at} may not be after current_time {self.config.current_time}.",
                    "decided_at",
                )

        try:
            if draft.approval_id is None:
                approval_id, approval_sequence = self._alloc_approval_id()
                version = 1
                supersedes_version = None
                counter_update: Dict[str, int] = {"approval_seq": approval_sequence}
            else:
                current = self._current_approval(draft.approval_id)
                if current is None:
                    return _error(
                        "approval_not_found",
                        f"No VAP with approval_id {draft.approval_id} is stored.",
                        "approval_id",
                    )
                if draft.base_version != current.version:
                    return _error(
                        "stale_draft",
                        f"Draft targets {draft.approval_id} v{draft.base_version}, but current version is "
                        f"{current.version}; record the decision again.",
                        "base_version",
                    )
                if current.status != "APPROVED":
                    return _error(
                        "approval_not_correctable",
                        f"Only a current APPROVED VAP can be corrected; {draft.approval_id} is {current.status}.",
                        "approval_id",
                    )
                for field in ("vendor_id", "category", "site_id"):
                    if getattr(draft, field) != getattr(current, field):
                        return _error(
                            "subject_key_change",
                            f"Draft {field} {getattr(draft, field)} does not match current approval "
                            f"{getattr(current, field)}; changing a subject key requires a new approval_id.",
                            field,
                        )
                approval_id = current.approval_id
                version = current.version + 1
                supersedes_version = current.version
                counter_update = {}

            approval = VendorApproval(
                approval_id=approval_id,
                version=version,
                supersedes_version=supersedes_version,
                vendor_id=draft.vendor_id,
                vendor_name=draft.vendor_name,
                category=draft.category,
                site_id=draft.site_id,
                application_id=draft.application_id,
                application_version=draft.application_version,
                effective_start=draft.effective_start,
                effective_end=draft.effective_end,
                status=draft.decision_status,
                conditions=draft.conditions,
                approved_by="EMP-5120",
                decided_at=draft.decided_at,
            )
            new_approvals = dict(self.config.vendor_approvals)
            new_approvals[_version_key(approval.approval_id, approval.version)] = approval
            new_drafts = {
                existing_id: existing_draft
                for existing_id, existing_draft in self.config.approval_drafts.items()
                if existing_id != draft_id
            }
            self._commit(
                vendor_approvals=new_approvals,
                approval_drafts=new_drafts,
                **counter_update,
            )
        except Exception as exc:
            return _error("invalid_approval", f"VAP export was refused: {exc}")
        return approval.model_dump()

    @tool
    def list_vendor_approvals(
        self,
        approval_id: Optional[str] = None,
        vendor_id: Optional[str] = None,
        category: Optional[str] = None,
        site_id: Optional[str] = None,
        version: Optional[int] = None,
    ) -> dict:
        """List exported vendor approvals and every retained VAP version.

        Args:
            approval_id: Optional VAP business ID filter.
            vendor_id: Optional shared vendor reference ID filter.
            category: Optional category scope filter.
            site_id: Optional site scope filter.
            version: Optional exact integer version filter.

        Returns:
            An approvals array of exact 15-key VAP objects ordered by approval_id and
            descending version; unknown filters produce an empty array. Highest version is current.
        """
        try:
            if approval_id is not None:
                _require_str(approval_id, "approval_id")
            if vendor_id is not None:
                _require_str(vendor_id, "vendor_id")
            if category is not None:
                _require_str(category, "category")
            if site_id is not None:
                _require_str(site_id, "site_id")
            if version is not None:
                _require_int(version, "version", 1)
        except ValueError as exc:
            return _error("invalid_argument", str(exc))
        rows = []
        for approval in self.config.vendor_approvals.values():
            if approval_id is not None and approval.approval_id != approval_id:
                continue
            if vendor_id is not None and approval.vendor_id != vendor_id:
                continue
            if category is not None and approval.category != category:
                continue
            if site_id is not None and approval.site_id != site_id:
                continue
            if version is not None and approval.version != version:
                continue
            rows.append(approval)
        rows.sort(key=lambda row: (row.approval_id, -row.version))
        return {"approvals": [row.model_dump() for row in rows]}

    @tool
    def export_authorized_vendor_notice(
        self,
        approval_id: str,
        approval_version: int,
        status: Literal["AUTHORIZED", "WITHDRAWN"],
        notice_id: Optional[str] = None,
        issued_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
    ) -> dict:
        """Publish or withdraw an AVN wire to ShopOffice for one current VAP version.

        AUTHORIZED requires the cited version to be the current APPROVED VAP and the term to
        end on or after the current America/New_York date. WITHDRAWN requires the current VAP
        to be WITHDRAWN, an existing notice_id, and copies the prior notice scope and term.
        Omit notice_id only for a first notice. issued_at defaults to current_time.

        Args:
            approval_id: VAP business ID being communicated or withdrawn.
            approval_version: Exact VAP version; must be the current version.
            status: AUTHORIZED or WITHDRAWN.
            notice_id: Existing AVN ID for a later version; omit for the first notice.
            issued_at: Optional corrected issue instant; omit for current_time.

        Returns:
            The exact 13-key AVN wire object, or an error envelope; refusals leave all state unchanged.
        """
        try:
            _require_str(approval_id, "approval_id")
            _require_int(approval_version, "approval_version", 1)
            if status not in ("AUTHORIZED", "WITHDRAWN"):
                raise ValueError("status must be AUTHORIZED or WITHDRAWN")
            if notice_id is not None:
                _require_str(notice_id, "notice_id")
            if issued_at is not None:
                _parse_instant_str(issued_at, "issued_at")
        except ValueError as exc:
            return _error("invalid_argument", str(exc))

        approval = self._find_approval(approval_id, approval_version)
        if approval is None:
            return _error(
                "approval_not_found",
                f"VAP {approval_id} v{approval_version} is not stored.",
                "approval_version",
            )
        current_approval = self._current_approval(approval_id)
        if current_approval is None or current_approval.version != approval_version:
            current_version = None if current_approval is None else current_approval.version
            return _error(
                "approval_not_current",
                f"VAP {approval_id} v{approval_version} is not current; current version is {current_version}.",
                "approval_version",
            )

        existing_notices = [
            notice
            for notice in self.config.authorized_vendor_notices.values()
            if notice.approval_id == approval_id
        ]
        prior_notice: Optional[AuthorizedVendorNotice] = None
        if notice_id is not None:
            prior_notice = self._current_notice(notice_id)
            if prior_notice is None:
                return _error(
                    "notice_not_found",
                    f"No AVN with notice_id {notice_id} is stored.",
                    "notice_id",
                )
            if prior_notice.approval_id != approval_id:
                return _error(
                    "notice_subject_mismatch",
                    f"AVN {notice_id} belongs to approval_id {prior_notice.approval_id}, not {approval_id}.",
                    "notice_id",
                )
            for field in ("vendor_id", "category", "site_id"):
                if getattr(prior_notice, field) != getattr(current_approval, field):
                    return _error(
                        "notice_subject_mismatch",
                        f"AVN {notice_id} {field} must be {getattr(current_approval, field)}.",
                        "notice_id",
                    )

        if status == "AUTHORIZED":
            if current_approval.status != "APPROVED":
                return _error(
                    "approval_not_current",
                    f"VAP {approval_id} v{approval_version} is {current_approval.status}, not APPROVED.",
                    "approval_version",
                )
            if _parse_date_str(current_approval.effective_end, "effective_end") < self._today():
                return _error(
                    "approval_expired",
                    f"VAP {approval_id} v{approval_version} expired on {current_approval.effective_end}.",
                    "approval_version",
                )
            if notice_id is None:
                if existing_notices:
                    return _error(
                        "notice_already_exists",
                        f"Approval {approval_id} already has AVN {existing_notices[0].notice_id}; supply notice_id "
                        "to issue a later AVN version.",
                        "notice_id",
                    )
                notice_id, notice_sequence = self._alloc_notice_id()
                version = 1
                supersedes_version = None
                counter_update = {"notice_seq": notice_sequence}
            else:
                assert prior_notice is not None
                version = prior_notice.version + 1
                supersedes_version = prior_notice.version
                counter_update = {}
            vendor_id = current_approval.vendor_id
            vendor_name = current_approval.vendor_name
            category = current_approval.category
            site_id = current_approval.site_id
            effective_start = current_approval.effective_start
            effective_end = current_approval.effective_end
        else:
            if notice_id is None:
                return _error(
                    "notice_required",
                    "A WITHDRAWN AVN requires the existing notice_id to version.",
                    "notice_id",
                )
            if current_approval.status != "WITHDRAWN":
                return _error(
                    "approval_not_withdrawn",
                    f"VAP {approval_id} v{approval_version} is {current_approval.status}, not WITHDRAWN.",
                    "approval_version",
                )
            assert prior_notice is not None
            version = prior_notice.version + 1
            supersedes_version = prior_notice.version
            counter_update = {}
            vendor_id = prior_notice.vendor_id
            vendor_name = prior_notice.vendor_name
            category = prior_notice.category
            site_id = prior_notice.site_id
            effective_start = prior_notice.effective_start
            effective_end = prior_notice.effective_end

        resolved_issued_at = issued_at if issued_at is not None else self.config.current_time
        issued_dt = _parse_instant_str(resolved_issued_at, "issued_at")
        if issued_dt < _parse_instant_str(current_approval.decided_at, "decided_at"):
            return _error(
                "issued_at_precedes_approval",
                f"issued_at {resolved_issued_at} must be on or after VAP decided_at {current_approval.decided_at}.",
                "issued_at",
            )
        if issued_dt > self._now():
            return _error(
                "issued_at_in_future",
                f"issued_at {resolved_issued_at} may not be after current_time {self.config.current_time}.",
                "issued_at",
            )

        try:
            notice = AuthorizedVendorNotice(
                notice_id=notice_id,
                version=version,
                supersedes_version=supersedes_version,
                vendor_id=vendor_id,
                vendor_name=vendor_name,
                category=category,
                site_id=site_id,
                approval_id=approval_id,
                approval_version=approval_version,
                effective_start=effective_start,
                effective_end=effective_end,
                status=status,
                issued_at=resolved_issued_at,
            )
            new_notices = dict(self.config.authorized_vendor_notices)
            new_notices[_version_key(notice.notice_id, notice.version)] = notice
            self._commit(authorized_vendor_notices=new_notices, **counter_update)
        except Exception as exc:
            return _error("invalid_notice", f"AVN export was refused: {exc}")
        return notice.model_dump()

    @tool
    def list_authorized_vendor_notices(
        self,
        notice_id: Optional[str] = None,
        approval_id: Optional[str] = None,
        vendor_id: Optional[str] = None,
        site_id: Optional[str] = None,
        version: Optional[int] = None,
    ) -> dict:
        """List exported authorized-vendor notices and every retained AVN version.

        Args:
            notice_id: Optional AVN business ID filter.
            approval_id: Optional VAP business ID filter.
            vendor_id: Optional shared vendor reference ID filter.
            site_id: Optional site scope filter.
            version: Optional exact integer version filter.

        Returns:
            A notices array of exact 13-key AVN objects ordered by notice_id and descending
            version; unknown filters produce an empty array. Highest version is current.
        """
        try:
            if notice_id is not None:
                _require_str(notice_id, "notice_id")
            if approval_id is not None:
                _require_str(approval_id, "approval_id")
            if vendor_id is not None:
                _require_str(vendor_id, "vendor_id")
            if site_id is not None:
                _require_str(site_id, "site_id")
            if version is not None:
                _require_int(version, "version", 1)
        except ValueError as exc:
            return _error("invalid_argument", str(exc))
        rows = []
        for notice in self.config.authorized_vendor_notices.values():
            if notice_id is not None and notice.notice_id != notice_id:
                continue
            if approval_id is not None and notice.approval_id != approval_id:
                continue
            if vendor_id is not None and notice.vendor_id != vendor_id:
                continue
            if site_id is not None and notice.site_id != site_id:
                continue
            if version is not None and notice.version != version:
                continue
            rows.append(notice)
        rows.sort(key=lambda row: (row.notice_id, -row.version))
        return {"notices": [row.model_dump() for row in rows]}

    @tool
    def get_vendor_authorization(self, vendor_id: str, category: str, site_id: str) -> dict:
        """Derive the current authorization state for one vendor/category/site matrix point.

        Selects, in order, a current APPROVED VAP covering today, the earliest future
        APPROVED VAP, the latest expired APPROVED VAP, or the latest terminal VAP. Expiry is
        derived inclusively from the dates and is never stored as a status. The selected
        approval's highest-version notice is returned when one exists.

        Args:
            vendor_id: Shared vendor reference ID of the matrix point.
            category: Category scope of the matrix point.
            site_id: Site scope of the matrix point.

        Returns:
            A matrix-point object with authorization_status ACTIVE, SCHEDULED, EXPIRED,
            WITHDRAWN, DENIED, or NONE, plus evidence_stale, notice_current, approval and notice.
        """
        try:
            _require_str(vendor_id, "vendor_id")
            _require_str(category, "category")
            _require_str(site_id, "site_id")
        except ValueError as exc:
            return _error("invalid_argument", str(exc))

        today = self._today()
        candidates = [
            approval
            for approval in _current_approvals_in(self.config)
            if approval.vendor_id == vendor_id
            and approval.category == category
            and approval.site_id == site_id
        ]
        active = [
            approval
            for approval in candidates
            if approval.status == "APPROVED"
            and _parse_date_str(approval.effective_start, "effective_start") <= today
            <= _parse_date_str(approval.effective_end, "effective_end")
        ]
        scheduled = [
            approval
            for approval in candidates
            if approval.status == "APPROVED"
            and _parse_date_str(approval.effective_start, "effective_start") > today
        ]
        expired = [
            approval
            for approval in candidates
            if approval.status == "APPROVED"
            and _parse_date_str(approval.effective_end, "effective_end") < today
        ]
        terminal = [
            approval for approval in candidates if approval.status in ("WITHDRAWN", "DENIED")
        ]

        selected: Optional[VendorApproval] = None
        if active:
            selected = max(
                active,
                key=lambda row: (
                    _parse_instant_str(row.decided_at, "decided_at"),
                    row.approval_id,
                ),
            )
            authorization_status = "ACTIVE"
        elif scheduled:
            selected = min(
                scheduled,
                key=lambda row: (row.effective_start, row.approval_id),
            )
            authorization_status = "SCHEDULED"
        elif expired:
            selected = max(
                expired,
                key=lambda row: (row.effective_end, row.approval_id),
            )
            authorization_status = "EXPIRED"
        elif terminal:
            selected = max(
                terminal,
                key=lambda row: (
                    _parse_instant_str(row.decided_at, "decided_at"),
                    row.approval_id,
                ),
            )
            authorization_status = selected.status
        else:
            return {
                "vendor_id": vendor_id,
                "category": category,
                "site_id": site_id,
                "authorization_status": "NONE",
                "evidence_stale": False,
                "notice_current": False,
                "approval": None,
                "notice": None,
            }

        notices = [
            notice
            for notice in self.config.authorized_vendor_notices.values()
            if notice.approval_id == selected.approval_id
        ]
        notice: Optional[AuthorizedVendorNotice] = None
        if notices:
            notice = max(notices, key=lambda row: (row.version, row.notice_id))

        evidence_stale = False
        if selected.status == "APPROVED":
            current_application = self._current_application(selected.application_id)
            evidence_stale = (
                current_application is None
                or current_application.version != selected.application_version
                or current_application.status == "WITHDRAWN"
            )

        notice_current = False
        if notice is not None:
            if notice.status == "AUTHORIZED" and notice.approval_version == selected.version:
                notice_current = True
            if (
                selected.status == "WITHDRAWN"
                and notice.status == "WITHDRAWN"
                and notice.approval_version == selected.version
            ):
                notice_current = True

        return {
            "vendor_id": vendor_id,
            "category": category,
            "site_id": site_id,
            "authorization_status": authorization_status,
            "evidence_stale": evidence_stale,
            "notice_current": notice_current,
            "approval": selected.model_dump(),
            "notice": None if notice is None else notice.model_dump(),
        }

    @tool
    def list_reference_data(self) -> dict:
        """List shared site and vendor rows and the local category policies.

        Returns:
            A reference object with sites, vendors and category_policies arrays. These rows
            validate incoming IDs and display opening vendor status; they do not confer
            authorization, which is derived only from VAP records.
        """
        sites = [self.config.sites[key].model_dump() for key in sorted(self.config.sites)]
        vendors = [self.config.vendors[key].model_dump() for key in sorted(self.config.vendors)]
        policies = [
            self.config.category_policies[key].model_dump()
            for key in sorted(self.config.category_policies)
        ]
        return {"sites": sites, "vendors": vendors, "category_policies": policies}


TOOL_CLASS = VendorGate
