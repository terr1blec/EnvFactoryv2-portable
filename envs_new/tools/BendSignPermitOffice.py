"""Bend Sign Permit Office environment.

City of Bend sign-permit review desk for the 2026 Mill District build-out: versioned
permit applications arrive from Summit Sign Works, and the reviewer issues versioned
APPROVED / DENIED / REVISION_REQUIRED / EXPIRED decisions and withdrawal records.
"""

from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - zoneinfo is present on supported runtimes
    from zoneinfo import ZoneInfo

    _PACIFIC_TZ = ZoneInfo("America/Los_Angeles")
except Exception:  # pragma: no cover
    _PACIFIC_TZ = None


# ---------------------------------------------------------------------------
# Shared constants and reference values
# ---------------------------------------------------------------------------

SITE_ID = "SITE-MD-14"
PACKAGE_ID = "PKG-MD14-STOREFRONT"
JURISDICTION_ID = "JUR-BEND-SIGN"
SITE_ADDRESS = "850 NW Mill Street, Bend, OR 97701"
SIGN_DISTRICT = "SD3"
SIGN_DISTRICT_NAME = "Downtown business district and mixed-use areas"
PRIMARY_FACADE_WIDTH_FT = 60.0
SIGN_AREA_ALLOWANCE_SQFT = 90.0
INDIVIDUAL_SIGN_MAX_SQFT = 85.0
AREA_ALLOWANCE_SQFT_PER_FACADE_FT = 1.5
TIME_ZONE_NAME = "America/Los_Angeles"
SIGN_AREA_METHOD = (
    "SIMULATOR_BOUNDING_BOX_WIDTH_MM_X_HEIGHT_MM; 1 sq ft = 92903.04 mm2"
)
STANDARD_SOURCE_LABEL = (
    "SIMULATOR_REFERENCE; 1.5 sq ft per facade ft from proposed BC 9.50.090; "
    "individual cap and site allowance are simulator-local"
)

APPLICATION_STATUSES = ("SUBMITTED", "WITHDRAWN")
DECISION_STATUSES = ("APPROVED", "DENIED", "REVISION_REQUIRED", "EXPIRED")
WITHDRAWAL_SOURCES = ("RECEIVED_APPLICATION_VERSION", "APPLICANT_NOTICE")
WITHDRAWAL_REASON_CODES = ("APPLICANT_WITHDRAWAL", "PROJECT_CANCELLED")
WITHDRAWAL_STATUSES = ("ACTIVE", "VOIDED")
VOID_REASON_CODES = ("LOCAL_RECORD_CORRECTION", "DUPLICATE_NOTICE")

CONDITION_CODES = [
    "PROVIDE_ENGINEER_STAMP_BEFORE_INSTALL",
    "PROVIDE_PROPERTY_LINE_SURVEY",
]
DENIAL_REASONS = [
    "EXCEEDS_DISTRICT_SIGN_AREA",
    "EXCEEDS_INDIVIDUAL_SIGN_MAX",
    "PROHIBITED_ILLUMINATION_IN_SIGN_DISTRICT",
    "SIGN_TYPE_NOT_ALLOWED_IN_SIGN_DISTRICT",
]
ALLOWED_SIGN_TYPES = ["ILLUMINATED_CHANNEL_LETTER", "WALL", "MONUMENT"]

_DENIAL_FOR_CHECK = {
    "SIGN_TYPE_ALLOWED": "SIGN_TYPE_NOT_ALLOWED_IN_SIGN_DISTRICT",
    "ILLUMINATION_ALLOWED": "PROHIBITED_ILLUMINATION_IN_SIGN_DISTRICT",
    "DISTRICT_SIGN_AREA": "EXCEEDS_DISTRICT_SIGN_AREA",
    "INDIVIDUAL_SIGN_MAX": "EXCEEDS_INDIVIDUAL_SIGN_MAX",
}
_STANDARD_CHECK_ORDER = (
    "SIGN_TYPE_ALLOWED",
    "ILLUMINATION_ALLOWED",
    "DISTRICT_SIGN_AREA",
    "INDIVIDUAL_SIGN_MAX",
)

# 1 square foot = 92903.04 mm2, expressed exactly as integer hundredths of a mm2.
_MM2_PER_SQFT_HUNDREDTHS = 9290304
_MM2_PER_SQFT = Decimal("92903.04")


# ---------------------------------------------------------------------------
# Small helpers: refusals, identifiers, clocks, dates
# ---------------------------------------------------------------------------


class _Refusal(Exception):
    """Controlled refusal carrying the office's native error envelope."""

    def __init__(self, code, message, field=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self):
        error = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"success": False, "error": error}


def _require_str(value, field):
    if not isinstance(value, str):
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be a JSON string; received {type(value).__name__}.",
            field,
        )
    return value


def _require_id(value, field):
    text = _require_str(value, field)
    if not text:
        raise _Refusal(
            "INVALID_ARGUMENT", f"{field} must be a non-empty identifier.", field
        )
    return text


def _require_int(value, field, minimum=None):
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be a JSON integer; received {type(value).__name__}.",
            field,
        )
    if minimum is not None and value < minimum:
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be at least {minimum}; received {value}.",
            field,
        )
    return value


def _require_bool(value, field):
    if not isinstance(value, bool):
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be a JSON boolean; received {type(value).__name__}.",
            field,
        )
    return value


def _parse_instant(value):
    if not isinstance(value, str):
        raise ValueError("timestamp must be a string")
    text = value.strip()
    if not text:
        raise ValueError("timestamp must not be empty")
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        raise ValueError("timestamp must carry a UTC offset")
    return parsed.astimezone(timezone.utc)


def _format_instant(moment):
    moment = moment.astimezone(timezone.utc)
    if moment.microsecond:
        return moment.strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z"
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _normalize_instant(value, field):
    text = _require_str(value, field)
    try:
        return _format_instant(_parse_instant(text))
    except ValueError as exc:
        raise _Refusal(
            "INVALID_TIMESTAMP",
            f"{field} must be an ISO 8601 timestamp with a UTC offset; "
            f"received {text!r} ({exc}).",
            field,
        )


def _parse_date_field(value, field):
    text = _require_str(value, field)
    if len(text) != 10:
        raise _Refusal(
            "INVALID_DATE", f"{field} must be a YYYY-MM-DD date; received {text!r}.", field
        )
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise _Refusal(
            "INVALID_DATE",
            f"{field} must be a valid YYYY-MM-DD date; received {text!r} ({exc}).",
            field,
        )


def _nth_sunday(year, month, n):
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7  # date.weekday(): Monday=0, Sunday=6
    return 1 + offset + 7 * (n - 1)


def _pacific_local(moment):
    if _PACIFIC_TZ is not None:
        return moment.astimezone(_PACIFIC_TZ)
    year = moment.year
    dst_start = datetime(year, 3, _nth_sunday(year, 3, 2), 10, 0, tzinfo=timezone.utc)
    dst_end = datetime(year, 11, _nth_sunday(year, 11, 1), 9, 0, tzinfo=timezone.utc)
    offset_hours = -7 if dst_start <= moment < dst_end else -8
    return moment.astimezone(timezone(timedelta(hours=offset_hours)))


def _pacific_date(moment):
    return _pacific_local(moment).date()


def _app_key(permit_application_id, version):
    return f"{permit_application_id}#v{version}"


def _decision_key(permit_decision_id, version):
    return f"{permit_decision_id}#v{version}"


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------


class PermitApplicationVersion(BaseModel):
    """Immutable peer-produced sign-permit application version from Summit Sign Works."""

    permit_application_id: str = Field(
        default="", description="Business application ID preserved from the peer wire."
    )
    version: int = Field(
        default=1,
        ge=1,
        description="Integer version; the highest received version is current.",
    )
    status: Literal["SUBMITTED", "WITHDRAWN"] = Field(
        default="SUBMITTED",
        description="SUBMITTED or WITHDRAWN; WITHDRAWN is terminal for this version and authorizes nothing.",
    )
    sign_order_id: str = Field(
        default="",
        description="Summit Sign Works sign-order business ID copied from the wire.",
    )
    sign_order_version: int = Field(
        default=0,
        description="Sign-order version reviewed by this application version; values <=0 fail completeness review.",
    )
    site_id: str = Field(
        default="", description="Must be SITE-MD-14 for this office."
    )
    sign_package_id: str = Field(
        default="", description="Must be PKG-MD14-STOREFRONT for this office."
    )
    sign_type: str = Field(
        default="",
        description="Uppercase sign type from the wire; checked against the local sign-district allowed list.",
    )
    width_mm: int = Field(
        default=0,
        description="Sign width in integer millimeters; values <=0 are stored and fail completeness review.",
    )
    height_mm: int = Field(
        default=0,
        description="Sign height in integer millimeters; values <=0 are stored and fail completeness review.",
    )
    depth_mm: int = Field(
        default=0,
        description="Sign depth in integer millimeters; negative values are stored and fail completeness review.",
    )
    electrical_load_watts: int = Field(
        default=0,
        description="Electrical load in integer watts; negative values are stored and fail completeness review.",
    )
    mounting: str = Field(
        default="",
        description="Uppercase mounting code from the wire; empty values fail completeness review.",
    )
    zoning_district: str = Field(
        default="",
        description="Peer zoning attribute preserved verbatim; not translated and not used to resolve the Bend sign district.",
    )
    submitted_at: str = Field(
        default="",
        description="ISO 8601 UTC submission timestamp; future values are stored but fail SUBMITTED_AT_NOT_FUTURE until current_time passes.",
    )
    supersedes_version: Optional[int] = Field(
        default=None,
        ge=1,
        description="Immediately prior application version, or null for version 1.",
    )


class ApplicationWithdrawal(BaseModel):
    """Terminal record that a named application version is withdrawn."""

    withdrawal_id: str = Field(
        default="",
        description="Unique local withdrawal record ID generated by the office.",
    )
    permit_application_id: str = Field(
        default="", description="Application business ID whose version is withdrawn."
    )
    permit_application_version: int = Field(
        default=1,
        ge=1,
        description="Exact application version withdrawn; a withdrawal does not by itself withdraw later versions.",
    )
    effective_at: str = Field(
        default="", description="ISO 8601 UTC effective time of the withdrawal notice."
    )
    source: Literal["RECEIVED_APPLICATION_VERSION", "APPLICANT_NOTICE"] = Field(
        default="APPLICANT_NOTICE",
        description="RECEIVED_APPLICATION_VERSION or APPLICANT_NOTICE.",
    )
    reason_code: Literal["APPLICANT_WITHDRAWAL", "PROJECT_CANCELLED"] = Field(
        default="APPLICANT_WITHDRAWAL",
        description="APPLICANT_WITHDRAWAL or PROJECT_CANCELLED.",
    )
    evidence_ref: str = Field(
        default="",
        description="Applicant notice reference, or the application ID and version for received evidence.",
    )
    recorded_at: str = Field(
        default="", description="ISO 8601 UTC local recording time."
    )
    status: Literal["ACTIVE", "VOIDED"] = Field(
        default="ACTIVE",
        description="ACTIVE or VOIDED. Only ACTIVE withdrawals block approval and affect decision authorization.",
    )
    voided_at: Optional[str] = Field(
        default=None,
        description="ISO 8601 UTC time the local notice was voided; null while ACTIVE or for an immutable source-derived record.",
    )
    void_reason: Optional[
        Literal["LOCAL_RECORD_CORRECTION", "DUPLICATE_NOTICE"]
    ] = Field(
        default=None,
        description="LOCAL_RECORD_CORRECTION or DUPLICATE_NOTICE; null unless VOIDED.",
    )
    void_evidence_ref: Optional[str] = Field(
        default=None,
        description="Local correction evidence reference; null unless VOIDED.",
    )


class PermitDecisionVersion(BaseModel):
    """Locally issued Bend sign-permit decision bound to one exact application version."""

    permit_decision_id: str = Field(
        default="", description="Business decision ID for this application."
    )
    version: int = Field(
        default=1,
        ge=1,
        description="Integer version; the highest version for the decision ID is current.",
    )
    status: Literal["APPROVED", "DENIED", "REVISION_REQUIRED", "EXPIRED"] = Field(
        default="APPROVED",
        description="APPROVED, DENIED, REVISION_REQUIRED or EXPIRED; EXPIRED is terminal and authorizes nothing.",
    )
    permit_application_id: str = Field(
        default="", description="Application business ID this decision subject belongs to."
    )
    permit_application_version: int = Field(
        default=1,
        ge=1,
        description="The exact application version this decision binds; a decision never authorizes another version.",
    )
    site_id: str = Field(
        default="", description="Copied from the bound application version."
    )
    sign_package_id: str = Field(
        default="", description="Copied from the bound application version."
    )
    approved_width_mm: int = Field(
        default=0,
        description="Width copied from the bound application version; no caller override.",
    )
    approved_height_mm: int = Field(
        default=0,
        description="Height copied from the bound application version; no caller override.",
    )
    approved_electrical_load_watts: int = Field(
        default=0,
        description="Electrical load copied from the bound application version; no caller override.",
    )
    conditions: List[str] = Field(
        default_factory=list,
        description="Uppercase condition codes from the local catalog; empty unless APPROVED.",
    )
    denial_reason: Optional[str] = Field(
        default=None,
        description="Local denial reason code for DENIED; null when there is no denial.",
    )
    valid_through: str = Field(
        default="",
        description="YYYY-MM-DD inclusive validity end evaluated in America/Los_Angeles.",
    )
    decided_at: str = Field(
        default="",
        description="ISO 8601 UTC decision event time; cannot be before the application submitted_at or after current_time.",
    )
    supersedes_version: Optional[int] = Field(
        default=None,
        ge=1,
        description="Immediately prior decision version, or null for version 1.",
    )


class SiteReviewReference(BaseModel):
    """Local site, jurisdiction and sign-district mapping used to review SITE-MD-14."""

    site_id: str = Field(default=SITE_ID, description="SITE-MD-14.")
    address: str = Field(
        default=SITE_ADDRESS, description="850 NW Mill Street, Bend, OR 97701."
    )
    jurisdiction_id: str = Field(
        default=JURISDICTION_ID, description="JUR-BEND-SIGN."
    )
    zoning_district_on_application: str = Field(
        default="MU-DT",
        description="MU-DT as received on the opening application; preserved but not translated into a Bend sign district.",
    )
    sign_district: Literal["SD1", "SD2", "SD3", "SD4", "SD5", "SD6"] = Field(
        default=SIGN_DISTRICT,
        description="SD3; local simulator assignment for the mixed-use Mill District store.",
    )
    sign_district_name: str = Field(
        default=SIGN_DISTRICT_NAME,
        description="Downtown business district and mixed-use areas.",
    )
    primary_facade_width_ft: float = Field(
        default=PRIMARY_FACADE_WIDTH_FT,
        ge=0.0,
        description="60.0 lineal feet; simulator reference value.",
    )
    sign_area_allowance_sqft: float = Field(
        default=SIGN_AREA_ALLOWANCE_SQFT,
        ge=0.0,
        description="90.0 square feet; explicit simulator allowance so the 8400 by 900 mm package is feasible.",
    )
    sign_area_method: str = Field(
        default=SIGN_AREA_METHOD,
        description="SIMULATOR_BOUNDING_BOX_WIDTH_MM_X_HEIGHT_MM; 1 square foot equals 92903.04 square millimeters.",
    )
    time_zone: str = Field(
        default=TIME_ZONE_NAME,
        description="America/Los_Angeles; used for valid_through date boundaries.",
    )
    source_label: str = Field(
        default="SIMULATOR_REFERENCE",
        description="SIMULATOR_REFERENCE; not a verified Bend Table 2 value.",
    )


class SignDistrictStandard(BaseModel):
    """Local SD3 standards row checked by review."""

    sign_district: str = Field(default=SIGN_DISTRICT, description="SD3.")
    name: str = Field(
        default=SIGN_DISTRICT_NAME,
        description="Downtown business district and mixed-use areas.",
    )
    area_allowance_sqft_per_facade_ft: float = Field(
        default=AREA_ALLOWANCE_SQFT_PER_FACADE_FT,
        ge=0.0,
        description="1.5 square feet of building-sign area per lineal foot of primary facade, from proposed BC 9.50.090.",
    )
    individual_sign_max_sqft: float = Field(
        default=INDIVIDUAL_SIGN_MAX_SQFT,
        ge=0.0,
        description="85.0 square feet; simulator-local individual cap chosen to leave the opening 81.375 square foot package feasible.",
    )
    illumination_permitted: bool = Field(
        default=True,
        description="true for SD3; internally illuminated signs are not prohibited at this site.",
    )
    allowed_sign_types: List[str] = Field(
        default_factory=lambda: list(ALLOWED_SIGN_TYPES),
        description="ILLUMINATED_CHANNEL_LETTER, WALL, MONUMENT.",
    )
    source_label: str = Field(
        default=STANDARD_SOURCE_LABEL,
        description="SIMULATOR_REFERENCE; 1.5 square feet per facade foot is from proposed BC 9.50.090, while the individual cap and site allowance are simulator-local.",
    )


def _seed_permit_applications() -> Dict[str, PermitApplicationVersion]:
    opening = PermitApplicationVersion(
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
    return {_app_key(opening.permit_application_id, opening.version): opening}


def _seed_site_references() -> Dict[str, SiteReviewReference]:
    site = SiteReviewReference()
    return {site.site_id: site}


def _seed_sign_district_standards() -> Dict[str, SignDistrictStandard]:
    standard = SignDistrictStandard()
    return {standard.sign_district: standard}


class BendSignPermitOfficeState(BaseModel):
    """Complete permit-office state."""

    current_time: str = Field(
        default="2026-04-06T16:00:00+00:00",
        description="Runtime-owned ISO 8601 UTC clock; 2026-04-06T16:00:00+00:00 at opening (09:00 PDT).",
    )
    permit_applications: Dict[str, PermitApplicationVersion] = Field(
        default_factory=_seed_permit_applications,
        description="Received application versions keyed by application ID and version.",
    )
    application_withdrawals: Dict[str, ApplicationWithdrawal] = Field(
        default_factory=dict,
        description="Withdrawal records keyed by withdrawal ID.",
    )
    permit_decisions: Dict[str, PermitDecisionVersion] = Field(
        default_factory=dict,
        description="Issued decision versions keyed by decision ID and version.",
    )
    site_review_references: Dict[str, SiteReviewReference] = Field(
        default_factory=_seed_site_references,
        description="Read-only site and jurisdiction reference keyed by site ID.",
    )
    sign_district_standards: Dict[str, SignDistrictStandard] = Field(
        default_factory=_seed_sign_district_standards,
        description="Read-only sign-district standards keyed by sign district.",
    )
    condition_codes: List[str] = Field(
        default_factory=lambda: list(CONDITION_CODES),
        description="Read-only local condition-code catalog for APPROVED decisions.",
    )
    denial_reasons: List[str] = Field(
        default_factory=lambda: list(DENIAL_REASONS),
        description="Read-only local denial-reason catalog for DENIED decisions.",
    )


# ---------------------------------------------------------------------------
# Authoring policy and domain validation hook
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/permit_applications",
        "/application_withdrawals",
        "/permit_decisions",
    ],
    "advance": [
        "/permit_applications",
        "/application_withdrawals",
    ],
    "protected": [
        "/current_time",
        "/site_review_references",
        "/sign_district_standards",
        "/condition_codes",
        "/denial_reasons",
        "/permit_applications/*/permit_application_id",
        "/permit_applications/*/version",
        "/permit_decisions/*/permit_decision_id",
        "/permit_decisions/*/version",
        "/application_withdrawals/*/withdrawal_id",
    ],
    "collections": {},
}


def _rows(value):
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError("state collections must be dictionaries keyed by record ID")
    rows = {}
    for key, row in value.items():
        if isinstance(row, dict):
            rows[key] = dict(row)
        elif hasattr(row, "model_dump"):
            rows[key] = row.model_dump()
        else:
            raise ValueError(f"record {key} is not a JSON object")
    return rows


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authored states that break the permit office's record invariants."""
    if not isinstance(before, dict) or not isinstance(after, dict):
        raise ValueError("validate_authoring expects state dictionaries")

    apps = _rows(after.get("permit_applications"))
    decisions = _rows(after.get("permit_decisions"))
    withdrawals = _rows(after.get("application_withdrawals"))

    if mode == "advance":
        for key, row in _rows(before.get("permit_applications")).items():
            if apps.get(key) != row:
                raise ValueError(
                    f"received permit application {key} is immutable: import a later version "
                    f"instead of editing the stored one"
                )
        for key, row in _rows(before.get("permit_decisions")).items():
            if decisions.get(key) != row:
                raise ValueError(
                    f"permit decision {key} is immutable: issue a later version instead of "
                    f"editing the stored one"
                )
        for key in _rows(before.get("application_withdrawals")):
            if key not in withdrawals:
                raise ValueError(
                    f"withdrawal record {key} cannot be deleted; void it with a retained record"
                )

    by_application = {}
    for key, row in apps.items():
        app_id = row.get("permit_application_id")
        version = row.get("version")
        expected_key = _app_key(app_id, version)
        if key != expected_key:
            raise ValueError(
                f"permit application row {key} must be keyed as {expected_key}"
            )
        if row.get("site_id") != SITE_ID or row.get("sign_package_id") != PACKAGE_ID:
            raise ValueError(
                f"permit application {key} is out of scope: site_id must be {SITE_ID} and "
                f"sign_package_id must be {PACKAGE_ID}"
            )
        if row.get("status") not in APPLICATION_STATUSES:
            raise ValueError(
                f"permit application {key} status must be SUBMITTED or WITHDRAWN; "
                f"received {row.get('status')!r}"
            )
        supersedes = row.get("supersedes_version")
        if version == 1 and supersedes is not None:
            raise ValueError(
                f"permit application {key} is version 1 so supersedes_version must be null, "
                f"not {supersedes!r}"
            )
        if version > 1 and supersedes != version - 1:
            raise ValueError(
                f"permit application {key} must set supersedes_version to {version - 1}, "
                f"not {supersedes!r}"
            )
        if _parse_date_field_soft(row.get("submitted_at")) is False:
            raise ValueError(
                f"permit application {key} field submitted_at must be an ISO 8601 UTC "
                f"timestamp; received {row.get('submitted_at')!r}"
            )
        by_application.setdefault(app_id, {})[version] = key

    for app_id, versions in by_application.items():
        if sorted(versions) != list(range(1, max(versions) + 1)):
            raise ValueError(
                f"permit application {app_id} versions must run contiguously from 1; "
                f"found {sorted(versions)}"
            )

    decision_id_by_application = {}
    by_decision = {}
    for key, row in decisions.items():
        decision_id = row.get("permit_decision_id")
        version = row.get("version")
        expected_key = _decision_key(decision_id, version)
        if key != expected_key:
            raise ValueError(
                f"permit decision row {key} must be keyed as {expected_key}"
            )
        if row.get("status") not in DECISION_STATUSES:
            raise ValueError(
                f"permit decision {key} status must be one of "
                f"{', '.join(DECISION_STATUSES)}; received {row.get('status')!r}"
            )
        supersedes = row.get("supersedes_version")
        if version == 1 and supersedes is not None:
            raise ValueError(
                f"permit decision {key} is version 1 so supersedes_version must be null, "
                f"not {supersedes!r}"
            )
        if version > 1 and supersedes != version - 1:
            raise ValueError(
                f"permit decision {key} must set supersedes_version to {version - 1}, "
                f"not {supersedes!r}"
            )
        app_id = row.get("permit_application_id")
        app_version = row.get("permit_application_version")
        bound = apps.get(_app_key(app_id, app_version))
        if bound is None:
            raise ValueError(
                f"permit decision {key} binds permit application {app_id} version "
                f"{app_version}, which is not in the record"
            )
        pairs = (
            ("site_id", "site_id"),
            ("sign_package_id", "sign_package_id"),
            ("approved_width_mm", "width_mm"),
            ("approved_height_mm", "height_mm"),
            ("approved_electrical_load_watts", "electrical_load_watts"),
        )
        for field, source_field in pairs:
            if row.get(field) != bound.get(source_field):
                raise ValueError(
                    f"permit decision {key} field {field} must equal {source_field}="
                    f"{bound.get(source_field)!r} from {app_id} version {app_version}; "
                    f"received {row.get(field)!r}"
                )
        existing_id = decision_id_by_application.setdefault(app_id, decision_id)
        if existing_id != decision_id:
            raise ValueError(
                f"permit application {app_id} already has decision ID {existing_id}; a "
                f"second decision ID {decision_id} is not allowed"
            )
        by_decision.setdefault(decision_id, {})[version] = row

    for decision_id, versions in by_decision.items():
        if sorted(versions) != list(range(1, max(versions) + 1)):
            raise ValueError(
                f"permit decision {decision_id} versions must run contiguously from 1; "
                f"found {sorted(versions)}"
            )
        ordered = [versions[version] for version in sorted(versions)]
        for row in ordered[:-1]:
            if row.get("status") == "EXPIRED":
                raise ValueError(
                    f"permit decision {decision_id} version {row.get('version')} is EXPIRED "
                    f"and terminal; no later version may be issued"
                )

    active_pairs = {}
    for key, row in withdrawals.items():
        withdrawal_id = row.get("withdrawal_id")
        if key != withdrawal_id:
            raise ValueError(
                f"withdrawal row {key} must be keyed by its withdrawal_id {withdrawal_id}"
            )
        if row.get("status") not in WITHDRAWAL_STATUSES:
            raise ValueError(
                f"withdrawal {key} status must be ACTIVE or VOIDED; received "
                f"{row.get('status')!r}"
            )
        if row.get("source") not in WITHDRAWAL_SOURCES:
            raise ValueError(
                f"withdrawal {key} source must be RECEIVED_APPLICATION_VERSION or "
                f"APPLICANT_NOTICE; received {row.get('source')!r}"
            )
        if row.get("reason_code") not in WITHDRAWAL_REASON_CODES:
            raise ValueError(
                f"withdrawal {key} reason_code must be APPLICANT_WITHDRAWAL or "
                f"PROJECT_CANCELLED; received {row.get('reason_code')!r}"
            )
        app_id = row.get("permit_application_id")
        app_version = row.get("permit_application_version")
        bound = apps.get(_app_key(app_id, app_version))
        if bound is None:
            raise ValueError(
                f"withdrawal {key} names permit application {app_id} version {app_version}, "
                f"which is not in the record"
            )
        if row.get("source") == "RECEIVED_APPLICATION_VERSION":
            if bound.get("status") != "WITHDRAWN":
                raise ValueError(
                    f"withdrawal {key} is derived from a received WITHDRAWN version but "
                    f"{app_id} version {app_version} has status {bound.get('status')!r}"
                )
            if row.get("status") != "ACTIVE" or row.get("voided_at") is not None:
                raise ValueError(
                    f"withdrawal {key} is derived from a received WITHDRAWN version and must "
                    f"stay ACTIVE with voided_at null"
                )
        if row.get("status") == "VOIDED":
            if row.get("source") != "APPLICANT_NOTICE":
                raise ValueError(
                    f"withdrawal {key} is source-derived and cannot be voided locally"
                )
            if not row.get("voided_at"):
                raise ValueError(
                    f"withdrawal {key} is VOIDED so voided_at must be set"
                )
        else:
            pair = (app_id, app_version)
            if pair in active_pairs:
                raise ValueError(
                    f"{app_id} version {app_version} already has ACTIVE withdrawal "
                    f"{active_pairs[pair]}; a second ACTIVE withdrawal {key} is not allowed"
                )
            active_pairs[pair] = key


def _parse_date_field_soft(value):
    """Return True for a parseable instant, False when the value is not one."""
    try:
        _parse_instant(value)
        return True
    except ValueError:
        return False


# ---------------------------------------------------------------------------
# Wire serializers
# ---------------------------------------------------------------------------


def _application_wire(app: PermitApplicationVersion) -> dict:
    return {
        "permit_application_id": app.permit_application_id,
        "version": app.version,
        "status": app.status,
        "sign_order_id": app.sign_order_id,
        "sign_order_version": app.sign_order_version,
        "site_id": app.site_id,
        "sign_package_id": app.sign_package_id,
        "sign_type": app.sign_type,
        "width_mm": app.width_mm,
        "height_mm": app.height_mm,
        "depth_mm": app.depth_mm,
        "electrical_load_watts": app.electrical_load_watts,
        "mounting": app.mounting,
        "zoning_district": app.zoning_district,
        "submitted_at": app.submitted_at,
        "supersedes_version": app.supersedes_version,
    }


def _decision_wire(decision: PermitDecisionVersion) -> dict:
    return {
        "permit_decision_id": decision.permit_decision_id,
        "version": decision.version,
        "status": decision.status,
        "permit_application_id": decision.permit_application_id,
        "permit_application_version": decision.permit_application_version,
        "site_id": decision.site_id,
        "sign_package_id": decision.sign_package_id,
        "approved_width_mm": decision.approved_width_mm,
        "approved_height_mm": decision.approved_height_mm,
        "approved_electrical_load_watts": decision.approved_electrical_load_watts,
        "conditions": list(decision.conditions),
        "denial_reason": decision.denial_reason,
        "valid_through": decision.valid_through,
        "decided_at": decision.decided_at,
        "supersedes_version": decision.supersedes_version,
    }


def _withdrawal_wire(withdrawal: ApplicationWithdrawal) -> dict:
    return {
        "withdrawal_id": withdrawal.withdrawal_id,
        "permit_application_id": withdrawal.permit_application_id,
        "permit_application_version": withdrawal.permit_application_version,
        "effective_at": withdrawal.effective_at,
        "source": withdrawal.source,
        "reason_code": withdrawal.reason_code,
        "evidence_ref": withdrawal.evidence_ref,
        "recorded_at": withdrawal.recorded_at,
        "status": withdrawal.status,
        "voided_at": withdrawal.voided_at,
        "void_reason": withdrawal.void_reason,
        "void_evidence_ref": withdrawal.void_evidence_ref,
    }


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class BendSignPermitOffice:
    """City of Bend sign-permit review desk for the 2026 Mill District build-out."""

    def __init__(self, config: dict):
        self.config = BendSignPermitOfficeState(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> datetime:
        try:
            return _parse_instant(self.config.current_time)
        except ValueError as exc:
            raise _Refusal(
                "INVALID_CLOCK",
                f"current_time {self.config.current_time!r} is not a valid ISO 8601 UTC "
                f"instant: {exc}",
                "current_time",
            )

    def _now_text(self) -> str:
        return _format_instant(self._now())

    def _current_local_date(self) -> date:
        return _pacific_date(self._now())

    def _versions_of(self, permit_application_id: str) -> List[PermitApplicationVersion]:
        return sorted(
            [
                app
                for app in self.config.permit_applications.values()
                if app.permit_application_id == permit_application_id
            ],
            key=lambda app: app.version,
        )

    def _current_version(self, permit_application_id: str) -> int:
        versions = self._versions_of(permit_application_id)
        return versions[-1].version if versions else 0

    def _get_application(self, permit_application_id: str, version: int):
        app = self.config.permit_applications.get(
            _app_key(permit_application_id, version)
        )
        if app is not None:
            return app
        for candidate in self.config.permit_applications.values():
            if (
                candidate.permit_application_id == permit_application_id
                and candidate.version == version
            ):
                return candidate
        return None

    def _decision_versions(self, permit_decision_id: str) -> List[PermitDecisionVersion]:
        return sorted(
            [
                decision
                for decision in self.config.permit_decisions.values()
                if decision.permit_decision_id == permit_decision_id
            ],
            key=lambda decision: decision.version,
        )

    def _active_withdrawal(self, permit_application_id: str, version: int):
        ordered = sorted(
            self.config.application_withdrawals.values(),
            key=lambda withdrawal: (withdrawal.recorded_at, withdrawal.withdrawal_id),
        )
        for withdrawal in ordered:
            if (
                withdrawal.permit_application_id == permit_application_id
                and withdrawal.permit_application_version == version
                and withdrawal.status == "ACTIVE"
            ):
                return withdrawal
        return None

    def _withdrawal_recorded(self, permit_application_id: str, version: int) -> bool:
        app = self._get_application(permit_application_id, version)
        if app is not None and app.status == "WITHDRAWN":
            return True
        return self._active_withdrawal(permit_application_id, version) is not None

    def _site(self) -> SiteReviewReference:
        site = self.config.site_review_references.get(SITE_ID)
        if site is None:
            raise _Refusal(
                "SITE_REFERENCE_MISSING",
                f"The local site review reference for {SITE_ID} is missing.",
                "site_id",
            )
        return site

    def _standard(self, sign_district: str) -> SignDistrictStandard:
        standard = self.config.sign_district_standards.get(sign_district)
        if standard is None:
            raise _Refusal(
                "SIGN_DISTRICT_STANDARD_MISSING",
                f"No local standards row is configured for sign district {sign_district}.",
                "sign_district",
            )
        return standard

    def _install(self, candidate: dict) -> None:
        try:
            self.config = BendSignPermitOfficeState(**candidate)
        except Exception as exc:  # pragma: no cover - defensive
            raise _Refusal(
                "STATE_VALIDATION_FAILED",
                f"The resulting records would be invalid: {exc}",
            )

    def _next_withdrawal_id(self, permit_application_id: str, version: int) -> str:
        taken = set(self.config.application_withdrawals.keys())
        taken.update(
            withdrawal.withdrawal_id
            for withdrawal in self.config.application_withdrawals.values()
        )
        counter = 1
        while True:
            candidate = f"AW-{permit_application_id}-V{version}-{counter}"
            if candidate not in taken:
                return candidate
            counter += 1

    @staticmethod
    def _sign_area_sqft(width_mm: int, height_mm: int) -> Decimal:
        return Decimal(int(width_mm)) * Decimal(int(height_mm)) / _MM2_PER_SQFT

    @staticmethod
    def _area_within(width_mm: int, height_mm: int, limit_sqft: float) -> bool:
        # Exact comparison: width*height/92903.04 <= limit  <=>  width*height*100 <= limit*9290304
        area_hundredths = Decimal(int(width_mm)) * Decimal(int(height_mm)) * Decimal(100)
        limit_hundredths = Decimal(str(limit_sqft)) * Decimal(_MM2_PER_SQFT_HUNDREDTHS)
        return area_hundredths <= limit_hundredths

    @staticmethod
    def _area_text(area: Decimal) -> str:
        return str(area.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP))

    def _review_checks(self, app: PermitApplicationVersion) -> List[dict]:
        site = self._site()
        standard = self._standard(site.sign_district)
        current_version = self._current_version(app.permit_application_id)
        is_current = app.version == current_version
        checks: List[dict] = []

        if is_current:
            current_detail = f"version {app.version} is current"
        else:
            current_detail = (
                f"version {current_version} is current; version {app.version} has been "
                f"superseded"
            )
        checks.append(
            {
                "code": "APPLICATION_VERSION_CURRENT",
                "passed": is_current,
                "detail": current_detail,
            }
        )

        active = self._active_withdrawal(app.permit_application_id, app.version)
        if app.status == "WITHDRAWN":
            withdrawal_detail = f"application version {app.version} status is WITHDRAWN"
        elif active is not None:
            withdrawal_detail = f"ACTIVE withdrawal {active.withdrawal_id} is recorded"
        else:
            withdrawal_detail = "no ACTIVE withdrawal recorded"
        checks.append(
            {
                "code": "NOT_WITHDRAWN",
                "passed": active is None and app.status != "WITHDRAWN",
                "detail": withdrawal_detail,
            }
        )

        missing = []
        if not app.sign_order_id:
            missing.append("sign_order_id")
        if not app.sign_type:
            missing.append("sign_type")
        if not app.mounting:
            missing.append("mounting")
        if not app.zoning_district:
            missing.append("zoning_district")
        if app.sign_order_version <= 0:
            missing.append("sign_order_version")
        if app.width_mm <= 0:
            missing.append("width_mm")
        if app.height_mm <= 0:
            missing.append("height_mm")
        if app.depth_mm < 0:
            missing.append("depth_mm")
        if app.electrical_load_watts < 0:
            missing.append("electrical_load_watts")
        checks.append(
            {
                "code": "COMPLETENESS",
                "passed": not missing,
                "detail": (
                    "all required application values present"
                    if not missing
                    else "missing or invalid: " + ", ".join(missing)
                ),
            }
        )

        try:
            submitted_ok = _parse_instant(app.submitted_at) <= self._now()
        except ValueError:
            submitted_ok = False
        checks.append(
            {
                "code": "SUBMITTED_AT_NOT_FUTURE",
                "passed": submitted_ok,
                "detail": (
                    f"{app.submitted_at} is not after {self.config.current_time}"
                    if submitted_ok
                    else f"{app.submitted_at} is after current_time {self.config.current_time}"
                ),
            }
        )

        type_ok = app.sign_type in standard.allowed_sign_types
        checks.append(
            {
                "code": "SIGN_TYPE_ALLOWED",
                "passed": type_ok,
                "detail": (
                    f"{app.sign_type} is allowed in {standard.sign_district}"
                    if type_ok
                    else f"{app.sign_type} is not allowed in {standard.sign_district}; "
                    f"allowed: " + ", ".join(standard.allowed_sign_types)
                ),
            }
        )

        illuminated = "ILLUMINATED" in (app.sign_type or "").upper()
        illumination_ok = (not illuminated) or standard.illumination_permitted
        checks.append(
            {
                "code": "ILLUMINATION_ALLOWED",
                "passed": illumination_ok,
                "detail": (
                    f"illumination is permitted in {standard.sign_district}"
                    if illumination_ok
                    else f"internally illuminated signs are prohibited in "
                    f"{standard.sign_district}"
                ),
            }
        )

        area_text = self._area_text(self._sign_area_sqft(app.width_mm, app.height_mm))
        district_ok = self._area_within(
            app.width_mm, app.height_mm, site.sign_area_allowance_sqft
        )
        checks.append(
            {
                "code": "DISTRICT_SIGN_AREA",
                "passed": district_ok,
                "detail": (
                    f"{area_text} square feet is within {site.sign_area_allowance_sqft} "
                    f"square feet"
                    if district_ok
                    else f"{area_text} square feet exceeds the site allowance of "
                    f"{site.sign_area_allowance_sqft} square feet"
                ),
            }
        )

        individual_ok = self._area_within(
            app.width_mm, app.height_mm, standard.individual_sign_max_sqft
        )
        checks.append(
            {
                "code": "INDIVIDUAL_SIGN_MAX",
                "passed": individual_ok,
                "detail": (
                    f"{area_text} square feet is within "
                    f"{standard.individual_sign_max_sqft} square feet"
                    if individual_ok
                    else f"{area_text} square feet exceeds the individual sign maximum of "
                    f"{standard.individual_sign_max_sqft} square feet"
                ),
            }
        )

        return checks

    def _checked(self, value, allowed, code, field, label):
        text = _require_str(value, field)
        if text not in allowed:
            raise _Refusal(
                code,
                f"{field} must be one of {', '.join(allowed)}; received {text!r}.",
                field,
            )
        return text

    def _condition_codes_param(self, conditions) -> List[str]:
        if not isinstance(conditions, list):
            raise _Refusal(
                "INVALID_ARGUMENT",
                "conditions must be a JSON array of condition codes.",
                "conditions",
            )
        selected: List[str] = []
        for item in conditions:
            if not isinstance(item, str):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "conditions must contain only strings.",
                    "conditions",
                )
            if item not in self.config.condition_codes:
                raise _Refusal(
                    "INVALID_CONDITION",
                    f"conditions may only contain "
                    f"{', '.join(self.config.condition_codes)}; received {item!r}.",
                    "conditions",
                )
            if item in selected:
                raise _Refusal(
                    "INVALID_CONDITION",
                    f"condition {item} is listed more than once.",
                    "conditions",
                )
            selected.append(item)
        return selected

    def _decided_at_param(self, decided_at, app=None) -> datetime:
        if decided_at is None:
            moment = self._now()
        else:
            text = _require_str(decided_at, "decided_at")
            try:
                moment = _parse_instant(text)
            except ValueError as exc:
                raise _Refusal(
                    "INVALID_DECIDED_AT",
                    f"decided_at must be an ISO 8601 timestamp with a UTC offset; "
                    f"received {text!r} ({exc}).",
                    "decided_at",
                )
        now = self._now()
        if moment > now:
            raise _Refusal(
                "INVALID_DECIDED_AT",
                f"decided_at {_format_instant(moment)} is after current_time "
                f"{self.config.current_time}.",
                "decided_at",
            )
        if app is not None:
            try:
                submitted = _parse_instant(app.submitted_at)
            except ValueError:
                submitted = None
            if submitted is not None and moment < submitted:
                raise _Refusal(
                    "INVALID_DECIDED_AT",
                    f"decided_at {_format_instant(moment)} is before the application "
                    f"submitted_at {app.submitted_at}.",
                    "decided_at",
                )
        return moment

    # -- write tools --------------------------------------------------------

    @tool
    def import_permit_application(
        self,
        permit_application_id: str,
        version: int,
        status: Literal["SUBMITTED", "WITHDRAWN"],
        sign_order_id: str,
        sign_order_version: int,
        site_id: str,
        sign_package_id: str,
        sign_type: str,
        width_mm: int,
        height_mm: int,
        depth_mm: int,
        electrical_load_watts: int,
        mounting: str,
        zoning_district: str,
        submitted_at: str,
        supersedes_version: Optional[int],
    ) -> dict:
        """Import one versioned sign-permit application from Summit Sign Works.

        Args:
            permit_application_id: Application business ID from the peer wire.
            version: Application version; 1 for the first record, then current_max+1.
            status: SUBMITTED, or WITHDRAWN for a terminal withdrawal version.
            sign_order_id: Summit Sign Works sign-order ID copied from the wire.
            sign_order_version: Sign-order version copied from the wire.
            site_id: Must be SITE-MD-14; any other site is refused.
            sign_package_id: Must be PKG-MD14-STOREFRONT; any other package is refused.
            sign_type: Uppercase sign type; stored verbatim for the sign-district check.
            width_mm: Integer millimeters; non-positive values are stored and fail review.
            height_mm: Integer millimeters; non-positive values are stored and fail review.
            depth_mm: Integer millimeters; negative values are stored and fail review.
            electrical_load_watts: Integer watts; negative values are stored and fail review.
            mounting: Uppercase mounting code; empty values fail review.
            zoning_district: Peer zoning attribute preserved verbatim, not translated.
            submitted_at: ISO 8601 UTC submission timestamp.
            supersedes_version: Immediately prior version, or null for version 1.

        Returns:
            The stored application wire object with all sixteen imported values. A refusal
            returns success=false with an error code such as DUPLICATE_IMPORT,
            VERSION_CONFLICT, SITE_NOT_IN_SCOPE or INVALID_VERSION_CHAIN and writes nothing.
        """
        try:
            app_id = _require_id(permit_application_id, "permit_application_id")
            app_version = _require_int(version, "version", minimum=1)
            app_status = self._checked(
                status, APPLICATION_STATUSES, "INVALID_STATUS", "status", "status"
            )
            order_id = _require_str(sign_order_id, "sign_order_id")
            order_version = _require_int(sign_order_version, "sign_order_version")
            received_site = _require_str(site_id, "site_id")
            received_package = _require_str(sign_package_id, "sign_package_id")
            received_type = _require_str(sign_type, "sign_type")
            width = _require_int(width_mm, "width_mm")
            height = _require_int(height_mm, "height_mm")
            depth = _require_int(depth_mm, "depth_mm")
            load = _require_int(electrical_load_watts, "electrical_load_watts")
            received_mounting = _require_str(mounting, "mounting")
            received_zoning = _require_str(zoning_district, "zoning_district")
            submitted = _normalize_instant(submitted_at, "submitted_at")
            if supersedes_version is None:
                supersedes = None
            else:
                supersedes = _require_int(
                    supersedes_version, "supersedes_version", minimum=1
                )

            if received_site != SITE_ID:
                raise _Refusal(
                    "SITE_NOT_IN_SCOPE",
                    f"Only {SITE_ID} is in scope for this permit office; received "
                    f"{received_site!r}.",
                    "site_id",
                )
            if received_package != PACKAGE_ID:
                raise _Refusal(
                    "PACKAGE_NOT_IN_SCOPE",
                    f"Only {PACKAGE_ID} is in scope for this permit office; received "
                    f"{received_package!r}.",
                    "sign_package_id",
                )

            record = PermitApplicationVersion(
                permit_application_id=app_id,
                version=app_version,
                status=app_status,
                sign_order_id=order_id,
                sign_order_version=order_version,
                site_id=received_site,
                sign_package_id=received_package,
                sign_type=received_type,
                width_mm=width,
                height_mm=height,
                depth_mm=depth,
                electrical_load_watts=load,
                mounting=received_mounting,
                zoning_district=received_zoning,
                submitted_at=submitted,
                supersedes_version=supersedes,
            )
            key = _app_key(app_id, app_version)
            existing = self._get_application(app_id, app_version)
            if existing is not None:
                if existing.model_dump() == record.model_dump():
                    raise _Refusal(
                        "DUPLICATE_IMPORT",
                        f"Permit application {app_id} version {app_version} already exists "
                        f"with identical values.",
                        "version",
                    )
                raise _Refusal(
                    "VERSION_CONFLICT",
                    f"Permit application {app_id} version {app_version} already exists with "
                    f"different values; received versions are immutable, so the producer must "
                    f"send version {app_version + 1}.",
                    "version",
                )

            current = self._current_version(app_id)
            if app_version == 1:
                if supersedes is not None:
                    raise _Refusal(
                        "INVALID_VERSION_CHAIN",
                        f"Version 1 of {app_id} must have supersedes_version null; received "
                        f"{supersedes}.",
                        "supersedes_version",
                    )
                if current != 0:
                    raise _Refusal(
                        "INVALID_VERSION_CHAIN",
                        f"Application {app_id} already has version {current}; the next "
                        f"accepted version is {current + 1}.",
                        "version",
                    )
            else:
                if current == 0:
                    raise _Refusal(
                        "INVALID_VERSION_CHAIN",
                        f"Application {app_id} has no received version yet; the first "
                        f"version must be 1.",
                        "version",
                    )
                if app_version != current + 1:
                    raise _Refusal(
                        "INVALID_VERSION_CHAIN",
                        f"Application {app_id} is at version {current}; the next accepted "
                        f"version is {current + 1}, received {app_version}.",
                        "version",
                    )
                if supersedes != current:
                    raise _Refusal(
                        "INVALID_VERSION_CHAIN",
                        f"Version {app_version} of {app_id} must set supersedes_version to "
                        f"{current}; received {supersedes}.",
                        "supersedes_version",
                    )

            candidate = self.config.model_dump()
            candidate["permit_applications"][key] = record.model_dump()

            if app_status == "WITHDRAWN" and self._active_withdrawal(
                app_id, app_version
            ) is None:
                withdrawal = ApplicationWithdrawal(
                    withdrawal_id=self._next_withdrawal_id(app_id, app_version),
                    permit_application_id=app_id,
                    permit_application_version=app_version,
                    effective_at=submitted,
                    source="RECEIVED_APPLICATION_VERSION",
                    reason_code="APPLICANT_WITHDRAWAL",
                    evidence_ref=f"{app_id}@v{app_version}",
                    recorded_at=self._now_text(),
                    status="ACTIVE",
                    voided_at=None,
                    void_reason=None,
                    void_evidence_ref=None,
                )
                candidate["application_withdrawals"][
                    withdrawal.withdrawal_id
                ] = withdrawal.model_dump()

            self._install(candidate)
            stored = self._get_application(app_id, app_version)
            return _application_wire(stored if stored is not None else record)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def record_application_withdrawal(
        self,
        permit_application_id: str,
        permit_application_version: int,
        effective_at: str,
        reason_code: Literal["APPLICANT_WITHDRAWAL", "PROJECT_CANCELLED"],
        evidence_ref: str,
    ) -> dict:
        """Record an applicant withdrawal notice against one received application version.

        Args:
            permit_application_id: Application business ID from list_permit_applications.
            permit_application_version: Exact application version being withdrawn.
            effective_at: ISO 8601 UTC notice time, at or after the application's
                submitted_at and at or before current_time.
            reason_code: APPLICANT_WITHDRAWAL or PROJECT_CANCELLED.
            evidence_ref: Applicant notice reference retained for readback; non-empty.

        Returns:
            The new ACTIVE withdrawal record with source APPLICANT_NOTICE. Decisions bound
            to that version stop authorizing work while it stays ACTIVE. A refusal returns
            success=false with an error code and leaves all state unchanged.
        """
        try:
            app_id = _require_id(permit_application_id, "permit_application_id")
            app_version = _require_int(
                permit_application_version, "permit_application_version", minimum=1
            )
            reason = self._checked(
                reason_code,
                WITHDRAWAL_REASON_CODES,
                "INVALID_REASON_CODE",
                "reason_code",
                "reason_code",
            )
            evidence = _require_str(evidence_ref, "evidence_ref")
            if not evidence:
                raise _Refusal(
                    "INVALID_EVIDENCE_REF",
                    "evidence_ref must be the non-empty applicant notice reference.",
                    "evidence_ref",
                )
            effective = _normalize_instant(effective_at, "effective_at")

            app = self._get_application(app_id, app_version)
            if app is None:
                raise _Refusal(
                    "APPLICATION_VERSION_NOT_FOUND",
                    f"No received permit application {app_id} version {app_version} exists.",
                    "permit_application_version",
                )
            if self._active_withdrawal(app_id, app_version) is not None:
                existing = self._active_withdrawal(app_id, app_version)
                raise _Refusal(
                    "APPLICATION_VERSION_ALREADY_WITHDRAWN",
                    f"An ACTIVE withdrawal {existing.withdrawal_id} already exists for "
                    f"{app_id} version {app_version}.",
                    "permit_application_version",
                )
            try:
                submitted = _parse_instant(app.submitted_at)
            except ValueError:
                submitted = None
            effective_instant = _parse_instant(effective)
            if submitted is not None and effective_instant < submitted:
                raise _Refusal(
                    "INVALID_EFFECTIVE_AT",
                    f"effective_at {effective} is before the application submitted_at "
                    f"{app.submitted_at}.",
                    "effective_at",
                )
            if effective_instant > self._now():
                raise _Refusal(
                    "INVALID_EFFECTIVE_AT",
                    f"effective_at {effective} is after current_time "
                    f"{self.config.current_time}.",
                    "effective_at",
                )

            withdrawal = ApplicationWithdrawal(
                withdrawal_id=self._next_withdrawal_id(app_id, app_version),
                permit_application_id=app_id,
                permit_application_version=app_version,
                effective_at=effective,
                source="APPLICANT_NOTICE",
                reason_code=reason,
                evidence_ref=evidence,
                recorded_at=self._now_text(),
                status="ACTIVE",
                voided_at=None,
                void_reason=None,
                void_evidence_ref=None,
            )
            candidate = self.config.model_dump()
            candidate["application_withdrawals"][
                withdrawal.withdrawal_id
            ] = withdrawal.model_dump()
            self._install(candidate)
            stored = self.config.application_withdrawals.get(withdrawal.withdrawal_id)
            return _withdrawal_wire(stored if stored is not None else withdrawal)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def void_application_withdrawal(
        self,
        withdrawal_id: str,
        void_reason: Literal["LOCAL_RECORD_CORRECTION", "DUPLICATE_NOTICE"],
        void_evidence_ref: str,
    ) -> dict:
        """Retire an erroneous locally recorded applicant withdrawal, keeping its evidence.

        Args:
            withdrawal_id: Withdrawal record ID from list_application_withdrawals.
            void_reason: LOCAL_RECORD_CORRECTION or DUPLICATE_NOTICE.
            void_evidence_ref: Non-empty local correction evidence reference.

        Returns:
            The retained withdrawal record with status VOIDED and its void fields set. The
            version is withdrawal-blocked again only if another ACTIVE withdrawal remains.
            Withdrawals derived from a received WITHDRAWN version are refused as immutable.
        """
        try:
            wid = _require_id(withdrawal_id, "withdrawal_id")
            reason = self._checked(
                void_reason,
                VOID_REASON_CODES,
                "INVALID_VOID_REASON",
                "void_reason",
                "void_reason",
            )
            evidence = _require_str(void_evidence_ref, "void_evidence_ref")
            if not evidence:
                raise _Refusal(
                    "INVALID_EVIDENCE_REF",
                    "void_evidence_ref must be the non-empty local correction reference.",
                    "void_evidence_ref",
                )

            withdrawal = self.config.application_withdrawals.get(wid)
            withdrawal_key = wid if withdrawal is not None else None
            if withdrawal is None:
                for key, candidate_row in self.config.application_withdrawals.items():
                    if candidate_row.withdrawal_id == wid:
                        withdrawal = candidate_row
                        withdrawal_key = key
                        break
            if withdrawal is None:
                raise _Refusal(
                    "WITHDRAWAL_NOT_FOUND",
                    f"No withdrawal record {wid} exists.",
                    "withdrawal_id",
                )
            if withdrawal.source == "RECEIVED_APPLICATION_VERSION":
                raise _Refusal(
                    "SOURCE_WITHDRAWAL_IMMUTABLE",
                    f"Withdrawal {wid} is derived from a received WITHDRAWN application "
                    f"version and cannot be voided locally.",
                    "withdrawal_id",
                )
            if withdrawal.status == "VOIDED":
                raise _Refusal(
                    "WITHDRAWAL_NOT_ACTIVE",
                    f"Withdrawal {wid} is already VOIDED at {withdrawal.voided_at}.",
                    "withdrawal_id",
                )

            updated = withdrawal.model_copy(
                update={
                    "status": "VOIDED",
                    "voided_at": self._now_text(),
                    "void_reason": reason,
                    "void_evidence_ref": evidence,
                }
            )
            candidate = self.config.model_dump()
            candidate["application_withdrawals"][withdrawal_key] = updated.model_dump()
            self._install(candidate)
            stored = self.config.application_withdrawals.get(withdrawal_key)
            return _withdrawal_wire(stored if stored is not None else updated)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def export_permit_decision(
        self,
        permit_decision_id: str,
        permit_application_id: str,
        permit_application_version: int,
        status: Literal["APPROVED", "DENIED", "REVISION_REQUIRED", "EXPIRED"],
        conditions: List[str],
        denial_reason: Optional[str],
        valid_through: str,
        decided_at: Optional[str] = None,
    ) -> dict:
        """Issue a versioned Bend sign-permit decision for one exact application version.

        Args:
            permit_decision_id: Decision business ID. New for the first decision on an
                application; the same ID is reused for every later version of it.
            permit_application_id: Application business ID from list_permit_applications.
            permit_application_version: Exact application version bound by this decision;
                must be the current version.
            status: APPROVED, DENIED, REVISION_REQUIRED or EXPIRED.
            conditions: Condition codes from get_site_review_reference.condition_codes;
                must be empty unless status is APPROVED.
            denial_reason: Null except for DENIED, where it must match a failed standard
                check using the codes from get_site_review_reference.denial_reasons.
            valid_through: YYYY-MM-DD inclusive validity end in America/Los_Angeles.
            decided_at: Optional ISO 8601 UTC decision time; defaults to current_time and
                may not precede the application submitted_at or exceed current_time.

        Returns:
            The stored decision wire object with all fifteen decision values. A refusal
            returns success=false with an error code such as APPROVAL_CHECKS_FAILED,
            APPLICATION_VERSION_NOT_CURRENT or DECISION_TERMINAL and writes nothing.
        """
        try:
            decision_id = _require_id(permit_decision_id, "permit_decision_id")
            app_id = _require_id(permit_application_id, "permit_application_id")
            app_version = _require_int(
                permit_application_version, "permit_application_version", minimum=1
            )
            decision_status = self._checked(
                status, DECISION_STATUSES, "INVALID_STATUS", "status", "status"
            )
            selected_conditions = self._condition_codes_param(conditions)
            if denial_reason is None:
                reason = None
            else:
                reason = _require_str(denial_reason, "denial_reason")
                if reason not in self.config.denial_reasons:
                    raise _Refusal(
                        "INVALID_DENIAL_REASON",
                        f"denial_reason must be one of "
                        f"{', '.join(self.config.denial_reasons)} or null; received "
                        f"{reason!r}.",
                        "denial_reason",
                    )
            valid_until = _parse_date_field(valid_through, "valid_through")

            app = self._get_application(app_id, app_version)
            if app is None:
                raise _Refusal(
                    "APPLICATION_VERSION_NOT_FOUND",
                    f"No received permit application {app_id} version {app_version} exists.",
                    "permit_application_version",
                )

            for other in self.config.permit_decisions.values():
                if (
                    other.permit_application_id == app_id
                    and other.permit_decision_id != decision_id
                ):
                    raise _Refusal(
                        "DECISION_ID_CONFLICT",
                        f"Application {app_id} is already decided under "
                        f"{other.permit_decision_id}; reuse that decision ID for corrections "
                        f"and replacements of {decision_id}.",
                        "permit_decision_id",
                    )

            existing_versions = self._decision_versions(decision_id)
            previous = existing_versions[-1] if existing_versions else None
            if previous is not None:
                if previous.permit_application_id != app_id:
                    raise _Refusal(
                        "DECISION_SUBJECT_MISMATCH",
                        f"Decision {decision_id} version {previous.version} decides "
                        f"{previous.permit_application_id}; a decision ID cannot be moved to "
                        f"{app_id}. Use a new permit_decision_id.",
                        "permit_application_id",
                    )
                if previous.status == "EXPIRED":
                    raise _Refusal(
                        "DECISION_TERMINAL",
                        f"Decision {decision_id} version {previous.version} is EXPIRED and "
                        f"terminal; no later version may be issued. A fresh decision requires "
                        f"a new permit application ID.",
                        "status",
                    )
                new_version = previous.version + 1
                supersedes = previous.version
            else:
                new_version = 1
                supersedes = None

            if decision_status == "EXPIRED":
                if previous is None:
                    raise _Refusal(
                        "EXPIRED_REQUIRES_APPROVED",
                        f"An EXPIRED decision supersedes a prior APPROVED version of the same "
                        f"permit_decision_id; decision {decision_id} has none.",
                        "status",
                    )
                if previous.status != "APPROVED":
                    raise _Refusal(
                        "EXPIRED_REQUIRES_APPROVED",
                        f"Decision {decision_id} version {previous.version} is "
                        f"{previous.status}; only a current APPROVED version can be expired.",
                        "status",
                    )
                if previous.permit_application_version != app_version:
                    raise _Refusal(
                        "APPLICATION_VERSION_MISMATCH",
                        f"EXPIRED must bind the same application version as the approved "
                        f"decision (version {previous.permit_application_version}).",
                        "permit_application_version",
                    )
                if self._current_version(app_id) != app_version:
                    raise _Refusal(
                        "APPLICATION_VERSION_NOT_CURRENT",
                        f"Application {app_id} version {app_version} is not current; version "
                        f"{self._current_version(app_id)} has superseded it.",
                        "permit_application_version",
                    )
                if selected_conditions:
                    raise _Refusal(
                        "CONDITIONS_NOT_ALLOWED",
                        "conditions must be empty for an EXPIRED decision.",
                        "conditions",
                    )
                if reason is not None:
                    raise _Refusal(
                        "DENIAL_REASON_NOT_ALLOWED",
                        "denial_reason must be null for an EXPIRED decision.",
                        "denial_reason",
                    )
                if valid_until.isoformat() != previous.valid_through:
                    raise _Refusal(
                        "VALID_THROUGH_MISMATCH",
                        f"An EXPIRED decision keeps the approved valid_through "
                        f"{previous.valid_through}; received {valid_until.isoformat()}.",
                        "valid_through",
                    )
                withdrawal = self._active_withdrawal(app_id, app_version)
                lapsed = self._current_local_date() > _parse_date_field(
                    previous.valid_through, "valid_through"
                )
                if not lapsed and withdrawal is None:
                    raise _Refusal(
                        "EXPIRATION_NOT_EFFECTIVE",
                        f"Decision {decision_id} valid_through {previous.valid_through} has not "
                        f"passed in {TIME_ZONE_NAME} and no ACTIVE withdrawal is recorded for "
                        f"{app_id} version {app_version}.",
                        "status",
                    )
                moment = self._decided_at_param(decided_at, app)
                try:
                    previous_moment = _parse_instant(previous.decided_at)
                except ValueError:
                    previous_moment = None
                if previous_moment is not None and moment < previous_moment:
                    raise _Refusal(
                        "INVALID_DECIDED_AT",
                        f"decided_at {_format_instant(moment)} is before the prior decision "
                        f"time {previous.decided_at}.",
                        "decided_at",
                    )
                if withdrawal is not None:
                    try:
                        withdrawal_moment = _parse_instant(withdrawal.effective_at)
                    except ValueError:
                        withdrawal_moment = None
                    if withdrawal_moment is not None and moment < withdrawal_moment:
                        raise _Refusal(
                            "INVALID_DECIDED_AT",
                            f"decided_at {_format_instant(moment)} is before the withdrawal "
                            f"effective time {withdrawal.effective_at}.",
                            "decided_at",
                        )
            else:
                current_version = self._current_version(app_id)
                if current_version != app_version:
                    raise _Refusal(
                        "APPLICATION_VERSION_NOT_CURRENT",
                        f"Application {app_id} version {app_version} is not current; version "
                        f"{current_version} has superseded it, so a decision on version "
                        f"{app_version} would not authorize work.",
                        "permit_application_version",
                    )
                if app.status != "SUBMITTED":
                    raise _Refusal(
                        "APPLICATION_WITHDRAWN",
                        f"Application {app_id} version {app_version} status is {app.status}; "
                        f"a withdrawn version cannot be decided.",
                        "permit_application_version",
                    )
                active = self._active_withdrawal(app_id, app_version)
                if active is not None:
                    raise _Refusal(
                        "APPLICATION_WITHDRAWN",
                        f"An ACTIVE withdrawal {active.withdrawal_id} is recorded for {app_id} "
                        f"version {app_version}; only an EXPIRED decision may follow an "
                        f"approval on a withdrawn version.",
                        "permit_application_version",
                    )

                checks = self._review_checks(app)
                failed = [check for check in checks if not check["passed"]]
                failed_codes = {check["code"] for check in failed}
                unmet_prerequisites = failed_codes & {
                    "COMPLETENESS",
                    "SUBMITTED_AT_NOT_FUTURE",
                }
                failed_standards = [
                    code for code in _STANDARD_CHECK_ORDER if code in failed_codes
                ]

                if decision_status == "APPROVED":
                    if reason is not None:
                        raise _Refusal(
                            "DENIAL_REASON_NOT_ALLOWED",
                            "denial_reason must be null for an APPROVED decision.",
                            "denial_reason",
                        )
                    if failed:
                        raise _Refusal(
                            "APPROVAL_CHECKS_FAILED",
                            "APPROVED requires all review checks to pass; failing: "
                            + ", ".join(check["code"] for check in failed)
                            + ". Use DENIED or REVISION_REQUIRED for the recorded evidence.",
                            "status",
                        )
                elif decision_status == "DENIED":
                    if unmet_prerequisites:
                        raise _Refusal(
                            "DENIAL_NOT_JUSTIFIED",
                            "DENIED requires COMPLETENESS and SUBMITTED_AT_NOT_FUTURE to pass; "
                            "failing: "
                            + ", ".join(sorted(unmet_prerequisites))
                            + ". Use REVISION_REQUIRED.",
                            "status",
                        )
                    if not failed_standards:
                        raise _Refusal(
                            "DENIAL_NOT_JUSTIFIED",
                            "DENIED requires at least one failed sign-standard check (sign "
                            "type, illumination, district area or individual maximum).",
                            "status",
                        )
                    allowed_reasons = [
                        _DENIAL_FOR_CHECK[code] for code in failed_standards
                    ]
                    if reason is None:
                        raise _Refusal(
                            "INVALID_DENIAL_REASON",
                            "DENIED requires denial_reason; the failed checks support "
                            + ", ".join(allowed_reasons)
                            + ".",
                            "denial_reason",
                        )
                    if reason not in allowed_reasons:
                        raise _Refusal(
                            "DENIAL_REASON_MISMATCH",
                            f"denial_reason {reason} does not match a failed check; use one of "
                            + ", ".join(allowed_reasons)
                            + ".",
                            "denial_reason",
                        )
                    if selected_conditions:
                        raise _Refusal(
                            "CONDITIONS_NOT_ALLOWED",
                            "conditions may be non-empty only for an APPROVED decision.",
                            "conditions",
                        )
                else:  # REVISION_REQUIRED
                    if not unmet_prerequisites:
                        raise _Refusal(
                            "REVISION_REQUIRED_NOT_JUSTIFIED",
                            "REVISION_REQUIRED requires a failed COMPLETENESS or "
                            "SUBMITTED_AT_NOT_FUTURE check; the application evidence is "
                            "complete, so use APPROVED or DENIED.",
                            "status",
                        )
                    if reason is not None:
                        raise _Refusal(
                            "DENIAL_REASON_NOT_ALLOWED",
                            "denial_reason must be null for a REVISION_REQUIRED decision.",
                            "denial_reason",
                        )
                    if selected_conditions:
                        raise _Refusal(
                            "CONDITIONS_NOT_ALLOWED",
                            "conditions may be non-empty only for an APPROVED decision.",
                            "conditions",
                        )

                moment = self._decided_at_param(decided_at, app)
                decided_local_date = _pacific_date(moment)
                if valid_until < decided_local_date:
                    raise _Refusal(
                        "INVALID_VALID_THROUGH",
                        f"valid_through {valid_until.isoformat()} is before the "
                        f"{TIME_ZONE_NAME} local date of decided_at "
                        f"({decided_local_date.isoformat()}).",
                        "valid_through",
                    )

            record = PermitDecisionVersion(
                permit_decision_id=decision_id,
                version=new_version,
                status=decision_status,
                permit_application_id=app_id,
                permit_application_version=app_version,
                site_id=app.site_id,
                sign_package_id=app.sign_package_id,
                approved_width_mm=app.width_mm,
                approved_height_mm=app.height_mm,
                approved_electrical_load_watts=app.electrical_load_watts,
                conditions=list(selected_conditions),
                denial_reason=reason,
                valid_through=valid_until.isoformat(),
                decided_at=_format_instant(moment),
                supersedes_version=supersedes,
            )
            candidate = self.config.model_dump()
            candidate["permit_decisions"][
                _decision_key(decision_id, new_version)
            ] = record.model_dump()
            self._install(candidate)
            stored = self.config.permit_decisions.get(
                _decision_key(decision_id, new_version)
            )
            return _decision_wire(stored if stored is not None else record)
        except _Refusal as exc:
            return exc.envelope()

    # -- read tools ---------------------------------------------------------

    @tool
    def preview_permit_application_review(
        self, permit_application_id: str, version: int
    ) -> dict:
        """Run the completeness, sign-type, illumination and area checks without deciding.

        Args:
            permit_application_id: Application business ID from list_permit_applications.
            version: Exact application version to preview.

        Returns:
            reviewed_at, reviewable, suggested_status (null when the version is superseded or
            withdrawn), suggested_denial_reason, the sign district, sign_area_sqft, the area
            allowances and the ordered checks array with code, passed and detail per check.
        """
        try:
            app_id = _require_id(permit_application_id, "permit_application_id")
            app_version = _require_int(version, "version", minimum=1)
            app = self._get_application(app_id, app_version)
            if app is None:
                raise _Refusal(
                    "APPLICATION_VERSION_NOT_FOUND",
                    f"No received permit application {app_id} version {app_version} exists.",
                    "version",
                )
            site = self._site()
            standard = self._standard(site.sign_district)
            checks = self._review_checks(app)
            failed_codes = {check["code"] for check in checks if not check["passed"]}
            reviewable = not (
                {"APPLICATION_VERSION_CURRENT", "NOT_WITHDRAWN"} & failed_codes
            )
            suggested_status = None
            suggested_reason = None
            if reviewable:
                if {"COMPLETENESS", "SUBMITTED_AT_NOT_FUTURE"} & failed_codes:
                    suggested_status = "REVISION_REQUIRED"
                elif any(code in failed_codes for code in _STANDARD_CHECK_ORDER):
                    suggested_status = "DENIED"
                    for code in _STANDARD_CHECK_ORDER:
                        if code in failed_codes:
                            suggested_reason = _DENIAL_FOR_CHECK[code]
                            break
                else:
                    suggested_status = "APPROVED"
            area = self._sign_area_sqft(app.width_mm, app.height_mm)
            return {
                "permit_application_id": app.permit_application_id,
                "version": app.version,
                "reviewed_at": self._now_text(),
                "reviewable": reviewable,
                "suggested_status": suggested_status,
                "suggested_denial_reason": suggested_reason,
                "sign_district": standard.sign_district,
                "sign_area_sqft": float(
                    area.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
                ),
                "district_allowance_sqft": site.sign_area_allowance_sqft,
                "individual_sign_max_sqft": standard.individual_sign_max_sqft,
                "checks": checks,
            }
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_permit_applications(
        self,
        permit_application_id: Optional[str] = None,
        version: Optional[int] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List received application versions with every wire value and currentness.

        Args:
            permit_application_id: Optional application business ID filter.
            version: Optional exact version filter; requires permit_application_id.
            current_only: When true, return only the highest version per application ID.
            limit: Maximum items to return; default 50, capped at 200.
            offset: Number of matching items to skip; default 0.

        Returns:
            items sorted by permit_application_id then version, each with all sixteen wire
            fields plus is_current, together with total, limit and offset. Refusals return
            success=false with an error code and write nothing.
        """
        try:
            if permit_application_id is not None:
                app_filter = _require_id(permit_application_id, "permit_application_id")
            else:
                app_filter = None
            if version is not None:
                version_filter = _require_int(version, "version", minimum=1)
                if app_filter is None:
                    raise _Refusal(
                        "FILTER_REQUIRES_ID",
                        "version filter requires permit_application_id.",
                        "permit_application_id",
                    )
            else:
                version_filter = None
            current_filter = _require_bool(current_only, "current_only")
            page_limit = self._page_limit(limit)
            page_offset = self._page_offset(offset)

            applications = sorted(
                self.config.permit_applications.values(),
                key=lambda app: (app.permit_application_id, app.version),
            )
            current_versions = {}
            for app in applications:
                current_versions[app.permit_application_id] = max(
                    current_versions.get(app.permit_application_id, 0), app.version
                )
            selected = []
            for app in applications:
                if app_filter is not None and app.permit_application_id != app_filter:
                    continue
                if version_filter is not None and app.version != version_filter:
                    continue
                if current_filter and app.version != current_versions[
                    app.permit_application_id
                ]:
                    continue
                selected.append(app)

            items = []
            for app in selected[page_offset : page_offset + page_limit]:
                item = _application_wire(app)
                item["is_current"] = (
                    app.version == current_versions[app.permit_application_id]
                )
                items.append(item)
            return {
                "items": items,
                "total": len(selected),
                "limit": page_limit,
                "offset": page_offset,
            }
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_permit_decisions(
        self,
        permit_decision_id: Optional[str] = None,
        permit_application_id: Optional[str] = None,
        status: Optional[
            Literal["APPROVED", "DENIED", "REVISION_REQUIRED", "EXPIRED"]
        ] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List issued decision versions with all wire fields and derived authorization state.

        Args:
            permit_decision_id: Optional decision business ID filter.
            permit_application_id: Optional application business ID filter.
            status: Optional status filter: APPROVED, DENIED, REVISION_REQUIRED or EXPIRED.
            current_only: When true, return only the highest version per decision ID.
            limit: Maximum items to return; default 50, capped at 200.
            offset: Number of matching items to skip; default 0.

        Returns:
            items sorted by permit_decision_id then version, each with all fifteen wire fields
            plus is_current, application_version_current, withdrawal_recorded, lapsed and
            authorizes_work, together with total, limit and offset.
        """
        try:
            decision_filter = (
                _require_id(permit_decision_id, "permit_decision_id")
                if permit_decision_id is not None
                else None
            )
            app_filter = (
                _require_id(permit_application_id, "permit_application_id")
                if permit_application_id is not None
                else None
            )
            if status is not None:
                status_filter = self._checked(
                    status,
                    DECISION_STATUSES,
                    "INVALID_STATUS_FILTER",
                    "status",
                    "status",
                )
            else:
                status_filter = None
            current_filter = _require_bool(current_only, "current_only")
            page_limit = self._page_limit(limit)
            page_offset = self._page_offset(offset)

            decisions = sorted(
                self.config.permit_decisions.values(),
                key=lambda decision: (decision.permit_decision_id, decision.version),
            )
            current_versions = {}
            for decision in decisions:
                current_versions[decision.permit_decision_id] = max(
                    current_versions.get(decision.permit_decision_id, 0),
                    decision.version,
                )
            today = self._current_local_date()
            selected = []
            for decision in decisions:
                if (
                    decision_filter is not None
                    and decision.permit_decision_id != decision_filter
                ):
                    continue
                if (
                    app_filter is not None
                    and decision.permit_application_id != app_filter
                ):
                    continue
                if status_filter is not None and decision.status != status_filter:
                    continue
                if current_filter and decision.version != current_versions[
                    decision.permit_decision_id
                ]:
                    continue
                selected.append(decision)

            items = []
            for decision in selected[page_offset : page_offset + page_limit]:
                is_current = (
                    decision.version
                    == current_versions[decision.permit_decision_id]
                )
                application_version_current = (
                    self._current_version(decision.permit_application_id)
                    == decision.permit_application_version
                )
                withdrawal_recorded = self._withdrawal_recorded(
                    decision.permit_application_id,
                    decision.permit_application_version,
                )
                try:
                    lapsed = today > date.fromisoformat(decision.valid_through)
                except (TypeError, ValueError):
                    lapsed = False
                authorizes_work = (
                    is_current
                    and decision.status == "APPROVED"
                    and application_version_current
                    and not withdrawal_recorded
                    and not lapsed
                )
                item = _decision_wire(decision)
                item["is_current"] = is_current
                item["application_version_current"] = application_version_current
                item["withdrawal_recorded"] = withdrawal_recorded
                item["lapsed"] = lapsed
                item["authorizes_work"] = authorizes_work
                items.append(item)
            return {
                "items": items,
                "total": len(selected),
                "limit": page_limit,
                "offset": page_offset,
            }
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_application_withdrawals(
        self,
        permit_application_id: Optional[str] = None,
        permit_application_version: Optional[int] = None,
        status: Optional[Literal["ACTIVE", "VOIDED"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List withdrawal records so terminal reasons and their ACTIVE or VOIDED state stay readable.

        Args:
            permit_application_id: Optional application business ID filter.
            permit_application_version: Optional exact application version filter.
            status: Optional status filter: ACTIVE or VOIDED.
            limit: Maximum items to return; default 50, capped at 200.
            offset: Number of matching items to skip; default 0.

        Returns:
            items sorted by recorded_at then withdrawal_id, each with the withdrawal ID,
            application ID and version, effective_at, source, reason_code, evidence_ref,
            recorded_at, status and the void fields, plus total, limit and offset.
        """
        try:
            app_filter = (
                _require_id(permit_application_id, "permit_application_id")
                if permit_application_id is not None
                else None
            )
            version_filter = (
                _require_int(
                    permit_application_version, "permit_application_version", minimum=1
                )
                if permit_application_version is not None
                else None
            )
            if status is not None:
                status_filter = self._checked(
                    status,
                    WITHDRAWAL_STATUSES,
                    "INVALID_STATUS_FILTER",
                    "status",
                    "status",
                )
            else:
                status_filter = None
            page_limit = self._page_limit(limit)
            page_offset = self._page_offset(offset)

            withdrawals = sorted(
                self.config.application_withdrawals.values(),
                key=lambda withdrawal: (
                    withdrawal.recorded_at,
                    withdrawal.withdrawal_id,
                ),
            )
            selected = []
            for withdrawal in withdrawals:
                if (
                    app_filter is not None
                    and withdrawal.permit_application_id != app_filter
                ):
                    continue
                if (
                    version_filter is not None
                    and withdrawal.permit_application_version != version_filter
                ):
                    continue
                if status_filter is not None and withdrawal.status != status_filter:
                    continue
                selected.append(withdrawal)

            items = [
                _withdrawal_wire(withdrawal)
                for withdrawal in selected[page_offset : page_offset + page_limit]
            ]
            return {
                "items": items,
                "total": len(selected),
                "limit": page_limit,
                "offset": page_offset,
            }
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def get_site_review_reference(self, site_id: str) -> dict:
        """Read the SITE-MD-14 sign-district mapping, standards and review code catalogs.

        Args:
            site_id: Site identifier; only SITE-MD-14 is in scope.

        Returns:
            The site reference with jurisdiction, assigned sign district, facade width, the
            explicit sign-area allowance and measurement method, the SD3 standards object,
            and the condition and denial-reason catalogs used when issuing decisions.
        """
        try:
            requested = _require_id(site_id, "site_id")
            if requested != SITE_ID:
                raise _Refusal(
                    "SITE_NOT_IN_SCOPE",
                    f"Only {SITE_ID} is in scope for this permit office.",
                    "site_id",
                )
            site = self._site()
            standard = self._standard(site.sign_district)
            return {
                "site_id": site.site_id,
                "address": site.address,
                "jurisdiction_id": site.jurisdiction_id,
                "zoning_district_on_application": site.zoning_district_on_application,
                "sign_district": site.sign_district,
                "sign_district_name": site.sign_district_name,
                "primary_facade_width_ft": site.primary_facade_width_ft,
                "sign_area_allowance_sqft": site.sign_area_allowance_sqft,
                "sign_area_method": site.sign_area_method,
                "time_zone": site.time_zone,
                "source_label": site.source_label,
                "standards": {
                    "sign_district": standard.sign_district,
                    "area_allowance_sqft_per_facade_ft": standard.area_allowance_sqft_per_facade_ft,
                    "individual_sign_max_sqft": standard.individual_sign_max_sqft,
                    "illumination_permitted": standard.illumination_permitted,
                    "allowed_sign_types": list(standard.allowed_sign_types),
                    "source_label": standard.source_label,
                },
                "condition_codes": list(self.config.condition_codes),
                "denial_reasons": list(self.config.denial_reasons),
            }
        except _Refusal as exc:
            return exc.envelope()

    # -- pagination helpers -------------------------------------------------

    @staticmethod
    def _page_limit(limit) -> int:
        value = _require_int(limit, "limit", minimum=1)
        return min(value, 200)

    @staticmethod
    def _page_offset(offset) -> int:
        return _require_int(offset, "offset", minimum=0)


DATABASE_SCHEMA = [
    PermitApplicationVersion,
    ApplicationWithdrawal,
    PermitDecisionVersion,
    SiteReviewReference,
    SignDistrictStandard,
    BendSignPermitOfficeState,
]

TOOL_CLASS = BendSignPermitOffice
