"""Grandview Fire Marshal pyrotechnic permit desk for the 2026 Longview Lake display.

Receives Skyline Pyrotechnics' versioned display-permit applications, issues versioned
permit decisions (APPROVED / CONDITIONAL / DENIED / REVOKED) and receives the versioned
post-display report. Park authorization, product orders, shipments and magazine custody
belong to other members and are never modelled here.
"""

import math
import re
from datetime import date, datetime, timezone
from typing import Annotated, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool

Instant = Annotated[str, Field(json_schema_extra={"format": "date-time"})]

DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"
_DATE_RE = re.compile(DATE_PATTERN)
_DEFAULT_SEPARATION_FT_PER_IN = 70


# --------------------------------------------------------------------------------------
# small pure helpers
# --------------------------------------------------------------------------------------
def _err(code: str, message: str, errors: List[Tuple[str, str]]) -> dict:
    return {
        "error": {
            "code": code,
            "message": message,
            "errors": [{"field": field, "message": detail} for field, detail in errors],
        }
    }


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(float(value))


def _to_utc(value, field: str, errors: List[Tuple[str, str]]) -> Optional[datetime]:
    if not isinstance(value, str) or not value.strip():
        errors.append((field, "must be an ISO 8601 instant string"))
        return None
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        errors.append((field, "must be a valid ISO 8601 instant"))
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        errors.append((field, "must include a timezone offset"))
        return None
    return parsed.astimezone(timezone.utc)


def _parse_stored_instant(text: str) -> Optional[datetime]:
    if not isinstance(text, str):
        return None
    value = text.strip()
    if value.endswith("Z") or value.endswith("z"):
        value = value[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def _fmt(moment: Optional[datetime]) -> Optional[str]:
    if moment is None:
        return None
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_date(value, field: str, errors: List[Tuple[str, str]]) -> Optional[date]:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        errors.append((field, "must be a calendar date in YYYY-MM-DD form"))
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        errors.append((field, "must be a real calendar date"))
        return None


def _version_key(business_id: str, version: int) -> str:
    return f"{business_id}#{version}"


# --------------------------------------------------------------------------------------
# reference records
# --------------------------------------------------------------------------------------
class ShowReference(BaseModel):
    show_id: str = Field(min_length=1, description="Shared show ID; SHW-GV-2026-0704 for the Grandview Independence Day Display 2026.")
    display_name: str = Field(min_length=1, description="Display name: Grandview Independence Day Display 2026.")
    display_date: str = Field(pattern=DATE_PATTERN, description="Display date in America/Chicago; YYYY-MM-DD.")
    site_id: str = Field(min_length=1, description="Shared site ID; SITE-LLP-04.")
    setup_start_at: str = Field(min_length=1, description="Earliest permitted setup instant, ISO 8601; 2026-07-03T20:00:00Z.")
    teardown_end_at: str = Field(min_length=1, description="Latest permitted teardown instant, ISO 8601; 2026-07-05T04:00:00Z.")


class SiteReference(BaseModel):
    site_id: str = Field(min_length=1, description="Shared site ID; SITE-LLP-04.")
    name: str = Field(min_length=1, description="Longview Lake Park, North Lawn and Boat Ramp 4.")
    address: str = Field(min_length=1, description="Longview Lake Park, Grandview, Jackson County, Missouri, United States.")
    county: str = Field(min_length=1, description="County name; Jackson.")
    state: str = Field(min_length=1, description="State code; MO.")
    time_zone: str = Field(min_length=1, description="IANA time zone America/Chicago used for every calendar date in this environment.")


class CodeReference(BaseModel):
    code_reference_id: str = Field(min_length=1, description="Local code-reference key, such as IFC-2012-CH56 or NFPA-1123-2000.")
    title: str = Field(min_length=1, description="Code or guidance title.")
    edition: str = Field(min_length=1, description="Edition or year of the referenced code.")
    authority: str = Field(min_length=1, description="Adopting authority, such as Grandview Ordinance 6668 or 11 CSR 40-3.010.")
    purpose: str = Field(min_length=1, description="Why the reference is used during permit review.")
    separation_ft_per_in: Optional[int] = Field(default=None, ge=1, description="Separation guidance in whole feet per inch of largest aerial shell; 70 for NFPA-1123-2000 and null where not applicable.")


# --------------------------------------------------------------------------------------
# inbound show records
# --------------------------------------------------------------------------------------
class PermitApplication(BaseModel):
    application_id: str = Field(min_length=1, description="Producer business ID for the application chain, such as PYR-2026-0031.")
    application_version: int = Field(ge=1, description="Positive integer version; highest non-WITHDRAWN version is current.")
    show_id: str = Field(min_length=1, description="Shared show ID; must match the reference show.")
    site_id: str = Field(min_length=1, description="Shared site ID; must match the reference show's site.")
    display_company: str = Field(min_length=1, description="Display company name, such as Skyline Pyrotechnics.")
    display_license: str = Field(min_length=1, description="Company display permit number, such as MO-PYRO-2026-0142.")
    display_date: str = Field(pattern=DATE_PATTERN, description="Display date in America/Chicago; YYYY-MM-DD.")
    setup_start_at: str = Field(min_length=1, description="Requested setup start instant, ISO 8601.")
    teardown_end_at: str = Field(min_length=1, description="Requested teardown end instant, ISO 8601.")
    fallout_radius_ft: int = Field(ge=1, description="Requested closed fallout-zone radius in whole feet from the launch-area center.")
    aerial_shell_count: int = Field(ge=0, description="Total aerial shells requested.")
    ground_device_count: int = Field(ge=0, description="Total ground devices requested.")
    largest_shell_in: int = Field(ge=0, description="Largest aerial shell diameter in whole inches.")
    net_explosive_weight_lb: float = Field(gt=0, description="Total net explosive weight in decimal pounds.")
    lead_operator: str = Field(min_length=1, description="Lead display operator name, such as Marisol Vega.")
    lead_operator_license: str = Field(min_length=1, description="Missouri display operator license number, such as PYRO-MO-4471.")
    submitted_at: str = Field(min_length=1, description="Producer submission instant, ISO 8601; cannot be later than local receipt time.")
    status: Literal["SUBMITTED", "WITHDRAWN"] = Field(description="SUBMITTED or WITHDRAWN; WITHDRAWN retires that application version.")


class DisplayReport(BaseModel):
    report_id: str = Field(min_length=1, description="Producer business ID for the report chain, such as PDR-2026-0031.")
    report_version: int = Field(ge=1, description="Positive integer version; the first version is FINAL.")
    show_id: str = Field(min_length=1, description="Show ID; must match the named decision's application.")
    site_id: str = Field(min_length=1, description="Site ID; must match the named decision's application.")
    permit_decision_id: str = Field(min_length=1, description="Exact decision chain under which the display was conducted.")
    permit_decision_version: int = Field(ge=1, description="Exact decision version under which the display was conducted.")
    display_date: str = Field(pattern=DATE_PATTERN, description="Display date in America/Chicago; must match the named decision's application.")
    first_shell_at: Optional[str] = Field(default=None, description="Instant of the first shell for FINAL or CORRECTED; null for VOID.")
    last_shell_at: Optional[str] = Field(default=None, description="Instant of the last shell for FINAL or CORRECTED; null for VOID.")
    aerial_shells_fired: int = Field(ge=0, description="Aerial shells fired; zero for VOID.")
    ground_devices_fired: int = Field(ge=0, description="Ground devices fired; zero for VOID.")
    misfire_count: int = Field(ge=0, description="Misfire count; zero for VOID.")
    duds_recovered: int = Field(ge=0, description="Recovered duds; zero for VOID and never more than aerial_shells_fired.")
    unfired_returned_count: int = Field(ge=0, description="Unfired devices returned; zero for VOID.")
    site_sweep_completed_at: Optional[str] = Field(default=None, description="Instant the site sweep completed for FINAL or CORRECTED; null for VOID.")
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(description="FINAL, CORRECTED or VOID; VOID is terminal for the chain.")


# --------------------------------------------------------------------------------------
# permit decision and its review snapshot
# --------------------------------------------------------------------------------------
class PermitDecision(BaseModel):
    decision_id: str = Field(min_length=1, description="Local decision-chain ID in the form FW-YYYY-NNNN, such as FW-2026-0087.")
    decision_version: int = Field(ge=1, description="Positive integer version; the highest version is current for the decision_id.")
    application_id: str = Field(min_length=1, description="Application chain this decision names.")
    application_version: int = Field(ge=1, description="Exact application version this decision authorizes, denies or revokes.")
    show_id: str = Field(min_length=1, description="Show ID copied from the named application.")
    site_id: str = Field(min_length=1, description="Site ID copied from the named application.")
    decision: Literal["APPROVED", "CONDITIONAL", "DENIED", "REVOKED"] = Field(description="APPROVED, CONDITIONAL, DENIED or REVOKED.")
    conditions: List[str] = Field(default_factory=list, description="Condition strings; non-empty for CONDITIONAL, empty for APPROVED, may be empty for DENIED or REVOKED.")
    effective_from: Optional[str] = Field(default=None, description="Authorization start instant for APPROVED or CONDITIONAL; null for DENIED or REVOKED.")
    effective_until: Optional[str] = Field(default=None, description="Authorization end instant for APPROVED or CONDITIONAL; null for DENIED or REVOKED.")
    decided_at: str = Field(min_length=1, description="Instant the decision version was issued; taken from current_time.")
    decision_note: str = Field(default="", description="Officer note; may be empty.")
    status: Literal["ISSUED"] = Field(default="ISSUED", description="Always ISSUED; a draft is never a decision.")


class PermitReview(BaseModel):
    decision_id: str = Field(min_length=1, description="Decision chain this review snapshot supports.")
    decision_version: int = Field(ge=1, description="Exact decision version this review snapshot supports.")
    application_id: str = Field(min_length=1, description="Application chain reviewed.")
    application_version: int = Field(ge=1, description="Exact application version reviewed.")
    reviewed_at: str = Field(min_length=1, description="Instant the review snapshot was created; taken from current_time.")
    operator_license_verified: bool = Field(description="Derived at decision time from the local operator-license register against the application's operator name, license number and display date.")
    company_permit_verified: bool = Field(description="Derived at decision time from the local company-permit register against the application's company, permit number, site and display year.")
    supporting_documents_verified: bool = Field(description="Officer's recorded verification that the insurance and detailed site-plan documents were checked.")
    measured_spectator_separation_ft: Optional[int] = Field(default=None, ge=1, description="Measured separation from launch center to spectator or viewing area in whole feet; null when not measured.")
    required_separation_ft: int = Field(ge=0, description="Separation factor times largest_shell_in, in whole feet.")
    fallout_radius_ft: int = Field(ge=0, description="Requested fallout radius copied from the application.")
    separation_assessment: Literal["PASS", "FAIL", "NOT_ASSESSED"] = Field(description="PASS when measured separation meets the required separation, FAIL when below, NOT_ASSESSED when not measured.")
    fallout_assessment: Literal["PASS", "FAIL", "NOT_ASSESSED"] = Field(description="PASS when measured separation covers the fallout radius, FAIL when below, NOT_ASSESSED when not measured.")
    timeliness_finding: Literal["TIMELY", "LATE", "UNVERIFIED"] = Field(description="Officer finding on filing timeliness; advisory, never a hard approval condition.")
    findings: str = Field(default="", description="Free-text review, denial or revocation findings; may be empty.")


# --------------------------------------------------------------------------------------
# local credential register
# --------------------------------------------------------------------------------------
class OperatorLicense(BaseModel):
    license_number: str = Field(min_length=1, description="Missouri display-operator license number; business key.")
    holder_name: str = Field(min_length=1, description="License holder name.")
    license_type: str = Field(min_length=1, description="License type, such as MO_DISPLAY_OPERATOR.")
    status: Literal["ACTIVE", "SUSPENDED", "EXPIRED", "REVOKED"] = Field(description="ACTIVE, SUSPENDED, EXPIRED or REVOKED.")
    effective_from: str = Field(pattern=DATE_PATTERN, description="Date the license becomes effective, in America/Chicago.")
    expires_on: str = Field(pattern=DATE_PATTERN, description="Date the license expires, in America/Chicago.")


class CompanyPermit(BaseModel):
    permit_number: str = Field(min_length=1, description="State display-fireworks permit number; business key.")
    company_name: str = Field(min_length=1, description="Permitted company name.")
    permit_type: str = Field(min_length=1, description="Permit type, such as STATE_DISPLAY_FIREWORKS.")
    site_id: str = Field(min_length=1, description="Site covered by the permit; must match the application site.")
    calendar_year: int = Field(ge=1, description="Calendar year covered by the permit, evaluated in America/Chicago.")
    status: Literal["ACTIVE", "SUSPENDED", "EXPIRED", "REVOKED"] = Field(description="ACTIVE, SUSPENDED, EXPIRED or REVOKED.")
    expires_on: str = Field(pattern=DATE_PATTERN, description="Date the permit expires, in America/Chicago.")


# --------------------------------------------------------------------------------------
# seed fixtures (opening instant 2026-06-22T14:00:00+00:00)
# --------------------------------------------------------------------------------------
def _seed_shows() -> Dict[str, ShowReference]:
    row = ShowReference(
        show_id="SHW-GV-2026-0704",
        display_name="Grandview Independence Day Display 2026",
        display_date="2026-07-04",
        site_id="SITE-LLP-04",
        setup_start_at="2026-07-03T20:00:00Z",
        teardown_end_at="2026-07-05T04:00:00Z",
    )
    return {row.show_id: row}


def _seed_sites() -> Dict[str, SiteReference]:
    row = SiteReference(
        site_id="SITE-LLP-04",
        name="Longview Lake Park, North Lawn and Boat Ramp 4",
        address="Longview Lake Park, Grandview, Jackson County, Missouri, United States",
        county="Jackson",
        state="MO",
        time_zone="America/Chicago",
    )
    return {row.site_id: row}


def _seed_code_references() -> Dict[str, CodeReference]:
    rows = [
        CodeReference(
            code_reference_id="IFC-2012-CH56",
            title="International Fire Code, Chapter 56",
            edition="2012",
            authority="Grandview Ordinance 6668",
            purpose="Local Fire Prevention Bureau permit framework",
            separation_ft_per_in=None,
        ),
        CodeReference(
            code_reference_id="NFPA-1123-2000",
            title="NFPA 1123, Code for Outdoor Fireworks Display",
            edition="2000",
            authority="11 CSR 40-3.010",
            purpose="Separation, fallout and post-display inspection guidance",
            separation_ft_per_in=70,
        ),
    ]
    return {row.code_reference_id: row for row in rows}


def _seed_operator_licenses() -> Dict[str, OperatorLicense]:
    row = OperatorLicense(
        license_number="PYRO-MO-4471",
        holder_name="Marisol Vega",
        license_type="MO_DISPLAY_OPERATOR",
        status="ACTIVE",
        effective_from="2025-01-15",
        expires_on="2028-01-14",
    )
    return {row.license_number: row}


def _seed_company_permits() -> Dict[str, CompanyPermit]:
    row = CompanyPermit(
        permit_number="MO-PYRO-2026-0142",
        company_name="Skyline Pyrotechnics",
        permit_type="STATE_DISPLAY_FIREWORKS",
        site_id="SITE-LLP-04",
        calendar_year=2026,
        status="ACTIVE",
        expires_on="2026-12-31",
    )
    return {row.permit_number: row}


def _seed_applications() -> Dict[str, PermitApplication]:
    row = PermitApplication(
        application_id="PYR-2026-0031",
        application_version=1,
        show_id="SHW-GV-2026-0704",
        site_id="SITE-LLP-04",
        display_company="Skyline Pyrotechnics",
        display_license="MO-PYRO-2026-0142",
        display_date="2026-07-04",
        setup_start_at="2026-07-03T20:00:00Z",
        teardown_end_at="2026-07-05T04:00:00Z",
        fallout_radius_ft=420,
        aerial_shell_count=60,
        ground_device_count=20,
        largest_shell_in=8,
        net_explosive_weight_lb=194.6,
        lead_operator="Marisol Vega",
        lead_operator_license="PYRO-MO-4471",
        submitted_at="2026-06-19T20:15:00Z",
        status="SUBMITTED",
    )
    return {_version_key(row.application_id, row.application_version): row}


# --------------------------------------------------------------------------------------
# authoring policy and hook
# --------------------------------------------------------------------------------------
AUTHORING_POLICY = {
    "seed": [
        "/shows",
        "/sites",
        "/code_references",
        "/operator_licenses",
        "/company_permits",
        "/permit_applications",
        "/permit_decisions",
        "/permit_reviews",
        "/display_reports",
        "/decision_seq",
    ],
    "advance": ["/permit_applications", "/display_reports"],
    "protected": ["/current_time"],
    "collections": {
        "/shows": {"key": "show_id"},
        "/sites": {"key": "site_id"},
        "/code_references": {"key": "code_reference_id"},
        "/operator_licenses": {"key": "license_number"},
        "/company_permits": {"key": "permit_number"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check record links and copied identity that Seed could break. Never mutates inputs."""
    applications = after.get("permit_applications") or {}
    decisions = after.get("permit_decisions") or {}
    reviews = after.get("permit_reviews") or {}
    reports = after.get("display_reports") or {}

    seen_app: Dict[Tuple[str, int], str] = {}
    for key, row in applications.items():
        ident = (row.get("application_id"), row.get("application_version"))
        if ident in seen_app:
            raise ValueError(
                f"permit_applications[{key}] repeats application_id/application_version "
                f"{ident[0]} v{ident[1]} already stored at permit_applications[{seen_app[ident]}]; "
                f"each application version may appear once"
            )
        seen_app[ident] = key

    seen_decision: Dict[Tuple[str, int], str] = {}
    for key, row in decisions.items():
        ident = (row.get("decision_id"), row.get("decision_version"))
        if ident in seen_decision:
            raise ValueError(
                f"permit_decisions[{key}] repeats decision_id/decision_version "
                f"{ident[0]} v{ident[1]} already stored at permit_decisions[{seen_decision[ident]}]"
            )
        seen_decision[ident] = key
        app_ident = (row.get("application_id"), row.get("application_version"))
        if app_ident not in seen_app:
            raise ValueError(
                f"permit_decisions[{key}].application_id/application_version names "
                f"{app_ident[0]} v{app_ident[1]}, which has no permit_applications record; "
                f"a decision may only name a received application version"
            )
        app_row = applications[seen_app[app_ident]]
        for copy_field in ("show_id", "site_id"):
            if row.get(copy_field) != app_row.get(copy_field):
                raise ValueError(
                    f"permit_decisions[{key}].{copy_field} is {row.get(copy_field)!r} but the named "
                    f"application {app_ident[0]} v{app_ident[1]} has {app_row.get(copy_field)!r}; "
                    f"copy the application value"
                )

    for key, row in reviews.items():
        ident = (row.get("decision_id"), row.get("decision_version"))
        if ident not in seen_decision:
            raise ValueError(
                f"permit_reviews[{key}] supports decision {ident[0]} v{ident[1]}, which is not in "
                f"permit_decisions; every review snapshot must support an issued decision version"
            )
        decision_row = decisions[seen_decision[ident]]
        if (row.get("application_id"), row.get("application_version")) != (
            decision_row.get("application_id"),
            decision_row.get("application_version"),
        ):
            raise ValueError(
                f"permit_reviews[{key}].application_id/application_version must copy those of decision "
                f"{ident[0]} v{ident[1]} ({decision_row.get('application_id')} "
                f"v{decision_row.get('application_version')})"
            )

    for key, row in reports.items():
        ident = (row.get("permit_decision_id"), row.get("permit_decision_version"))
        if ident not in seen_decision:
            raise ValueError(
                f"display_reports[{key}] names permit decision {ident[0]} v{ident[1]}, which this desk "
                f"never issued; a display report must name an existing decision version"
            )


# --------------------------------------------------------------------------------------
# database schema root
# --------------------------------------------------------------------------------------
class GrandviewFireMarshalState(BaseModel):
    current_time: str = Field(default="2026-06-22T14:00:00+00:00", description="Desk clock as an ISO 8601 instant; the runtime owns it and tools only read it.")
    decision_seq: int = Field(default=0, ge=0, description="Highest locally allocated FW-YYYY-NNNN decision number, used to allocate new decision chains.")
    shows: Dict[str, ShowReference] = Field(default_factory=_seed_shows, description="Shared show reference rows keyed by show_id.")
    sites: Dict[str, SiteReference] = Field(default_factory=_seed_sites, description="Shared site reference rows keyed by site_id.")
    code_references: Dict[str, CodeReference] = Field(default_factory=_seed_code_references, description="Adopted code references keyed by code_reference_id.")
    operator_licenses: Dict[str, OperatorLicense] = Field(default_factory=_seed_operator_licenses, description="Local operator-license register keyed by license_number.")
    company_permits: Dict[str, CompanyPermit] = Field(default_factory=_seed_company_permits, description="Local company-permit register keyed by permit_number.")
    permit_applications: Dict[str, PermitApplication] = Field(default_factory=_seed_applications, description="Received permit application versions keyed by application_id#version.")
    permit_decisions: Dict[str, PermitDecision] = Field(default_factory=dict, description="Issued permit decision versions keyed by decision_id#version.")
    permit_reviews: Dict[str, PermitReview] = Field(default_factory=dict, description="Immutable review snapshots keyed by decision_id#version.")
    display_reports: Dict[str, DisplayReport] = Field(default_factory=dict, description="Received display report versions keyed by report_id#version.")


DATABASE_SCHEMA = [
    ShowReference,
    SiteReference,
    CodeReference,
    PermitApplication,
    PermitDecision,
    PermitReview,
    DisplayReport,
    OperatorLicense,
    CompanyPermit,
    GrandviewFireMarshalState,
]


def advance(state: dict, new_time: str) -> dict:
    """Move the desk clock forward; this desk has no time-persistent business transition."""
    moved = dict(state)
    moved["current_time"] = new_time
    return moved


# --------------------------------------------------------------------------------------
# environment
# --------------------------------------------------------------------------------------
class GrandviewFireMarshal:
    """Fire prevention officer's pyrotechnic permit desk for the 2026 Longview Lake display."""

    def __init__(self, config: dict):
        self.config = GrandviewFireMarshalState(**config)

    # ---------------------------------------------------------------- internal helpers
    def _commit(self, **updates) -> None:
        payload = self.config.model_dump()
        payload.update(updates)
        self.config = GrandviewFireMarshalState(**payload)

    def _find_application(self, application_id: str, application_version: int) -> Optional[PermitApplication]:
        for row in self.config.permit_applications.values():
            if row.application_id == application_id and row.application_version == application_version:
                return row
        return None

    def _application_versions(self, application_id: str) -> List[PermitApplication]:
        rows = [row for row in self.config.permit_applications.values() if row.application_id == application_id]
        rows.sort(key=lambda row: row.application_version)
        return rows

    def _current_application(self, application_id: str) -> Optional[PermitApplication]:
        rows = [row for row in self._application_versions(application_id) if row.status != "WITHDRAWN"]
        if not rows:
            return None
        return rows[-1]

    def _decisions_for(self, decision_id: str) -> List[PermitDecision]:
        rows = [row for row in self.config.permit_decisions.values() if row.decision_id == decision_id]
        rows.sort(key=lambda row: row.decision_version)
        return rows

    def _find_decision(self, decision_id: str, decision_version: int) -> Optional[PermitDecision]:
        for row in self.config.permit_decisions.values():
            if row.decision_id == decision_id and row.decision_version == decision_version:
                return row
        return None

    def _separation_factor(self) -> int:
        for ref in sorted(self.config.code_references.values(), key=lambda row: row.code_reference_id):
            if ref.separation_ft_per_in:
                return ref.separation_ft_per_in
        return _DEFAULT_SEPARATION_FT_PER_IN

    def _credential_status(self, application: Optional[PermitApplication]) -> dict:
        if application is None:
            return {"operator_license_valid": False, "company_permit_valid": False, "stale": True}
        display_date = application.display_date
        license_row = self.config.operator_licenses.get(application.lead_operator_license)
        license_ok = bool(
            license_row is not None
            and license_row.status == "ACTIVE"
            and license_row.holder_name == application.lead_operator
            and license_row.effective_from <= display_date <= license_row.expires_on
        )
        permit_row = self.config.company_permits.get(application.display_license)
        year = int(display_date[:4]) if display_date[:4].isdigit() else -1
        permit_ok = bool(
            permit_row is not None
            and permit_row.status == "ACTIVE"
            and permit_row.company_name == application.display_company
            and permit_row.site_id == application.site_id
            and permit_row.calendar_year == year
            and display_date <= permit_row.expires_on
        )
        return {
            "operator_license_valid": license_ok,
            "company_permit_valid": permit_ok,
            "stale": not (license_ok and permit_ok),
        }

    def _approval_candidates(self, show_id: str) -> List[PermitDecision]:
        tops: Dict[str, PermitDecision] = {}
        for row in self.config.permit_decisions.values():
            if row.show_id != show_id:
                continue
            current = tops.get(row.decision_id)
            if current is None or row.decision_version > current.decision_version:
                tops[row.decision_id] = row
        candidates: List[PermitDecision] = []
        for decision_id in sorted(tops):
            top = tops[decision_id]
            if top.decision not in ("APPROVED", "CONDITIONAL"):
                continue
            current_application = self._current_application(top.application_id)
            if current_application is None:
                continue
            if current_application.application_version != top.application_version:
                continue
            candidates.append(top)
        return candidates

    def _allocate_decision_id(self, show: ShowReference) -> Tuple[str, int]:
        prefix = f"FW-{show.display_date[:4]}-"
        taken = {row.decision_id for row in self.config.permit_decisions.values()}
        highest_used = 0
        for decision_id in taken:
            if decision_id.startswith(prefix):
                suffix = decision_id[len(prefix):]
                if suffix.isdigit():
                    highest_used = max(highest_used, int(suffix))
        number = max(self.config.decision_seq, highest_used) + 1
        while f"{prefix}{number:04d}" in taken:
            number += 1
        return f"{prefix}{number:04d}", number

    # ---------------------------------------------------------------- inbound applications
    @tool
    def import_permit_application(
        self,
        application_id: str,
        application_version: int,
        show_id: str,
        site_id: str,
        display_company: str,
        display_license: str,
        display_date: str,
        setup_start_at: Instant,
        teardown_end_at: Instant,
        fallout_radius_ft: int,
        aerial_shell_count: int,
        ground_device_count: int,
        largest_shell_in: int,
        net_explosive_weight_lb: float,
        lead_operator: str,
        lead_operator_license: str,
        submitted_at: Instant,
        status: Literal["SUBMITTED", "WITHDRAWN"],
    ) -> dict:
        """Receive one complete versioned Skyline display-permit application exactly as exported.

        Stores the wire verbatim once validated. A higher version of an existing application_id
        becomes current; a WITHDRAWN version retires only itself. An exact duplicate, a reused
        version number with different values, or a stale version is refused with no write.

        Args:
            application_id: Producer application chain ID, exact string (for example PYR-2026-0031).
            application_version: Positive integer version; the highest non-WITHDRAWN version is current.
            show_id: Shared show ID; must be SHW-GV-2026-0704.
            site_id: Shared site ID; must equal the show's SITE-LLP-04.
            display_company: Display company name, non-empty.
            display_license: Company display-fireworks permit number, non-empty.
            display_date: Display date YYYY-MM-DD in America/Chicago; must equal the show date.
            setup_start_at: Requested setup start, ISO 8601 instant with offset.
            teardown_end_at: Requested teardown end, ISO 8601 instant with offset, after setup.
            fallout_radius_ft: Requested closed fallout-zone radius in whole feet; at least 1.
            aerial_shell_count: Aerial shells requested; zero or more.
            ground_device_count: Ground devices requested; zero or more, at least one device in total.
            largest_shell_in: Largest aerial shell diameter in whole inches; above zero when shells are requested.
            net_explosive_weight_lb: Total net explosive weight in decimal pounds; above zero.
            lead_operator: Lead display operator name, non-empty.
            lead_operator_license: Missouri display operator license number, non-empty.
            submitted_at: Producer submission instant; must not be later than the current desk time.
            status: SUBMITTED or WITHDRAWN.

        Returns:
            The stored application wire record with every received key and value, otherwise an error
            envelope with code and message; nothing is written on refusal.
        """
        errors: List[Tuple[str, str]] = []
        for name, value in (
            ("application_id", application_id),
            ("show_id", show_id),
            ("site_id", site_id),
            ("display_company", display_company),
            ("display_license", display_license),
            ("lead_operator", lead_operator),
            ("lead_operator_license", lead_operator_license),
        ):
            if not isinstance(value, str) or not value.strip():
                errors.append((name, "must be a non-empty string"))
        if not _is_int(application_version) or application_version < 1:
            errors.append(("application_version", "must be a positive integer"))
        if status not in ("SUBMITTED", "WITHDRAWN"):
            errors.append(("status", "must be SUBMITTED or WITHDRAWN"))
        _parse_date(display_date, "display_date", errors)
        setup_dt = _to_utc(setup_start_at, "setup_start_at", errors)
        teardown_dt = _to_utc(teardown_end_at, "teardown_end_at", errors)
        submitted_dt = _to_utc(submitted_at, "submitted_at", errors)
        if not _is_int(fallout_radius_ft) or fallout_radius_ft < 1:
            errors.append(("fallout_radius_ft", "must be a whole number of feet of at least 1"))
        if not _is_int(aerial_shell_count) or aerial_shell_count < 0:
            errors.append(("aerial_shell_count", "must be a whole number of zero or more"))
        if not _is_int(ground_device_count) or ground_device_count < 0:
            errors.append(("ground_device_count", "must be a whole number of zero or more"))
        if not _is_int(largest_shell_in) or largest_shell_in < 0:
            errors.append(("largest_shell_in", "must be a whole number of inches of zero or more"))
        if not _is_number(net_explosive_weight_lb) or float(net_explosive_weight_lb) <= 0:
            errors.append(("net_explosive_weight_lb", "must be a finite positive number of pounds"))
        if errors:
            return _err("invalid_request", "Application was not stored; state unchanged.", errors)

        show = self.config.shows.get(show_id)
        if show is None:
            return _err("show_not_found", "The requested show_id is not in the reference data.", [("show_id", f"Unknown show {show_id!r}")])
        if site_id not in self.config.sites:
            return _err("site_not_found", "The requested site_id is not in the reference data.", [("site_id", f"Unknown site {site_id!r}")])

        errors = []
        if show.site_id != site_id:
            errors.append(("site_id", f"show {show.show_id} is staged at {show.site_id}"))
        if show.display_date != display_date:
            errors.append(("display_date", f"show {show.show_id} is scheduled for {show.display_date}"))
        if setup_dt is not None and teardown_dt is not None and setup_dt >= teardown_dt:
            errors.append(("setup_start_at", f"must be before teardown_end_at ({_fmt(teardown_dt)})"))
        show_setup = _parse_stored_instant(show.setup_start_at)
        show_teardown = _parse_stored_instant(show.teardown_end_at)
        if show_setup is not None and setup_dt is not None and setup_dt < show_setup:
            errors.append(("setup_start_at", f"must be at or after the show setup start {show.setup_start_at}"))
        if show_teardown is not None and teardown_dt is not None and teardown_dt > show_teardown:
            errors.append(("teardown_end_at", f"must be at or before the show teardown end {show.teardown_end_at}"))
        if aerial_shell_count + ground_device_count < 1:
            errors.append(("aerial_shell_count", "at least one aerial shell or ground device is required"))
        if aerial_shell_count > 0 and largest_shell_in < 1:
            errors.append(("largest_shell_in", "must be greater than zero when aerial shells are requested"))
        receipt_dt = _parse_stored_instant(self.config.current_time)
        if receipt_dt is not None and submitted_dt is not None and submitted_dt > receipt_dt:
            errors.append(("submitted_at", f"cannot be later than the local receipt time {self.config.current_time}"))
        if errors:
            return _err("invalid_request", "Application was not stored; state unchanged.", errors)

        record = PermitApplication(
            application_id=application_id,
            application_version=application_version,
            show_id=show_id,
            site_id=site_id,
            display_company=display_company,
            display_license=display_license,
            display_date=display_date,
            setup_start_at=_fmt(setup_dt),
            teardown_end_at=_fmt(teardown_dt),
            fallout_radius_ft=fallout_radius_ft,
            aerial_shell_count=aerial_shell_count,
            ground_device_count=ground_device_count,
            largest_shell_in=largest_shell_in,
            net_explosive_weight_lb=float(net_explosive_weight_lb),
            lead_operator=lead_operator,
            lead_operator_license=lead_operator_license,
            submitted_at=_fmt(submitted_dt),
            status=status,
        )

        existing = self._application_versions(application_id)
        if existing:
            same_version = next((row for row in existing if row.application_version == application_version), None)
            highest = existing[-1].application_version
            if same_version is not None:
                if same_version.model_dump() == record.model_dump():
                    return _err(
                        "duplicate_application",
                        "The exact application version is already stored; no write occurred.",
                        [("application_version", "Duplicate import refused.")],
                    )
                return _err(
                    "application_version_conflict",
                    "That application version is already stored with different values; no write occurred.",
                    [("application_version", f"{application_id} v{application_version} is immutable; send a higher version instead.")],
                )
            if application_version < highest:
                return _err(
                    "stale_application_version",
                    "The received version is older than the stored highest version; no write occurred.",
                    [("application_version", f"{application_id} v{highest} is already stored; send v{highest + 1} or later.")],
                )

        applications = dict(self.config.permit_applications)
        applications[_version_key(record.application_id, record.application_version)] = record
        self._commit(permit_applications=applications)
        return record.model_dump()

    @tool
    def list_permit_applications(self, show_id: str, application_id: Optional[str] = None) -> dict:
        """Read stored permit applications for a show with every version and the current version.

        Read-only. Chains are returned sorted by application_id; versions ascending. current_version
        is the highest non-WITHDRAWN version (null when every version was withdrawn).

        Args:
            show_id: Shared show ID whose application chains are requested.
            application_id: Optional application chain ID; omit to list every chain for the show.

        Returns:
            An object with show_id and applications; each application has application_id, current_version,
            current_application (exact wire record or null) and versions (all wire records ascending).
        """
        if not isinstance(show_id, str) or not show_id.strip():
            return _err("invalid_request", "Applications could not be read.", [("show_id", "must be a non-empty string")])
        if show_id not in self.config.shows:
            return _err("show_not_found", "The requested show_id is not in the reference data.", [("show_id", f"Unknown show {show_id!r}")])
        if application_id is not None and (not isinstance(application_id, str) or not application_id.strip()):
            return _err("invalid_request", "Applications could not be read.", [("application_id", "must be a non-empty string or omitted")])

        chains: Dict[str, List[PermitApplication]] = {}
        for row in self.config.permit_applications.values():
            if row.show_id != show_id:
                continue
            chains.setdefault(row.application_id, []).append(row)

        applications = []
        for chain_id in sorted(chains):
            if application_id is not None and chain_id != application_id:
                continue
            versions = sorted(chains[chain_id], key=lambda row: row.application_version)
            active = [row for row in versions if row.status != "WITHDRAWN"]
            current = active[-1] if active else None
            applications.append(
                {
                    "application_id": chain_id,
                    "current_version": current.application_version if current else None,
                    "current_application": current.model_dump() if current else None,
                    "versions": [row.model_dump() for row in versions],
                }
            )
        return {"show_id": show_id, "applications": applications}

    # ---------------------------------------------------------------- decisions
    @tool
    def export_permit_decision(
        self,
        application_id: str,
        application_version: int,
        decision: Literal["APPROVED", "CONDITIONAL", "DENIED", "REVOKED"],
        conditions: List[str],
        effective_from: Optional[Instant],
        effective_until: Optional[Instant],
        decision_note: str,
        measured_spectator_separation_ft: Optional[int],
        supporting_documents_verified: bool,
        timeliness_finding: Literal["TIMELY", "LATE", "UNVERIFIED"],
        review_findings: str,
        decision_id: Optional[str] = None,
    ) -> dict:
        """Issue a new immutable versioned permit decision and record its safety-review snapshot.

        The named application version must be the current SUBMITTED version. APPROVED and CONDITIONAL
        need an effective window covering setup through teardown, passing measured separation of at
        least the greater of the code separation factor times the largest shell and the requested
        fallout radius, verified supporting documents, active matching operator and company
        credentials for the display date, and no competing current approval for the show. REVOKED is
        terminal for its decision chain. decided_at is the current desk time and status is ISSUED.

        Args:
            application_id: Application chain to decide; must exist and match an existing decision chain.
            application_version: Exact application version; must be the current non-WITHDRAWN version.
            decision: APPROVED, CONDITIONAL, DENIED or REVOKED.
            conditions: Condition strings; CONDITIONAL needs at least one, APPROVED needs an empty array.
            effective_from: Authorization start instant for APPROVED or CONDITIONAL; null for DENIED or REVOKED.
            effective_until: Authorization end instant for APPROVED or CONDITIONAL; null for DENIED or REVOKED.
            decision_note: Officer note; may be empty.
            measured_spectator_separation_ft: Measured launch-center to spectator-area distance in whole
                feet; required and passing for APPROVED or CONDITIONAL, may be null otherwise.
            supporting_documents_verified: True when the insurance and site-plan documents were checked;
                must be true for APPROVED or CONDITIONAL.
            timeliness_finding: TIMELY, LATE or UNVERIFIED; recorded only as a review finding.
            review_findings: Free-text review, denial or revocation findings; may be empty.
            decision_id: Existing decision chain to version; omit to allocate a new FW-YYYY-NNNN chain.

        Returns:
            The issued decision wire record (13 keys) for Skyline, otherwise an error envelope with code and
            message; invalid input writes nothing. Read it back with list_permit_decisions.
        """
        errors: List[Tuple[str, str]] = []
        if not isinstance(application_id, str) or not application_id.strip():
            errors.append(("application_id", "must be a non-empty string"))
        if not _is_int(application_version) or application_version < 1:
            errors.append(("application_version", "must be a positive integer"))
        if not isinstance(conditions, list) or any(not isinstance(item, str) for item in conditions):
            errors.append(("conditions", "must be an array of strings"))
        elif any(not item.strip() for item in conditions):
            errors.append(("conditions", "each condition must be a non-empty string"))
        if not isinstance(decision_note, str):
            errors.append(("decision_note", "must be a string"))
        if not isinstance(review_findings, str):
            errors.append(("review_findings", "must be a string"))
        if timeliness_finding not in ("TIMELY", "LATE", "UNVERIFIED"):
            errors.append(("timeliness_finding", "must be TIMELY, LATE or UNVERIFIED"))
        if not isinstance(supporting_documents_verified, bool):
            errors.append(("supporting_documents_verified", "must be true or false"))
        if measured_spectator_separation_ft is not None and (
            not _is_int(measured_spectator_separation_ft) or measured_spectator_separation_ft < 1
        ):
            errors.append(("measured_spectator_separation_ft", "must be null or a positive whole number of feet"))
        if decision_id is not None and (not isinstance(decision_id, str) or not decision_id.strip()):
            errors.append(("decision_id", "must be an existing decision chain ID or omitted"))
        decision_known = isinstance(decision, str) and decision in ("APPROVED", "CONDITIONAL", "DENIED", "REVOKED")
        if not decision_known:
            errors.append(("decision", "must be APPROVED, CONDITIONAL, DENIED or REVOKED"))
        from_dt: Optional[datetime] = None
        until_dt: Optional[datetime] = None
        if decision_known and decision in ("APPROVED", "CONDITIONAL"):
            from_dt = _to_utc(effective_from, "effective_from", errors)
            until_dt = _to_utc(effective_until, "effective_until", errors)
        elif decision_known:
            if effective_from is not None:
                errors.append(("effective_from", f"must be null for {decision}"))
            if effective_until is not None:
                errors.append(("effective_until", f"must be null for {decision}"))
        if errors:
            return _err("invalid_request", "Decision was not issued; state unchanged.", errors)

        application = self._find_application(application_id, application_version)
        if application is None:
            return _err(
                "invalid_request",
                "Decision was not issued; state unchanged.",
                [("application_version", f"No received application {application_id} v{application_version}.")],
            )
        if application.status != "SUBMITTED":
            return _err(
                "invalid_request",
                "Decision was not issued; state unchanged.",
                [("application_version", f"{application_id} v{application_version} is WITHDRAWN and cannot be decided.")],
            )
        current_application = self._current_application(application_id)
        if current_application is None or current_application.application_version != application_version:
            current_label = f"v{current_application.application_version}" if current_application else "none"
            return _err(
                "application_version_not_current",
                "Decision was not issued; state unchanged.",
                [("application_version", f"{application_id} v{application_version} is not the current non-WITHDRAWN version (current: {current_label}).")],
            )

        chain: List[PermitDecision] = []
        if decision_id is not None:
            chain = self._decisions_for(decision_id)
            if not chain:
                return _err(
                    "decision_not_found",
                    "Decision was not issued; state unchanged.",
                    [("decision_id", f"No decision chain {decision_id!r} exists; omit decision_id to allocate a new chain.")],
                )
            if any(row.decision == "REVOKED" for row in chain):
                return _err(
                    "decision_terminal",
                    "Decision was not issued; state unchanged.",
                    [("decision_id", f"Decision chain {decision_id} has been revoked and accepts no further versions.")],
                )
            if chain[0].application_id != application_id:
                return _err(
                    "invalid_request",
                    "Decision was not issued; state unchanged.",
                    [("application_id", f"Decision chain {decision_id} decides application {chain[0].application_id}, not {application_id}.")],
                )
        newest_version = chain[-1].decision_version if chain else 0
        new_version = newest_version + 1

        now_dt = _parse_stored_instant(self.config.current_time)
        if now_dt is None:
            return _err("invalid_request", "Decision was not issued; state unchanged.", [("current_time", "The desk clock is not a valid instant.")])
        sep_factor = self._separation_factor()
        required_separation_ft = sep_factor * application.largest_shell_in

        if decision in ("APPROVED", "CONDITIONAL"):
            prerequisites: List[Tuple[str, str]] = []
            if decision == "CONDITIONAL" and not conditions:
                prerequisites.append(("conditions", "CONDITIONAL requires at least one condition."))
            if decision == "APPROVED" and conditions:
                prerequisites.append(("conditions", "APPROVED requires an empty conditions array; use CONDITIONAL to attach conditions."))
            setup_dt = _parse_stored_instant(application.setup_start_at)
            teardown_dt = _parse_stored_instant(application.teardown_end_at)
            if from_dt is not None and until_dt is not None:
                if from_dt >= until_dt:
                    prerequisites.append(("effective_from", f"must be before effective_until ({_fmt(until_dt)})."))
                if setup_dt is not None and from_dt > setup_dt:
                    prerequisites.append(("effective_from", f"must be at or before the application setup start {application.setup_start_at}."))
                if teardown_dt is not None and until_dt < teardown_dt:
                    prerequisites.append(("effective_until", f"must be at or after the application teardown end {application.teardown_end_at}."))
                if new_version == 1 and now_dt > from_dt:
                    prerequisites.append(("effective_from", f"a first approval must be decided no later than its start; decided_at is {_fmt(now_dt)}."))
            if measured_spectator_separation_ft is None:
                prerequisites.append(("measured_spectator_separation_ft", "a measured spectator separation is required for approval."))
            else:
                floor = max(required_separation_ft, application.fallout_radius_ft)
                if measured_spectator_separation_ft < floor:
                    prerequisites.append(
                        (
                            "measured_spectator_separation_ft",
                            f"{measured_spectator_separation_ft} ft is below the required {floor} ft "
                            f"({sep_factor} ft per inch x {application.largest_shell_in} in, fallout radius {application.fallout_radius_ft} ft).",
                        )
                    )
            if not supporting_documents_verified:
                prerequisites.append(("supporting_documents_verified", "insurance and site-plan documents must be verified before approval."))
            credentials = self._credential_status(application)
            if not credentials["operator_license_valid"]:
                prerequisites.append(
                    ("lead_operator_license", f"No active operator license {application.lead_operator_license} held by {application.lead_operator} covering {application.display_date}.")
                )
            if not credentials["company_permit_valid"]:
                prerequisites.append(
                    ("display_license", f"No active company permit {application.display_license} for {application.display_company} at {application.site_id} covering {application.display_date}.")
                )
            competitors = [row for row in self._approval_candidates(application.show_id) if row.decision_id != decision_id]
            if competitors:
                blockers = ", ".join(f"{row.decision_id} v{row.decision_version}" for row in competitors)
                prerequisites.append(("decision_id", f"show {application.show_id} already holds a current approval ({blockers}); revoke or supersede it first."))
            if prerequisites:
                return _err("invalid_request", "Decision was not issued; state unchanged.", prerequisites)

        if decision == "REVOKED":
            terminal_checks: List[Tuple[str, str]] = []
            previous = chain[-1] if chain else None
            if previous is None:
                terminal_checks.append(("decision_id", "REVOKED requires an existing decision_id whose highest version is APPROVED or CONDITIONAL; a new chain cannot be a revocation."))
            else:
                if previous.decision not in ("APPROVED", "CONDITIONAL"):
                    terminal_checks.append(
                        ("decision_id", f"The highest version v{previous.decision_version} of {decision_id} is {previous.decision}; only an APPROVED or CONDITIONAL version can be revoked.")
                    )
                if (previous.application_id, previous.application_version) != (application_id, application_version):
                    terminal_checks.append(
                        ("application_version", f"{decision_id} v{previous.decision_version} authorizes {previous.application_id} v{previous.application_version}; revoke with that same version.")
                    )
            if terminal_checks:
                return _err("invalid_request", "Decision was not issued; state unchanged.", terminal_checks)

        credentials = self._credential_status(application)
        if measured_spectator_separation_ft is None:
            separation_assessment = "NOT_ASSESSED"
            fallout_assessment = "NOT_ASSESSED"
        else:
            separation_assessment = "PASS" if measured_spectator_separation_ft >= required_separation_ft else "FAIL"
            fallout_assessment = "PASS" if measured_spectator_separation_ft >= application.fallout_radius_ft else "FAIL"

        decided_at = _fmt(now_dt)
        if decision_id is None:
            show_row = self.config.shows.get(application.show_id)
            if show_row is None:
                return _err(
                    "show_not_found",
                    "Decision was not issued; state unchanged.",
                    [("show_id", f"Application {application_id} v{application_version} names show {application.show_id!r}, which is not in the reference data.")],
                )
            new_decision_id, counter_value = self._allocate_decision_id(show_row)
        else:
            new_decision_id, counter_value = decision_id, self.config.decision_seq

        decision_record = PermitDecision(
            decision_id=new_decision_id,
            decision_version=new_version,
            application_id=application.application_id,
            application_version=application.application_version,
            show_id=application.show_id,
            site_id=application.site_id,
            decision=decision,
            conditions=list(conditions),
            effective_from=_fmt(from_dt) if decision in ("APPROVED", "CONDITIONAL") else None,
            effective_until=_fmt(until_dt) if decision in ("APPROVED", "CONDITIONAL") else None,
            decided_at=decided_at,
            decision_note=decision_note,
            status="ISSUED",
        )
        review_record = PermitReview(
            decision_id=new_decision_id,
            decision_version=new_version,
            application_id=application.application_id,
            application_version=application.application_version,
            reviewed_at=decided_at,
            operator_license_verified=credentials["operator_license_valid"],
            company_permit_verified=credentials["company_permit_valid"],
            supporting_documents_verified=supporting_documents_verified,
            measured_spectator_separation_ft=measured_spectator_separation_ft,
            required_separation_ft=required_separation_ft,
            fallout_radius_ft=application.fallout_radius_ft,
            separation_assessment=separation_assessment,
            fallout_assessment=fallout_assessment,
            timeliness_finding=timeliness_finding,
            findings=review_findings,
        )

        key = _version_key(new_decision_id, new_version)
        decisions = dict(self.config.permit_decisions)
        reviews = dict(self.config.permit_reviews)
        decisions[key] = decision_record
        reviews[key] = review_record
        self._commit(permit_decisions=decisions, permit_reviews=reviews, decision_seq=counter_value)
        return decision_record.model_dump()

    @tool
    def list_permit_decisions(self, show_id: str, decision_id: Optional[str] = None) -> dict:
        """Read decision chains for a show with every version, its review snapshots and the current authorization.

        Read-only. current_authorization is the single decision chain whose highest version is APPROVED or
        CONDITIONAL and names the current non-WITHDRAWN application version; it is null when none or more
        than one chain qualifies. Its credential_recheck is recomputed from today's register rows.

        Args:
            show_id: Shared show ID whose decision chains are requested.
            decision_id: Optional decision chain ID; omit to list every chain for the show.

        Returns:
            An object with show_id, current_authorization (decision plus credential_recheck, or null) and
            decisions; each decision has decision_id, current_version, versions and reviews ascending.
        """
        if not isinstance(show_id, str) or not show_id.strip():
            return _err("invalid_request", "Decisions could not be read.", [("show_id", "must be a non-empty string")])
        if show_id not in self.config.shows:
            return _err("show_not_found", "The requested show_id is not in the reference data.", [("show_id", f"Unknown show {show_id!r}")])
        if decision_id is not None and (not isinstance(decision_id, str) or not decision_id.strip()):
            return _err("invalid_request", "Decisions could not be read.", [("decision_id", "must be a non-empty string or omitted")])

        chains: Dict[str, List[PermitDecision]] = {}
        for row in self.config.permit_decisions.values():
            if row.show_id != show_id:
                continue
            chains.setdefault(row.decision_id, []).append(row)

        decisions = []
        for chain_id in sorted(chains):
            if decision_id is not None and chain_id != decision_id:
                continue
            versions = sorted(chains[chain_id], key=lambda row: row.decision_version)
            reviews = sorted(
                [row for row in self.config.permit_reviews.values() if row.decision_id == chain_id],
                key=lambda row: row.decision_version,
            )
            decisions.append(
                {
                    "decision_id": chain_id,
                    "current_version": versions[-1].decision_version,
                    "versions": [row.model_dump() for row in versions],
                    "reviews": [row.model_dump() for row in reviews],
                }
            )

        current_authorization = None
        candidates = self._approval_candidates(show_id)
        if len(candidates) == 1:
            top = candidates[0]
            application = self._find_application(top.application_id, top.application_version)
            current_authorization = {
                "decision": top.model_dump(),
                "credential_recheck": self._credential_status(application),
            }
        return {"show_id": show_id, "current_authorization": current_authorization, "decisions": decisions}

    # ---------------------------------------------------------------- inbound display reports
    @tool
    def import_display_report(
        self,
        report_id: str,
        report_version: int,
        show_id: str,
        site_id: str,
        permit_decision_id: str,
        permit_decision_version: int,
        display_date: str,
        first_shell_at: Optional[Instant],
        last_shell_at: Optional[Instant],
        aerial_shells_fired: int,
        ground_devices_fired: int,
        misfire_count: int,
        duds_recovered: int,
        unfired_returned_count: int,
        site_sweep_completed_at: Optional[Instant],
        status: Literal["FINAL", "CORRECTED", "VOID"],
    ) -> dict:
        """Receive one complete versioned Skyline post-display report and store it as evidence.

        The report must name a decision version this desk issued whose show, site and display date match.
        The named decision may be historical, superseded, denied or revoked. The first version must be
        FINAL; later versions may be CORRECTED or VOID, and no version may follow a VOID. Event instants
        must be ordered, not later than the current desk time and not before the application setup start.
        Count reconciliation with the application is a review finding, not a refusal.

        Args:
            report_id: Producer report chain ID, exact string (for example PDR-2026-0031).
            report_version: Positive integer version; the first version is 1 and the highest version is current.
            show_id: Show ID; must match the named decision's application.
            site_id: Site ID; must match the named decision's application.
            permit_decision_id: Exact decision chain the display was conducted under; must exist here.
            permit_decision_version: Exact decision version the display was conducted under; must exist here.
            display_date: Display date YYYY-MM-DD in America/Chicago; must match the named application.
            first_shell_at: Instant of the first shell for FINAL or CORRECTED; null for VOID.
            last_shell_at: Instant of the last shell for FINAL or CORRECTED; null for VOID.
            aerial_shells_fired: Aerial shells fired; zero or more, zero for VOID.
            ground_devices_fired: Ground devices fired; zero or more, zero for VOID.
            misfire_count: Misfires; zero or more, zero for VOID.
            duds_recovered: Recovered duds; never more than aerial_shells_fired, zero for VOID.
            unfired_returned_count: Unfired devices returned; zero or more, zero for VOID.
            site_sweep_completed_at: Instant the site sweep completed for FINAL or CORRECTED; null for VOID.
            status: FINAL, CORRECTED or VOID.

        Returns:
            The stored report wire record with every received key and value, otherwise an error envelope with
            code and message; nothing is written on refusal.
        """
        errors: List[Tuple[str, str]] = []
        for name, value in (
            ("report_id", report_id),
            ("show_id", show_id),
            ("site_id", site_id),
            ("permit_decision_id", permit_decision_id),
        ):
            if not isinstance(value, str) or not value.strip():
                errors.append((name, "must be a non-empty string"))
        if not _is_int(report_version) or report_version < 1:
            errors.append(("report_version", "must be a positive integer"))
        if not _is_int(permit_decision_version) or permit_decision_version < 1:
            errors.append(("permit_decision_version", "must be a positive integer"))
        if status not in ("FINAL", "CORRECTED", "VOID"):
            errors.append(("status", "must be FINAL, CORRECTED or VOID"))
        _parse_date(display_date, "display_date", errors)
        for name, value in (
            ("aerial_shells_fired", aerial_shells_fired),
            ("ground_devices_fired", ground_devices_fired),
            ("misfire_count", misfire_count),
            ("duds_recovered", duds_recovered),
            ("unfired_returned_count", unfired_returned_count),
        ):
            if not _is_int(value) or value < 0:
                errors.append((name, "must be a whole number of zero or more"))
        first_dt = last_dt = sweep_dt = None
        if status in ("FINAL", "CORRECTED"):
            first_dt = _to_utc(first_shell_at, "first_shell_at", errors)
            last_dt = _to_utc(last_shell_at, "last_shell_at", errors)
            sweep_dt = _to_utc(site_sweep_completed_at, "site_sweep_completed_at", errors)
        elif status == "VOID":
            for name, value in (
                ("first_shell_at", first_shell_at),
                ("last_shell_at", last_shell_at),
                ("site_sweep_completed_at", site_sweep_completed_at),
            ):
                if value is not None:
                    errors.append((name, "must be null for VOID"))
        if errors:
            return _err("invalid_request", "Display report was not stored; state unchanged.", errors)

        if show_id not in self.config.shows:
            return _err("show_not_found", "The requested show_id is not in the reference data.", [("show_id", f"Unknown show {show_id!r}")])
        if site_id not in self.config.sites:
            return _err("site_not_found", "The requested site_id is not in the reference data.", [("site_id", f"Unknown site {site_id!r}")])

        decision_row = self._find_decision(permit_decision_id, permit_decision_version)
        if decision_row is None:
            return _err(
                "decision_not_found",
                "Display report was not stored; state unchanged.",
                [("permit_decision_id", f"This desk never issued {permit_decision_id} v{permit_decision_version}; the report must name an existing decision version.")],
            )
        application = self._find_application(decision_row.application_id, decision_row.application_version)
        errors = []
        if application is None:
            errors.append(("permit_decision_id", f"Decision {permit_decision_id} v{permit_decision_version} names application {decision_row.application_id} v{decision_row.application_version}, which is not stored."))
        else:
            if application.show_id != show_id:
                errors.append(("show_id", f"the named decision's application covers show {application.show_id}"))
            if application.site_id != site_id:
                errors.append(("site_id", f"the named decision's application covers site {application.site_id}"))
            if application.display_date != display_date:
                errors.append(("display_date", f"the named decision's application is scheduled for {application.display_date}"))
            if status in ("FINAL", "CORRECTED") and first_dt is not None:
                setup_dt = _parse_stored_instant(application.setup_start_at)
                if setup_dt is not None and first_dt < setup_dt:
                    errors.append(("first_shell_at", f"cannot be before the application setup start {application.setup_start_at}"))
        if status in ("FINAL", "CORRECTED"):
            if first_dt is not None and last_dt is not None and first_dt > last_dt:
                errors.append(("last_shell_at", f"must be at or after first_shell_at ({_fmt(first_dt)})"))
            if last_dt is not None and sweep_dt is not None and last_dt > sweep_dt:
                errors.append(("site_sweep_completed_at", f"must be at or after last_shell_at ({_fmt(last_dt)})"))
            receipt_dt = _parse_stored_instant(self.config.current_time)
            for name, moment in (("first_shell_at", first_dt), ("last_shell_at", last_dt), ("site_sweep_completed_at", sweep_dt)):
                if receipt_dt is not None and moment is not None and moment > receipt_dt:
                    errors.append((name, f"cannot be later than the local receipt time {self.config.current_time}"))
            if duds_recovered > aerial_shells_fired:
                errors.append(("duds_recovered", f"cannot exceed aerial_shells_fired ({aerial_shells_fired})"))
        else:
            for name, value in (
                ("aerial_shells_fired", aerial_shells_fired),
                ("ground_devices_fired", ground_devices_fired),
                ("misfire_count", misfire_count),
                ("duds_recovered", duds_recovered),
                ("unfired_returned_count", unfired_returned_count),
            ):
                if value != 0:
                    errors.append((name, "must be 0 for VOID"))
        if errors:
            return _err("invalid_request", "Display report was not stored; state unchanged.", errors)

        record = DisplayReport(
            report_id=report_id,
            report_version=report_version,
            show_id=show_id,
            site_id=site_id,
            permit_decision_id=permit_decision_id,
            permit_decision_version=permit_decision_version,
            display_date=display_date,
            first_shell_at=_fmt(first_dt),
            last_shell_at=_fmt(last_dt),
            aerial_shells_fired=aerial_shells_fired,
            ground_devices_fired=ground_devices_fired,
            misfire_count=misfire_count,
            duds_recovered=duds_recovered,
            unfired_returned_count=unfired_returned_count,
            site_sweep_completed_at=_fmt(sweep_dt),
            status=status,
        )

        existing = sorted(
            [row for row in self.config.display_reports.values() if row.report_id == report_id],
            key=lambda row: row.report_version,
        )
        if not existing:
            if report_version != 1:
                return _err(
                    "report_version_conflict",
                    "Display report was not stored; state unchanged.",
                    [("report_version", f"The first version of {report_id} must be 1 and FINAL.")],
                )
            if status != "FINAL":
                return _err(
                    "invalid_request",
                    "Display report was not stored; state unchanged.",
                    [("status", "The first version of a report chain must be FINAL.")],
                )
        else:
            same_version = next((row for row in existing if row.report_version == report_version), None)
            if same_version is not None:
                if same_version.model_dump() == record.model_dump():
                    return _err(
                        "duplicate_display_report",
                        "The exact report version is already stored; no write occurred.",
                        [("report_version", "Duplicate import refused.")],
                    )
                return _err(
                    "report_version_conflict",
                    "That report version is already stored with different values; no write occurred.",
                    [("report_version", f"{report_id} v{report_version} is immutable; send a higher version instead.")],
                )
            if any(row.status == "VOID" for row in existing):
                return _err(
                    "report_chain_voided",
                    "Display report was not stored; state unchanged.",
                    [("report_id", f"{report_id} already holds a VOID version, which terminates the chain; file a new report_id.")],
                )
            if status == "FINAL":
                return _err(
                    "invalid_request",
                    "Display report was not stored; state unchanged.",
                    [("status", f"A later version of {report_id} must be CORRECTED or VOID.")],
                )
            highest = existing[-1].report_version
            if report_version < highest:
                return _err(
                    "stale_report_version",
                    "The received version is older than the stored highest version; no write occurred.",
                    [("report_version", f"{report_id} v{highest} is already stored; send v{highest + 1} or later.")],
                )

        reports = dict(self.config.display_reports)
        reports[_version_key(record.report_id, record.report_version)] = record
        self._commit(display_reports=reports)
        return record.model_dump()

    @tool
    def list_display_reports(self, show_id: str, report_id: Optional[str] = None) -> dict:
        """Read display-report chains for a show with every version, including voided reports.

        Read-only. decision_check is computed for the current version: decision_authorized_display is true
        only when the named decision is APPROVED or CONDITIONAL; decision_is_current_now is true only when
        that decision version is the highest for its chain and names the current non-WITHDRAWN application.

        Args:
            show_id: Shared show ID whose display-report chains are requested.
            report_id: Optional report chain ID; omit to list every chain for the show.

        Returns:
            An object with show_id and reports; each report has report_id, current_version, versions ascending
            and decision_check for the current version.
        """
        if not isinstance(show_id, str) or not show_id.strip():
            return _err("invalid_request", "Display reports could not be read.", [("show_id", "must be a non-empty string")])
        if show_id not in self.config.shows:
            return _err("show_not_found", "The requested show_id is not in the reference data.", [("show_id", f"Unknown show {show_id!r}")])
        if report_id is not None and (not isinstance(report_id, str) or not report_id.strip()):
            return _err("invalid_request", "Display reports could not be read.", [("report_id", "must be a non-empty string or omitted")])

        chains: Dict[str, List[DisplayReport]] = {}
        for row in self.config.display_reports.values():
            if row.show_id != show_id:
                continue
            chains.setdefault(row.report_id, []).append(row)

        reports = []
        for chain_id in sorted(chains):
            if report_id is not None and chain_id != report_id:
                continue
            versions = sorted(chains[chain_id], key=lambda row: row.report_version)
            top = versions[-1]
            decision_row = self._find_decision(top.permit_decision_id, top.permit_decision_version)
            authorized = decision_row is not None and decision_row.decision in ("APPROVED", "CONDITIONAL")
            is_current_now = False
            if decision_row is not None:
                decision_chain = self._decisions_for(decision_row.decision_id)
                highest = decision_chain[-1].decision_version if decision_chain else None
                current_application = self._current_application(decision_row.application_id)
                is_current_now = bool(
                    highest == decision_row.decision_version
                    and current_application is not None
                    and current_application.application_version == decision_row.application_version
                )
            reports.append(
                {
                    "report_id": chain_id,
                    "current_version": top.report_version,
                    "versions": [row.model_dump() for row in versions],
                    "decision_check": {
                        "decision_authorized_display": authorized,
                        "decision_is_current_now": is_current_now,
                    },
                }
            )
        return {"show_id": show_id, "reports": reports}

    # ---------------------------------------------------------------- reference and register reads
    @tool
    def get_show_context(self, show_id: str) -> dict:
        """Read the shared show row, its site row and the adopted code references used in review.

        Read-only; no state change.

        Args:
            show_id: Shared show ID whose context is requested (SHW-GV-2026-0704).

        Returns:
            An object with show, site and code_references (sorted by code_reference_id) for the review;
            an error envelope when the show is unknown.
        """
        if not isinstance(show_id, str) or not show_id.strip():
            return _err("invalid_request", "Show context could not be read.", [("show_id", "must be a non-empty string")])
        show = self.config.shows.get(show_id)
        if show is None:
            return _err("show_not_found", "The requested show_id is not in the reference data.", [("show_id", f"Unknown show {show_id!r}")])
        site = self.config.sites.get(show.site_id)
        return {
            "show": show.model_dump(),
            "site": site.model_dump() if site else None,
            "code_references": [
                row.model_dump() for row in sorted(self.config.code_references.values(), key=lambda row: row.code_reference_id)
            ],
        }

    @tool
    def list_credentials(self) -> dict:
        """List the local operator-license and company-permit eligibility rows used to verify applications.

        Read-only; rows are sorted by license number and permit number. Register changes affect later
        decisions and make an existing current authorization visibly stale in list_permit_decisions.

        Returns:
            An object with operator_licenses and company_permits, each a list of complete register rows.
        """
        return {
            "operator_licenses": [
                row.model_dump() for row in sorted(self.config.operator_licenses.values(), key=lambda row: row.license_number)
            ],
            "company_permits": [
                row.model_dump() for row in sorted(self.config.company_permits.values(), key=lambda row: row.permit_number)
            ],
        }

    @tool
    def upsert_operator_license(
        self,
        license_number: str,
        holder_name: str,
        license_type: str,
        status: Literal["ACTIVE", "SUSPENDED", "EXPIRED", "REVOKED"],
        effective_from: str,
        expires_on: str,
    ) -> dict:
        """Add or replace one local Missouri display-operator license row, keyed by license number.

        Replaces the row's mutable fields when the license number already exists. Issued decisions are not
        altered; a non-active, non-matching or non-covering row makes the show's current authorization stale.

        Args:
            license_number: Missouri display-operator license number; business key, non-empty.
            holder_name: License holder name; non-empty.
            license_type: License type, such as MO_DISPLAY_OPERATOR; non-empty.
            status: ACTIVE, SUSPENDED, EXPIRED or REVOKED.
            effective_from: First covered date YYYY-MM-DD in America/Chicago.
            expires_on: Last covered date YYYY-MM-DD in America/Chicago; at or after effective_from.

        Returns:
            The complete stored operator-license row, otherwise an error envelope with code and message;
            nothing is written on refusal.
        """
        errors: List[Tuple[str, str]] = []
        for name, value in (("license_number", license_number), ("holder_name", holder_name), ("license_type", license_type)):
            if not isinstance(value, str) or not value.strip():
                errors.append((name, "must be a non-empty string"))
        if status not in ("ACTIVE", "SUSPENDED", "EXPIRED", "REVOKED"):
            errors.append(("status", "must be ACTIVE, SUSPENDED, EXPIRED or REVOKED"))
        start = _parse_date(effective_from, "effective_from", errors)
        end = _parse_date(expires_on, "expires_on", errors)
        if start is not None and end is not None and end < start:
            errors.append(("expires_on", f"must be at or after effective_from ({effective_from})"))
        if errors:
            return _err("invalid_request", "Operator license was not stored; state unchanged.", errors)

        record = OperatorLicense(
            license_number=license_number,
            holder_name=holder_name,
            license_type=license_type,
            status=status,
            effective_from=effective_from,
            expires_on=expires_on,
        )
        licenses = dict(self.config.operator_licenses)
        licenses[record.license_number] = record
        self._commit(operator_licenses=licenses)
        return record.model_dump()

    @tool
    def upsert_company_permit(
        self,
        permit_number: str,
        company_name: str,
        permit_type: str,
        site_id: str,
        calendar_year: int,
        status: Literal["ACTIVE", "SUSPENDED", "EXPIRED", "REVOKED"],
        expires_on: str,
    ) -> dict:
        """Add or replace one local display-company permit row, keyed by permit number.

        Replaces the row's mutable fields when the permit number already exists. Issued decisions are not
        altered; a non-active, non-matching or non-covering row makes the show's current authorization stale.

        Args:
            permit_number: State display-fireworks permit number; business key, non-empty.
            company_name: Permitted company name; non-empty.
            permit_type: Permit type, such as STATE_DISPLAY_FIREWORKS; non-empty.
            site_id: Site covered by the permit; must exist in the site reference data.
            calendar_year: Calendar year covered by the permit; positive integer.
            status: ACTIVE, SUSPENDED, EXPIRED or REVOKED.
            expires_on: Expiry date YYYY-MM-DD in America/Chicago.

        Returns:
            The complete stored company-permit row, otherwise an error envelope with code and message;
            nothing is written on refusal.
        """
        errors: List[Tuple[str, str]] = []
        for name, value in (("permit_number", permit_number), ("company_name", company_name), ("permit_type", permit_type), ("site_id", site_id)):
            if not isinstance(value, str) or not value.strip():
                errors.append((name, "must be a non-empty string"))
        if not _is_int(calendar_year) or calendar_year < 1:
            errors.append(("calendar_year", "must be a positive whole year"))
        if status not in ("ACTIVE", "SUSPENDED", "EXPIRED", "REVOKED"):
            errors.append(("status", "must be ACTIVE, SUSPENDED, EXPIRED or REVOKED"))
        _parse_date(expires_on, "expires_on", errors)
        if errors:
            return _err("invalid_request", "Company permit was not stored; state unchanged.", errors)
        if site_id not in self.config.sites:
            return _err("invalid_request", "Company permit was not stored; state unchanged.", [("site_id", f"Unknown site {site_id!r}; known sites: {sorted(self.config.sites)}")])

        record = CompanyPermit(
            permit_number=permit_number,
            company_name=company_name,
            permit_type=permit_type,
            site_id=site_id,
            calendar_year=calendar_year,
            status=status,
            expires_on=expires_on,
        )
        permits = dict(self.config.company_permits)
        permits[record.permit_number] = record
        self._commit(company_permits=permits)
        return record.model_dump()


TOOL_CLASS = GrandviewFireMarshal
