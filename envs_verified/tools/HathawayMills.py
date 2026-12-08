"""Hathaway Mills LLC project-manager console for the 2026 Hathaway Mill redevelopment.

Project HMR-2026, site SITE-HMR-14, 14 Hathaway Street, Fall River, Massachusetts.
The console drafts and versions the demolition permit application, abatement work order
and demolition completion notice, and imports the city's versioned permit decision,
Bayside's abatement completion and the city's final inspection result.
"""

import re
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

NY_TZ = ZoneInfo("America/New_York")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_VKEY_SEP = "::v"

DateStr = Annotated[str, Field(json_schema_extra={"format": "date"})]
DateTimeStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]

APPLICATION_STATUSES = ("SUBMITTED", "WITHDRAWN")
DECISION_STATUSES = ("APPROVED", "CONDITIONAL", "DENIED", "WITHDRAWN")
WORK_ORDER_STATUSES = ("ISSUED", "CANCELLED")
COMPLETION_STATUSES = ("COMPLETE", "CORRECTED")
NOTICE_STATUSES = ("SUBMITTED", "CORRECTED")
INSPECTION_STATUSES = ("PASS", "FAIL", "WITHDRAWN")
DRAFT_TYPES = (
    "DEMOLITION_PERMIT_APPLICATION",
    "ABATEMENT_WORK_ORDER",
    "DEMOLITION_COMPLETION_NOTICE",
)


# ---------------------------------------------------------------------------
# Refusal plumbing and argument helpers
# ---------------------------------------------------------------------------

class _Refusal(Exception):
    """Controlled business refusal carrying the shared error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        payload = {"code": self.code, "message": self.message}
        if self.field is not None:
            payload["field"] = self.field
        return {"error": payload}


def _require_str(value, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("INVALID_TYPE", f"{field} must be a string.", field)
    if value == "":
        raise _Refusal("INVALID_VALUE", f"{field} must not be empty.", field)
    return value


def _require_text(value, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("INVALID_TYPE", f"{field} must be a string.", field)
    return value


def _require_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("INVALID_TYPE", f"{field} must be a boolean.", field)
    return value


def _require_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_TYPE", f"{field} must be an integer.", field)
    if minimum is not None and value < minimum:
        raise _Refusal("INVALID_VALUE", f"{field} must be an integer >= {minimum}.", field)
    return value


def _require_choice(value, choices, field: str) -> str:
    if not isinstance(value, str) or value not in choices:
        raise _Refusal(
            "INVALID_VALUE",
            f"{field} must be one of {', '.join(choices)}.",
            field,
        )
    return value


def _require_str_list(value, field: str) -> List[str]:
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise _Refusal("INVALID_TYPE", f"{field} must be an array of strings.", field)
    return list(value)


def _parse_date(value, field: str) -> date:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        raise _Refusal(
            "INVALID_DATE",
            f"{field} must be a calendar date in YYYY-MM-DD format.",
            field,
        )
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise _Refusal("INVALID_DATE", f"{field} is not a real calendar date.", field)


def _parse_instant(value, field: str) -> datetime:
    if not isinstance(value, str) or value == "":
        raise _Refusal(
            "INVALID_INSTANT",
            f"{field} must be a timezone-aware ISO-8601 instant string.",
            field,
        )
    text = value
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            "INVALID_INSTANT",
            f"{field} must be a timezone-aware ISO-8601 instant such as 2026-04-07T14:30:00Z.",
            field,
        )
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise _Refusal(
            "INVALID_INSTANT",
            f"{field} must include a timezone offset such as Z or -04:00.",
            field,
        )
    return parsed


def _fmt_instant(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _vkey(business_id: str, version: int) -> str:
    return f"{business_id}{_VKEY_SEP}{version}"


def _chain(store: Dict[str, dict], id_field: str, business_id: str) -> List[dict]:
    rows = [row for row in store.values() if row.get(id_field) == business_id]
    rows.sort(key=lambda row: row.get("version") or 0)
    return rows


def _current_versions(store: Dict[str, dict], id_field: str) -> Dict[str, int]:
    current: Dict[str, int] = {}
    for row in store.values():
        bid = row.get(id_field)
        ver = row.get("version") or 0
        if bid is None:
            continue
        if ver > current.get(bid, 0):
            current[bid] = ver
    return current


def _next_id(prefix: str, taken) -> str:
    pattern = re.compile(r"^" + re.escape(prefix) + r"-(\d+)$")
    highest = 0
    for value in taken:
        if not isinstance(value, str):
            continue
        match = pattern.match(value)
        if match:
            highest = max(highest, int(match.group(1)))
    candidate = highest + 1
    taken_set = set(taken)
    while True:
        text = f"{prefix}-{candidate:04d}"
        if text not in taken_set:
            return text
        candidate += 1


def _check_import_sequence(chain: List[dict], business_id: str, version: int,
                           supersedes_version: Optional[int], label: str,
                           terminal_status: str) -> str:
    """Return 'duplicate' when (id, version) is already stored, else 'new'."""
    for row in chain:
        if row["version"] == version:
            return "duplicate"
    if chain:
        current = chain[-1]
        if current.get("status") == terminal_status:
            raise _Refusal(
                "TERMINAL_RECORD",
                f"{label} {business_id} version {current['version']} is {terminal_status} and cannot be superseded; a new business ID is required.",
                "version",
            )
        expected = current["version"] + 1
        if version != expected:
            raise _Refusal(
                "VERSION_SEQUENCE",
                f"{label} {business_id} has current version {current['version']}; the next imported version must be {expected}.",
                "version",
            )
        if supersedes_version != current["version"]:
            raise _Refusal(
                "VERSION_SEQUENCE",
                f"{label} {business_id} version {version} must set supersedes_version to {current['version']}.",
                "supersedes_version",
            )
    else:
        if version != 1:
            raise _Refusal(
                "VERSION_SEQUENCE",
                f"{label} {business_id} has no stored versions; the first imported version must be 1 with supersedes_version null.",
                "version",
            )
        if supersedes_version is not None:
            raise _Refusal(
                "VERSION_SEQUENCE",
                f"{label} {business_id} version 1 must set supersedes_version to null.",
                "supersedes_version",
            )
    return "new"


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------

class ProjectSite(BaseModel):
    project_id: str = Field(default="HMR-2026", description="Project business ID; fixed value HMR-2026.")
    project_name: str = Field(default="2026 Hathaway Mill Redevelopment", description="Human-readable project name.")
    site_id: str = Field(default="SITE-HMR-14", description="Site business ID; fixed value SITE-HMR-14.")
    address_line1: str = Field(default="14 Hathaway Street", description="Street address of the site.")
    city: str = Field(default="Fall River", description="Municipality of the site.")
    county: str = Field(default="Bristol", description="County of the site.")
    state: str = Field(default="MA", description="State abbreviation of the site.")
    country: str = Field(default="United States", description="Country of the site.")
    time_zone: str = Field(default="America/New_York", description="IANA time zone used for every calendar-date comparison.")
    owner_party_id: str = Field(default="OWN-0014", description="Owner party ID; Hathaway Mills LLC.")
    abatement_contractor_party_id: str = Field(default="ABT-0007", description="Abatement contractor party ID; Bayside Abatement Inc.")
    laboratory_id: str = Field(default="LAB-0142", description="Laboratory reference ID; Harbor Analytical Laboratories.")
    ahj_id: str = Field(default="AHJ-FRB", description="City permit authority ID; City of Fall River Building Department.")
    state_agency_id: str = Field(default="MADEP-ASB", description="State asbestos-program authority ID; MassDEP Asbestos Program.")


class DemolitionPermitApplicationDraft(BaseModel):
    application_id: str = Field(description="Business ID of the draft application, DPA-2026-####.")
    project_id: str = Field(description="Project ID; must be HMR-2026.")
    site_id: str = Field(description="Site ID; must be SITE-HMR-14.")
    applicant_party_id: str = Field(description="Applicant party ID; must be OWN-0014.")
    scope: str = Field(description="Free-string scope of the demolition application.")
    abatement_required: bool = Field(default=True, description="Whether regulated abatement is required before demolition.")
    planned_demolition_start_date: str = Field(description="Planned demolition start calendar date, YYYY-MM-DD in America/New_York.")
    planned_demolition_end_date: str = Field(description="Planned demolition end calendar date, YYYY-MM-DD; not before the start date.")
    dirty: bool = Field(default=True, description="True while the draft has unsent changes; export requires true and resets it to false.")


class DemolitionPermitApplication(BaseModel):
    application_id: str = Field(description="Business ID shared by all versions of the application.")
    version: int = Field(ge=1, description="Integer version starting at 1; highest version is current.")
    supersedes_version: Optional[int] = Field(default=None, description="Prior version superseded by this version; null on version 1.")
    status: Literal["SUBMITTED", "WITHDRAWN"] = Field(description="SUBMITTED or WITHDRAWN.")
    project_id: str = Field(description="Project ID; HMR-2026.")
    site_id: str = Field(description="Site ID; SITE-HMR-14.")
    applicant_party_id: str = Field(description="Applicant party ID; OWN-0014.")
    scope: str = Field(description="Free-string demolition scope.")
    abatement_required: bool = Field(description="Whether regulated abatement is required before demolition.")
    planned_demolition_start_date: str = Field(description="Planned demolition start calendar date in America/New_York.")
    planned_demolition_end_date: str = Field(description="Planned demolition end calendar date in America/New_York.")
    submitted_at: str = Field(description="Timezone-aware instant assigned at export; not caller-supplied.")


class DemolitionPermitDecision(BaseModel):
    decision_id: str = Field(description="Decision business ID; all versions share it.")
    version: int = Field(ge=1, description="Integer version starting at 1; highest version is current.")
    supersedes_version: Optional[int] = Field(default=None, description="Prior version superseded; null on version 1.")
    status: Literal["APPROVED", "CONDITIONAL", "DENIED", "WITHDRAWN"] = Field(description="APPROVED, CONDITIONAL, DENIED or WITHDRAWN.")
    application_id: str = Field(description="Application business ID cited by the decision.")
    application_version: int = Field(ge=1, description="Exact application version cited by the decision.")
    project_id: str = Field(description="Project ID; HMR-2026.")
    site_id: str = Field(description="Site ID; SITE-HMR-14.")
    permit_number: str = Field(description="City permit number as an ordinary string.")
    issued_at: str = Field(description="Timezone-aware issuance instant.")
    valid_from: str = Field(description="First valid calendar date in America/New_York.")
    valid_through: str = Field(description="Last valid calendar date in America/New_York.")
    conditions: List[str] = Field(default_factory=list, description="Array of condition strings; empty when none.")


class AbatementWorkOrderDraft(BaseModel):
    work_order_id: str = Field(description="Business ID of the draft work order, AWO-2026-####.")
    project_id: str = Field(description="Project ID; must be HMR-2026.")
    site_id: str = Field(description="Site ID; must be SITE-HMR-14.")
    owner_party_id: str = Field(description="Owner party ID; must be OWN-0014.")
    contractor_party_id: str = Field(description="Abatement contractor ID; must be ABT-0007.")
    permit_decision_id: Optional[str] = Field(default=None, description="Permit decision ID to cite; stored unvalidated until export.")
    permit_decision_version: Optional[int] = Field(default=None, description="Exact permit decision version to cite; stored unvalidated until export.")
    scope: str = Field(description="Free-string abatement scope.")
    work_start_date: str = Field(description="Work start calendar date in America/New_York.")
    work_end_date: str = Field(description="Work end calendar date in America/New_York; not before the start date.")
    notification_required: bool = Field(default=True, description="Whether a state abatement notification is required.")
    dirty: bool = Field(default=True, description="True while the draft has unsent changes; export requires true and resets it to false.")


class AbatementWorkOrder(BaseModel):
    work_order_id: str = Field(description="Business ID shared by all versions of the work order.")
    version: int = Field(ge=1, description="Integer version starting at 1; highest version is current.")
    supersedes_version: Optional[int] = Field(default=None, description="Prior version superseded; null on version 1.")
    status: Literal["ISSUED", "CANCELLED"] = Field(description="ISSUED or CANCELLED.")
    project_id: str = Field(description="Project ID; HMR-2026.")
    site_id: str = Field(description="Site ID; SITE-HMR-14.")
    owner_party_id: str = Field(description="Owner party ID; OWN-0014.")
    contractor_party_id: str = Field(description="Abatement contractor ID; ABT-0007.")
    permit_decision_id: str = Field(description="Exact permit decision ID cited by the work order.")
    permit_decision_version: int = Field(ge=1, description="Exact permit decision version cited by the work order.")
    scope: str = Field(description="Free-string abatement scope.")
    work_start_date: str = Field(description="Work start calendar date in America/New_York.")
    work_end_date: str = Field(description="Work end calendar date in America/New_York.")
    notification_required: bool = Field(description="Whether a state abatement notification is required.")
    issued_at: str = Field(description="Timezone-aware issuance instant assigned at export.")


class AbatementCompletion(BaseModel):
    completion_id: str = Field(description="Completion business ID; all versions share it.")
    version: int = Field(ge=1, description="Integer version starting at 1; highest version is current.")
    supersedes_version: Optional[int] = Field(default=None, description="Prior version superseded; null on version 1.")
    status: Literal["COMPLETE", "CORRECTED"] = Field(description="COMPLETE or CORRECTED.")
    work_order_id: str = Field(description="Work order business ID cited by the completion.")
    work_order_version: int = Field(ge=1, description="Exact work order version cited by the completion; may be superseded.")
    contractor_party_id: str = Field(description="Abatement contractor ID; ABT-0007.")
    clearance_report_id: str = Field(description="Laboratory clearance report business ID cited by the completion.")
    clearance_report_version: int = Field(ge=1, description="Exact clearance report version cited by the completion.")
    completed_at: str = Field(description="Timezone-aware abatement completion instant.")
    waste_manifest_count: int = Field(ge=0, description="Integer count of waste manifests; >=0.")
    site_id: str = Field(description="Site ID; SITE-HMR-14.")


class DemolitionCompletionNoticeDraft(BaseModel):
    notice_id: str = Field(description="Business ID of the draft notice, DCN-2026-####.")
    project_id: str = Field(description="Project ID; must be HMR-2026.")
    site_id: str = Field(description="Site ID; must be SITE-HMR-14.")
    permit_decision_id: str = Field(description="Permit decision ID to cite; stored unvalidated until export.")
    permit_decision_version: int = Field(ge=1, description="Exact permit decision version to cite; stored unvalidated until export.")
    abatement_completion_id: str = Field(description="Abatement completion ID to cite; stored unvalidated until export.")
    abatement_completion_version: int = Field(ge=1, description="Exact abatement completion version to cite; stored unvalidated until export.")
    completed_at: str = Field(description="Timezone-aware demolition completion instant claimed by the notice.")
    debris_disposal_receipt_count: int = Field(ge=0, description="Integer count of debris-disposal receipts; >=0.")
    dirty: bool = Field(default=True, description="True while the draft has unsent changes; export requires true and resets it to false.")


class DemolitionCompletionNotice(BaseModel):
    notice_id: str = Field(description="Business ID shared by all versions of the notice.")
    version: int = Field(ge=1, description="Integer version starting at 1; highest version is current.")
    supersedes_version: Optional[int] = Field(default=None, description="Prior version superseded; null on version 1.")
    status: Literal["SUBMITTED", "CORRECTED"] = Field(description="SUBMITTED or CORRECTED.")
    project_id: str = Field(description="Project ID; HMR-2026.")
    site_id: str = Field(description="Site ID; SITE-HMR-14.")
    permit_decision_id: str = Field(description="Exact permit decision ID cited by the notice.")
    permit_decision_version: int = Field(ge=1, description="Exact permit decision version cited by the notice.")
    abatement_completion_id: str = Field(description="Exact abatement completion ID cited by the notice.")
    abatement_completion_version: int = Field(ge=1, description="Exact abatement completion version cited by the notice.")
    completed_at: str = Field(description="Timezone-aware demolition completion instant.")
    debris_disposal_receipt_count: int = Field(ge=0, description="Integer count of debris-disposal receipts; >=0.")
    submitted_at: str = Field(description="Timezone-aware submission instant assigned at export.")


class DemolitionInspectionResult(BaseModel):
    inspection_id: str = Field(description="Inspection business ID; all versions share it.")
    version: int = Field(ge=1, description="Integer version starting at 1; highest version is current.")
    supersedes_version: Optional[int] = Field(default=None, description="Prior version superseded; null on version 1.")
    status: Literal["PASS", "FAIL", "WITHDRAWN"] = Field(description="PASS, FAIL or WITHDRAWN.")
    notice_id: str = Field(description="Completion notice business ID cited by the inspection.")
    notice_version: int = Field(ge=1, description="Exact completion notice version cited by the inspection.")
    permit_decision_id: str = Field(description="Permit decision ID cited by the inspection; must match the notice citation.")
    permit_decision_version: int = Field(ge=1, description="Permit decision version cited by the inspection; must match the notice citation.")
    inspected_at: str = Field(description="Timezone-aware inspection instant.")
    findings: List[str] = Field(default_factory=list, description="Array of finding strings; empty when none.")
    certificate_number: str = Field(default="", description="Ordinary certificate string; non-empty for PASS.")
    site_id: str = Field(description="Site ID; SITE-HMR-14.")


def _opening_application_drafts() -> Dict[str, DemolitionPermitApplicationDraft]:
    draft = DemolitionPermitApplicationDraft(
        application_id="DPA-2026-0014",
        project_id="HMR-2026",
        site_id="SITE-HMR-14",
        applicant_party_id="OWN-0014",
        scope="PARTIAL_DEMOLITION",
        abatement_required=True,
        planned_demolition_start_date="2026-05-18",
        planned_demolition_end_date="2026-06-19",
        dirty=True,
    )
    return {draft.application_id: draft}


def _opening_work_order_drafts() -> Dict[str, AbatementWorkOrderDraft]:
    draft = AbatementWorkOrderDraft(
        work_order_id="AWO-2026-0007",
        project_id="HMR-2026",
        site_id="SITE-HMR-14",
        owner_party_id="OWN-0014",
        contractor_party_id="ABT-0007",
        permit_decision_id="DP-2026-0014",
        permit_decision_version=1,
        scope="REMOVE_FLOOR_TILE_MASTIC_AND_PIPE_INSULATION",
        work_start_date="2026-05-04",
        work_end_date="2026-05-15",
        notification_required=True,
        dirty=True,
    )
    return {draft.work_order_id: draft}


class MainModel(BaseModel):
    current_time: str = Field(default="2026-04-06T13:00:00+00:00", description="Current timezone-aware instant used for every event stamp and instant comparison.")
    project_site: ProjectSite = Field(default_factory=ProjectSite, description="Fixed project, site and party reference record.")
    application_drafts: Dict[str, DemolitionPermitApplicationDraft] = Field(default_factory=_opening_application_drafts, description="Unsent demolition permit application drafts keyed by application_id.")
    applications: Dict[str, DemolitionPermitApplication] = Field(default_factory=dict, description="Exported demolition permit application versions keyed by application_id and version.")
    decisions: Dict[str, DemolitionPermitDecision] = Field(default_factory=dict, description="Imported city permit decision versions keyed by decision_id and version.")
    work_order_drafts: Dict[str, AbatementWorkOrderDraft] = Field(default_factory=_opening_work_order_drafts, description="Unsent abatement work order drafts keyed by work_order_id.")
    work_orders: Dict[str, AbatementWorkOrder] = Field(default_factory=dict, description="Exported abatement work order versions keyed by work_order_id and version.")
    abatement_completions: Dict[str, AbatementCompletion] = Field(default_factory=dict, description="Imported abatement completion versions keyed by completion_id and version.")
    notice_drafts: Dict[str, DemolitionCompletionNoticeDraft] = Field(default_factory=dict, description="Unsent demolition completion notice drafts keyed by notice_id.")
    notices: Dict[str, DemolitionCompletionNotice] = Field(default_factory=dict, description="Exported demolition completion notice versions keyed by notice_id and version.")
    inspections: Dict[str, DemolitionInspectionResult] = Field(default_factory=dict, description="Imported city final inspection result versions keyed by inspection_id and version.")


AUTHORING_POLICY = {
    "seed": [
        "/project_site",
        "/application_drafts",
        "/applications",
        "/work_order_drafts",
        "/work_orders",
        "/notice_drafts",
        "/notices",
        "/decisions",
        "/abatement_completions",
        "/inspections",
    ],
    "advance": [
        "/decisions",
        "/abatement_completions",
        "/inspections",
    ],
    "protected": [
        "/project_site/project_id",
        "/project_site/site_id",
        "/project_site/owner_party_id",
        "/project_site/abatement_contractor_party_id",
        "/project_site/laboratory_id",
        "/project_site/ahj_id",
        "/project_site/state_agency_id",
        "/applications/*/application_id",
        "/applications/*/version",
        "/applications/*/supersedes_version",
        "/applications/*/submitted_at",
        "/work_orders/*/work_order_id",
        "/work_orders/*/version",
        "/work_orders/*/supersedes_version",
        "/work_orders/*/issued_at",
        "/notices/*/notice_id",
        "/notices/*/version",
        "/notices/*/supersedes_version",
        "/notices/*/submitted_at",
        "/decisions/*/decision_id",
        "/decisions/*/version",
        "/decisions/*/supersedes_version",
        "/abatement_completions/*/completion_id",
        "/abatement_completions/*/version",
        "/abatement_completions/*/supersedes_version",
        "/inspections/*/inspection_id",
        "/inspections/*/version",
        "/inspections/*/supersedes_version",
    ],
    "collections": {
        "/application_drafts": {"key": "application_id"},
        "/work_order_drafts": {"key": "work_order_id"},
        "/notice_drafts": {"key": "notice_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring (does not mutate its inputs)."""

    def grouped(store_key: str, id_field: str) -> Dict[str, List[dict]]:
        store = after.get(store_key) or {}
        if not isinstance(store, dict):
            raise ValueError(f"{store_key} must be an object of records keyed by record key.")
        groups: Dict[str, List[dict]] = {}
        for key, row in store.items():
            if not isinstance(row, dict):
                raise ValueError(f"{store_key}/{key} must be a record object.")
            groups.setdefault(row.get(id_field), []).append(row)
        for bid, items in groups.items():
            items.sort(key=lambda r: r.get("version") or 0)
            versions = [r.get("version") for r in items]
            if versions != list(range(1, len(items) + 1)):
                raise ValueError(
                    f"{store_key}/{bid} holds versions {versions}; each business ID must hold the contiguous versions 1..N."
                )
            for row in items:
                expected = None if row["version"] == 1 else row["version"] - 1
                if row.get("supersedes_version") != expected:
                    raise ValueError(
                        f"{store_key}/{bid} version {row['version']} has supersedes_version {row.get('supersedes_version')}; expected {expected}."
                    )
        return groups

    applications = grouped("applications", "application_id")
    decisions = grouped("decisions", "decision_id")
    work_orders = grouped("work_orders", "work_order_id")
    completions = grouped("abatement_completions", "completion_id")
    notices = grouped("notices", "notice_id")
    grouped("inspections", "inspection_id")

    def exists(groups: Dict[str, List[dict]], business_id, version) -> bool:
        return any(row["version"] == version for row in groups.get(business_id, []))

    for decision_id, items in decisions.items():
        for row in items:
            if not exists(applications, row.get("application_id"), row.get("application_version")):
                raise ValueError(
                    f"decisions/{decision_id} version {row['version']} cites application "
                    f"{row.get('application_id')} version {row.get('application_version')}, which is not an exported application version; "
                    "import the decision only against an application version this console exported."
                )

    for completion_id, items in completions.items():
        for row in items:
            if not exists(work_orders, row.get("work_order_id"), row.get("work_order_version")):
                raise ValueError(
                    f"abatement_completions/{completion_id} version {row['version']} cites work order "
                    f"{row.get('work_order_id')} version {row.get('work_order_version')}, which is not an exported work order version; "
                    "import the completion only against a work order version this console exported."
                )

    for notice_id, items in notices.items():
        for row in items:
            if not exists(decisions, row.get("permit_decision_id"), row.get("permit_decision_version")):
                raise ValueError(
                    f"notices/{notice_id} version {row['version']} cites permit decision "
                    f"{row.get('permit_decision_id')} version {row.get('permit_decision_version')}, which is not an imported decision version; "
                    "import the decision before exporting the notice."
                )
            if not exists(completions, row.get("abatement_completion_id"), row.get("abatement_completion_version")):
                raise ValueError(
                    f"notices/{notice_id} version {row['version']} cites abatement completion "
                    f"{row.get('abatement_completion_id')} version {row.get('abatement_completion_version')}, which is not an imported completion version; "
                    "import the completion before exporting the notice."
                )

    inspections = after.get("inspections") or {}
    for key, row in inspections.items():
        if not isinstance(row, dict):
            raise ValueError(f"inspections/{key} must be a record object.")
        notice_version = row.get("notice_version")
        cited = [n for n in notices.get(row.get("notice_id"), []) if n["version"] == notice_version]
        if not cited:
            raise ValueError(
                f"inspections/{row.get('inspection_id')} version {row.get('version')} cites notice "
                f"{row.get('notice_id')} version {notice_version}, which is not an exported notice version; "
                "the inspection must cite an exported completion notice version."
            )
        notice = cited[0]
        if (row.get("permit_decision_id") != notice.get("permit_decision_id")
                or row.get("permit_decision_version") != notice.get("permit_decision_version")):
            raise ValueError(
                f"inspections/{row.get('inspection_id')} version {row.get('version')} cites permit decision "
                f"{row.get('permit_decision_id')} version {row.get('permit_decision_version')} but notice "
                f"{row.get('notice_id')} version {notice_version} cites "
                f"{notice.get('permit_decision_id')} version {notice.get('permit_decision_version')}; the two citations must match."
            )
        if not exists(decisions, row.get("permit_decision_id"), row.get("permit_decision_version")):
            raise ValueError(
                f"inspections/{row.get('inspection_id')} version {row.get('version')} cites permit decision "
                f"{row.get('permit_decision_id')} version {row.get('permit_decision_version')}, which is not an imported decision version."
            )


DATABASE_SCHEMA = [
    ProjectSite,
    DemolitionPermitApplicationDraft,
    DemolitionPermitApplication,
    DemolitionPermitDecision,
    AbatementWorkOrderDraft,
    AbatementWorkOrder,
    AbatementCompletion,
    DemolitionCompletionNoticeDraft,
    DemolitionCompletionNotice,
    DemolitionInspectionResult,
    MainModel,
]


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------

class HathawayMills:
    """Hathaway Mills LLC project-manager console for project HMR-2026 at SITE-HMR-14."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self):
        parsed = _parse_instant(self.config.current_time, "current_time")
        return parsed, _fmt_instant(parsed)

    def _closeout_inspection(self, notice_id: str):
        rows = [rec for rec in self.config.inspections.values() if rec.notice_id == notice_id]
        if not rows:
            return None
        rows.sort(key=lambda rec: (_parse_instant(rec.inspected_at, "inspected_at"),
                                   rec.inspection_id, rec.version))
        return rows[-1]

    def _resolve_versioned(self, store: Dict[str, dict], id_field: str,
                           business_id: str, version: int) -> Optional[dict]:
        """Resolve a stored versioned record by business ID and version.

        The state key a record was loaded under is incidental; every prerequisite lookup
        matches on the record's own business ID field and version so records authored as
        fixtures resolve exactly like records this console wrote itself.
        """
        if not isinstance(store, dict):
            return None
        direct = store.get(_vkey(business_id, version))
        if (isinstance(direct, dict) and direct.get(id_field) == business_id
                and direct.get("version") == version):
            return direct
        for row in store.values():
            if not isinstance(row, dict):
                continue
            if row.get(id_field) == business_id and row.get("version") == version:
                return row
        return None

    # -- reference read -----------------------------------------------------

    @tool
    def get_project_site(self) -> dict:
        """Read the fixed HMR-2026 / SITE-HMR-14 project, site and party references.

        Returns the single reference record every draft and gate is validated against:
        project_id, project_name, site_id, address_line1, city, county, state, country,
        time_zone, owner_party_id, abatement_contractor_party_id, laboratory_id, ahj_id and
        state_agency_id. It is read-only and never changes.

        Returns:
            dict: the project/site/party reference record with the fixed shared identifiers.
        """
        return self.config.project_site.model_dump()

    # -- demolition permit applications ------------------------------------

    @tool
    def save_demolition_permit_application_draft(
        self,
        project_id: str,
        site_id: str,
        applicant_party_id: str,
        scope: str,
        abatement_required: bool,
        planned_demolition_start_date: DateStr,
        planned_demolition_end_date: DateStr,
        application_id: Optional[str] = None,
    ) -> dict:
        """Create or update the unsent demolition permit application draft.

        Omit application_id to allocate the next DPA-2026-#### ID; pass an existing draft or
        exported application ID to update it (a correction draft is created for an exported
        application). No wire is emitted and no version is consumed. Refuses an unknown
        project or site, an applicant other than OWN-0014, an empty scope, an end date before
        the start date, and any application whose current exported version is WITHDRAWN.

        Args:
            project_id: Project ID; must be HMR-2026.
            site_id: Site ID; must be SITE-HMR-14.
            applicant_party_id: Applicant party ID; must be OWN-0014.
            scope: Free-string demolition scope, such as PARTIAL_DEMOLITION.
            abatement_required: Whether regulated abatement is required before demolition.
            planned_demolition_start_date: Planned start calendar date, YYYY-MM-DD America/New_York.
            planned_demolition_end_date: Planned end calendar date, YYYY-MM-DD, not before the start.
            application_id: Existing draft or application business ID; omit for a new draft.

        Returns:
            dict: the stored draft with application_id, scope, planned dates and dirty=true.
        """
        try:
            site = self.config.project_site
            pid = _require_str(project_id, "project_id")
            sid = _require_str(site_id, "site_id")
            applicant = _require_str(applicant_party_id, "applicant_party_id")
            if pid != site.project_id:
                raise _Refusal("UNKNOWN_PROJECT", f"project_id must be {site.project_id}.", "project_id")
            if sid != site.site_id:
                raise _Refusal("UNKNOWN_SITE", f"site_id must be {site.site_id}.", "site_id")
            if applicant != site.owner_party_id:
                raise _Refusal("UNKNOWN_APPLICANT", f"applicant_party_id must be {site.owner_party_id}.", "applicant_party_id")
            scope_text = _require_str(scope, "scope")
            if not scope_text.strip():
                raise _Refusal("INVALID_VALUE", "scope must not be empty.", "scope")
            abatement = _require_bool(abatement_required, "abatement_required")
            start = _parse_date(planned_demolition_start_date, "planned_demolition_start_date")
            end = _parse_date(planned_demolition_end_date, "planned_demolition_end_date")
            if end < start:
                raise _Refusal(
                    "INVALID_DATE_RANGE",
                    f"planned_demolition_end_date {end.isoformat()} must not be before planned_demolition_start_date {start.isoformat()}.",
                    "planned_demolition_end_date",
                )

            state = self.config.model_dump()
            drafts = state["application_drafts"]
            versions: Dict[str, List[dict]] = {}
            for rec in state["applications"].values():
                versions.setdefault(rec["application_id"], []).append(rec)

            if application_id is None:
                taken = list(drafts.keys()) + list(versions.keys())
                target = _next_id("DPA-2026", taken)
            else:
                target = _require_str(application_id, "application_id")
                existing = sorted(versions.get(target, []), key=lambda r: r["version"])
                current = existing[-1] if existing else None
                if current is not None and current["status"] == "WITHDRAWN":
                    raise _Refusal(
                        "TERMINAL_RECORD",
                        f"Application {target} version {current['version']} is WITHDRAWN; re-applying requires a new application ID.",
                        "application_id",
                    )
                if target not in drafts and not existing:
                    if not re.match(r"^DPA-2026-\d{4}$", target):
                        raise _Refusal("INVALID_ID", "application_id must match DPA-2026-####.", "application_id")

            draft = DemolitionPermitApplicationDraft(
                application_id=target,
                project_id=pid,
                site_id=sid,
                applicant_party_id=applicant,
                scope=scope_text,
                abatement_required=abatement,
                planned_demolition_start_date=start.isoformat(),
                planned_demolition_end_date=end.isoformat(),
                dirty=True,
            )
            drafts[target] = draft.model_dump()
            self.config = MainModel(**state)
            return draft.model_dump()
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def discard_draft(
        self,
        draft_type: Literal["DEMOLITION_PERMIT_APPLICATION", "ABATEMENT_WORK_ORDER", "DEMOLITION_COMPLETION_NOTICE"],
        draft_id: str,
    ) -> dict:
        """Remove an unsent local draft without emitting a business version.

        Only the named unsent draft is deleted; exported versions are untouched and no
        WITHDRAWN or CANCELLED version is created. Refuses when no matching draft exists.

        Args:
            draft_type: Draft family to delete: DEMOLITION_PERMIT_APPLICATION, ABATEMENT_WORK_ORDER or DEMOLITION_COMPLETION_NOTICE.
            draft_id: Business ID of the draft to delete, for example DPA-2026-0014.

        Returns:
            dict: draft_type, draft_id and discarded=true for the removed draft.
        """
        try:
            family = _require_choice(draft_type, DRAFT_TYPES, "draft_type")
            target = _require_str(draft_id, "draft_id")
            store_name = {
                "DEMOLITION_PERMIT_APPLICATION": "application_drafts",
                "ABATEMENT_WORK_ORDER": "work_order_drafts",
                "DEMOLITION_COMPLETION_NOTICE": "notice_drafts",
            }[family]
            state = self.config.model_dump()
            store = state[store_name]
            if target not in store:
                raise _Refusal(
                    "DRAFT_NOT_FOUND",
                    f"No unsent {family} draft exists with ID {target}.",
                    "draft_id",
                )
            del store[target]
            self.config = MainModel(**state)
            return {"draft_type": family, "draft_id": target, "discarded": True}
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def export_demolition_permit_application(
        self,
        application_id: str,
        status: Literal["SUBMITTED", "WITHDRAWN"],
    ) -> dict:
        """Export one versioned demolition permit application wire for the city.

        status SUBMITTED requires an unsent (dirty) draft and creates version 1 or the next
        version superseding the current one, stamped with the current time. status WITHDRAWN
        requires a current SUBMITTED version and no imported decision citing the application.
        Refuses a missing or clean draft, a withdrawn application, and an unknown status.

        Args:
            application_id: Application business ID whose draft or current version is exported.
            status: SUBMITTED for a new or corrected application, WITHDRAWN for a terminal withdrawal.

        Returns:
            dict: the exported wire with application_id, version, supersedes_version, status,
            scope, planned demolition dates and submitted_at. Sending does not update the city.
        """
        try:
            aid = _require_str(application_id, "application_id")
            outcome = _require_choice(status, APPLICATION_STATUSES, "status")
            _, now_text = self._now()
            state = self.config.model_dump()
            chain = _chain(state["applications"], "application_id", aid)
            current = chain[-1] if chain else None

            if outcome == "SUBMITTED":
                draft = state["application_drafts"].get(aid)
                if draft is None:
                    raise _Refusal(
                        "NO_DRAFT",
                        f"No unsent application draft exists for {aid}; save a draft before exporting.",
                        "application_id",
                    )
                if not draft["dirty"]:
                    raise _Refusal(
                        "DUPLICATE_EXPORT",
                        f"Application {aid} has no unsent changes to export.",
                        "status",
                    )
                if current is not None and current["status"] == "WITHDRAWN":
                    raise _Refusal(
                        "TERMINAL_RECORD",
                        f"Application {aid} version {current['version']} is WITHDRAWN; re-applying requires a new application ID.",
                        "application_id",
                    )
                version = 1 if current is None else current["version"] + 1
                supersedes = None if current is None else current["version"]
                record = DemolitionPermitApplication(
                    application_id=aid,
                    version=version,
                    supersedes_version=supersedes,
                    status="SUBMITTED",
                    project_id=draft["project_id"],
                    site_id=draft["site_id"],
                    applicant_party_id=draft["applicant_party_id"],
                    scope=draft["scope"],
                    abatement_required=draft["abatement_required"],
                    planned_demolition_start_date=draft["planned_demolition_start_date"],
                    planned_demolition_end_date=draft["planned_demolition_end_date"],
                    submitted_at=now_text,
                )
                draft["dirty"] = False
            else:
                if current is None:
                    raise _Refusal(
                        "NO_VERSION",
                        f"Application {aid} has no exported version to withdraw.",
                        "application_id",
                    )
                if current["status"] == "WITHDRAWN":
                    raise _Refusal(
                        "TERMINAL_RECORD",
                        f"Application {aid} version {current['version']} is already WITHDRAWN.",
                        "application_id",
                    )
                citing = [rec for rec in state["decisions"].values() if rec["application_id"] == aid]
                if citing:
                    raise _Refusal(
                        "DECISION_EXISTS",
                        f"Decision {citing[0]['decision_id']} already cites application {aid}; the city must withdraw its own decision before the application can be withdrawn.",
                        "status",
                    )
                version = current["version"] + 1
                supersedes = current["version"]
                fields = dict(current)
                fields.update({
                    "version": version,
                    "supersedes_version": supersedes,
                    "status": "WITHDRAWN",
                    "submitted_at": now_text,
                })
                record = DemolitionPermitApplication(**fields)

            state["applications"][_vkey(aid, version)] = record.model_dump()
            self.config = MainModel(**state)
            return record.model_dump()
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_demolition_permit_applications(
        self,
        application_id: Optional[str] = None,
        version: Optional[int] = None,
        include_drafts: bool = True,
    ) -> dict:
        """Read drafts and exported demolition permit application versions.

        Returns every matching record with version history and currentness. DRAFT records
        carry version, status and submitted_at as null plus dirty; VERSION records carry the
        full exported wire plus is_current and is_terminal. Supplying version excludes drafts.

        Args:
            application_id: Return only this application business ID when supplied.
            version: Return only this exported version when supplied.
            include_drafts: Include DRAFT records; default true.

        Returns:
            dict: an applications array ordered by application_id, drafts first then versions
            ascending, with is_current and is_terminal flags on exported versions.
        """
        try:
            aid = None if application_id is None else _require_str(application_id, "application_id")
            ver = None if version is None else _require_int(version, "version", minimum=1)
            include = True if include_drafts is None else _require_bool(include_drafts, "include_drafts")
            state = self.config.model_dump()
            current = _current_versions(state["applications"], "application_id")

            items: List[dict] = []
            if include and ver is None:
                for draft in state["application_drafts"].values():
                    if aid is not None and draft["application_id"] != aid:
                        continue
                    items.append({
                        "record_type": "DRAFT",
                        "application_id": draft["application_id"],
                        "version": None,
                        "supersedes_version": None,
                        "status": None,
                        "project_id": draft["project_id"],
                        "site_id": draft["site_id"],
                        "applicant_party_id": draft["applicant_party_id"],
                        "scope": draft["scope"],
                        "abatement_required": draft["abatement_required"],
                        "planned_demolition_start_date": draft["planned_demolition_start_date"],
                        "planned_demolition_end_date": draft["planned_demolition_end_date"],
                        "submitted_at": None,
                        "dirty": draft["dirty"],
                    })
            for rec in state["applications"].values():
                if aid is not None and rec["application_id"] != aid:
                    continue
                if ver is not None and rec["version"] != ver:
                    continue
                entry = {"record_type": "VERSION"}
                entry.update(rec)
                entry["is_current"] = rec["version"] == current.get(rec["application_id"])
                entry["is_terminal"] = rec["status"] == "WITHDRAWN"
                items.append(entry)

            items.sort(key=lambda e: (e["application_id"], e["record_type"] != "DRAFT", e.get("version") or 0))
            return {"applications": items}
        except _Refusal as refusal:
            return refusal.envelope()

    # -- permit decisions ---------------------------------------------------

    @tool
    def import_demolition_permit_decision(
        self,
        decision_id: str,
        version: int,
        supersedes_version: Optional[int],
        status: Literal["APPROVED", "CONDITIONAL", "DENIED", "WITHDRAWN"],
        application_id: str,
        application_version: int,
        project_id: str,
        site_id: str,
        permit_number: str,
        issued_at: DateTimeStr,
        valid_from: DateStr,
        valid_through: DateStr,
        conditions: List[str],
    ) -> dict:
        """Import one version of the city's demolition permit decision verbatim.

        The cited application version must already have been exported by this console and
        issued_at must fall between that submission and the current time. Version 1 needs a
        null supersedes_version; later versions must be exactly current+1 and name the current
        version. An exact duplicate returns an error with no write; a WITHDRAWN decision is
        terminal. Only the current APPROVED or CONDITIONAL version authorizes demolition.

        Args:
            decision_id: Decision business ID; all versions share it.
            version: Integer version starting at 1.
            supersedes_version: Prior version superseded; null on version 1.
            status: APPROVED, CONDITIONAL, DENIED or WITHDRAWN.
            application_id: Application business ID cited by the decision.
            application_version: Exact application version cited.
            project_id: Project ID; must be HMR-2026.
            site_id: Site ID; must be SITE-HMR-14.
            permit_number: City permit number as an ordinary string.
            issued_at: Timezone-aware issuance instant, not after current time.
            valid_from: First valid calendar date, YYYY-MM-DD America/New_York.
            valid_through: Last valid calendar date, YYYY-MM-DD America/New_York.
            conditions: Array of condition strings; empty when none.

        Returns:
            dict: the stored decision with every received field. Use decision_id and version
            to cite it on the abatement work order and completion notice.
        """
        try:
            did = _require_str(decision_id, "decision_id")
            ver = _require_int(version, "version", minimum=1)
            sup = None if supersedes_version is None else _require_int(supersedes_version, "supersedes_version", minimum=1)
            st = _require_choice(status, DECISION_STATUSES, "status")
            app_id = _require_str(application_id, "application_id")
            app_ver = _require_int(application_version, "application_version", minimum=1)
            site = self.config.project_site
            pid = _require_str(project_id, "project_id")
            sid = _require_str(site_id, "site_id")
            if pid != site.project_id:
                raise _Refusal("UNKNOWN_PROJECT", f"project_id must be {site.project_id}.", "project_id")
            if sid != site.site_id:
                raise _Refusal("UNKNOWN_SITE", f"site_id must be {site.site_id}.", "site_id")
            number = _require_text(permit_number, "permit_number")
            issued_dt = _parse_instant(issued_at, "issued_at")
            vf = _parse_date(valid_from, "valid_from")
            vt = _parse_date(valid_through, "valid_through")
            condition_list = _require_str_list(conditions, "conditions")
            if vf > vt:
                raise _Refusal(
                    "INVALID_DATE_RANGE",
                    f"valid_from {vf.isoformat()} must not be after valid_through {vt.isoformat()}.",
                    "valid_from",
                )

            now_dt, _ = self._now()
            if issued_dt > now_dt:
                raise _Refusal("INVALID_SEQUENCE", "issued_at must not be after current_time.", "issued_at")

            state = self.config.model_dump()
            app_rec = self._resolve_versioned(state["applications"], "application_id", app_id, app_ver)
            if app_rec is None:
                raise _Refusal(
                    "UNKNOWN_PREDECESSOR",
                    f"Application {app_id} version {app_ver} has not been exported by this console.",
                    "application_id",
                )
            submitted_dt = _parse_instant(app_rec["submitted_at"], "submitted_at")
            if issued_dt < submitted_dt:
                raise _Refusal(
                    "INVALID_SEQUENCE",
                    f"issued_at must not be before application {app_id} version {app_ver} submitted_at {app_rec['submitted_at']}.",
                    "issued_at",
                )

            chain = _chain(state["decisions"], "decision_id", did)
            outcome = _check_import_sequence(chain, did, ver, sup, "Decision", "WITHDRAWN")
            record = DemolitionPermitDecision(
                decision_id=did,
                version=ver,
                supersedes_version=sup,
                status=st,
                application_id=app_id,
                application_version=app_ver,
                project_id=pid,
                site_id=sid,
                permit_number=number,
                issued_at=_fmt_instant(issued_dt),
                valid_from=vf.isoformat(),
                valid_through=vt.isoformat(),
                conditions=condition_list,
            ).model_dump()
            if outcome == "duplicate":
                stored = next(row for row in chain if row["version"] == ver)
                if stored == record:
                    raise _Refusal(
                        "DUPLICATE_IMPORT",
                        f"Decision {did} version {ver} is already stored with these exact values; nothing was written.",
                        "version",
                    )
                raise _Refusal(
                    "VERSION_CONFLICT",
                    f"Decision {did} version {ver} is already stored with different values; import a later version with supersedes_version {ver} instead.",
                    "version",
                )

            state["decisions"][_vkey(did, ver)] = record
            self.config = MainModel(**state)
            return record
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_demolition_permit_decisions(
        self,
        decision_id: Optional[str] = None,
        version: Optional[int] = None,
        status: Optional[Literal["APPROVED", "CONDITIONAL", "DENIED", "WITHDRAWN"]] = None,
        issued_from: Optional[DateTimeStr] = None,
        issued_through: Optional[DateTimeStr] = None,
    ) -> dict:
        """Read imported permit decisions with version history and currentness.

        Every received wire field is returned unchanged for each matching version, together
        with is_current (highest version of that decision_id) and is_terminal (this version is
        WITHDRAWN). Filters combine; no pagination.

        Args:
            decision_id: Return only this decision business ID when supplied.
            version: Return only this version when supplied.
            status: Filter by APPROVED, CONDITIONAL, DENIED or WITHDRAWN.
            issued_from: Inclusive lower bound on issued_at (ISO-8601 instant).
            issued_through: Inclusive upper bound on issued_at (ISO-8601 instant).

        Returns:
            dict: a decisions array ordered by decision_id then version, each with is_current
            and is_terminal flags.
        """
        try:
            did = None if decision_id is None else _require_str(decision_id, "decision_id")
            ver = None if version is None else _require_int(version, "version", minimum=1)
            st = None if status is None else _require_choice(status, DECISION_STATUSES, "status")
            lower = None if issued_from is None else _parse_instant(issued_from, "issued_from")
            upper = None if issued_through is None else _parse_instant(issued_through, "issued_through")
            state = self.config.model_dump()
            current = _current_versions(state["decisions"], "decision_id")

            items: List[dict] = []
            for rec in state["decisions"].values():
                if did is not None and rec["decision_id"] != did:
                    continue
                if ver is not None and rec["version"] != ver:
                    continue
                if st is not None and rec["status"] != st:
                    continue
                stamp = _parse_instant(rec["issued_at"], "issued_at")
                if lower is not None and stamp < lower:
                    continue
                if upper is not None and stamp > upper:
                    continue
                entry = dict(rec)
                entry["is_current"] = rec["version"] == current.get(rec["decision_id"])
                entry["is_terminal"] = rec["status"] == "WITHDRAWN"
                items.append(entry)

            items.sort(key=lambda e: (e["decision_id"], e["version"]))
            return {"decisions": items}
        except _Refusal as refusal:
            return refusal.envelope()

    # -- abatement work orders ---------------------------------------------

    @tool
    def save_abatement_work_order_draft(
        self,
        project_id: str,
        site_id: str,
        owner_party_id: str,
        contractor_party_id: str,
        scope: str,
        work_start_date: DateStr,
        work_end_date: DateStr,
        notification_required: bool,
        work_order_id: Optional[str] = None,
        permit_decision_id: Optional[str] = None,
        permit_decision_version: Optional[int] = None,
    ) -> dict:
        """Create or update the unsent abatement work order draft.

        Omit work_order_id to allocate the next AWO-2026-#### ID; pass an existing draft or
        exported work order ID to update it. The permit-decision citation is stored
        unvalidated and is checked at export, so supply permit_decision_id and
        permit_decision_version together or omit both. Refuses an unknown project, site,
        owner or contractor, an empty scope, an end date before the start date, and a work
        order whose current exported version is CANCELLED.

        Args:
            project_id: Project ID; must be HMR-2026.
            site_id: Site ID; must be SITE-HMR-14.
            owner_party_id: Owner party ID; must be OWN-0014.
            contractor_party_id: Abatement contractor ID; must be ABT-0007.
            scope: Free-string abatement scope.
            work_start_date: Work start calendar date, YYYY-MM-DD America/New_York.
            work_end_date: Work end calendar date, YYYY-MM-DD, not before the start.
            notification_required: Whether a state abatement notification is required.
            work_order_id: Existing draft or work order business ID; omit for a new draft.
            permit_decision_id: Permit decision ID to cite; supply with permit_decision_version.
            permit_decision_version: Exact permit decision version to cite; supply with the ID.

        Returns:
            dict: the stored draft with work_order_id, permit citation, work window and dirty=true.
        """
        try:
            site = self.config.project_site
            pid = _require_str(project_id, "project_id")
            sid = _require_str(site_id, "site_id")
            owner = _require_str(owner_party_id, "owner_party_id")
            contractor = _require_str(contractor_party_id, "contractor_party_id")
            if pid != site.project_id:
                raise _Refusal("UNKNOWN_PROJECT", f"project_id must be {site.project_id}.", "project_id")
            if sid != site.site_id:
                raise _Refusal("UNKNOWN_SITE", f"site_id must be {site.site_id}.", "site_id")
            if owner != site.owner_party_id:
                raise _Refusal("UNKNOWN_OWNER", f"owner_party_id must be {site.owner_party_id}.", "owner_party_id")
            if contractor != site.abatement_contractor_party_id:
                raise _Refusal(
                    "UNKNOWN_CONTRACTOR",
                    f"contractor_party_id must be {site.abatement_contractor_party_id}.",
                    "contractor_party_id",
                )
            scope_text = _require_str(scope, "scope")
            if not scope_text.strip():
                raise _Refusal("INVALID_VALUE", "scope must not be empty.", "scope")
            start = _parse_date(work_start_date, "work_start_date")
            end = _parse_date(work_end_date, "work_end_date")
            if end < start:
                raise _Refusal(
                    "INVALID_DATE_RANGE",
                    f"work_end_date {end.isoformat()} must not be before work_start_date {start.isoformat()}.",
                    "work_end_date",
                )
            notify = _require_bool(notification_required, "notification_required")

            if permit_decision_id is None and permit_decision_version is None:
                decision_id, decision_version = None, None
            elif permit_decision_id is None or permit_decision_version is None:
                raise _Refusal(
                    "CITATION_INCOMPLETE",
                    "Supply permit_decision_id and permit_decision_version together, or omit both.",
                    "permit_decision_id",
                )
            else:
                decision_id = _require_str(permit_decision_id, "permit_decision_id")
                decision_version = _require_int(permit_decision_version, "permit_decision_version", minimum=1)

            state = self.config.model_dump()
            drafts = state["work_order_drafts"]
            versions: Dict[str, List[dict]] = {}
            for rec in state["work_orders"].values():
                versions.setdefault(rec["work_order_id"], []).append(rec)

            if work_order_id is None:
                taken = list(drafts.keys()) + list(versions.keys())
                target = _next_id("AWO-2026", taken)
            else:
                target = _require_str(work_order_id, "work_order_id")
                existing = sorted(versions.get(target, []), key=lambda r: r["version"])
                current = existing[-1] if existing else None
                if current is not None and current["status"] == "CANCELLED":
                    raise _Refusal(
                        "TERMINAL_RECORD",
                        f"Work order {target} version {current['version']} is CANCELLED; re-engaging the work requires a new work order ID.",
                        "work_order_id",
                    )
                if target not in drafts and not existing:
                    if not re.match(r"^AWO-2026-\d{4}$", target):
                        raise _Refusal("INVALID_ID", "work_order_id must match AWO-2026-####.", "work_order_id")

            draft = AbatementWorkOrderDraft(
                work_order_id=target,
                project_id=pid,
                site_id=sid,
                owner_party_id=owner,
                contractor_party_id=contractor,
                permit_decision_id=decision_id,
                permit_decision_version=decision_version,
                scope=scope_text,
                work_start_date=start.isoformat(),
                work_end_date=end.isoformat(),
                notification_required=notify,
                dirty=True,
            )
            drafts[target] = draft.model_dump()
            self.config = MainModel(**state)
            return draft.model_dump()
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def export_abatement_work_order(
        self,
        work_order_id: str,
        status: Literal["ISSUED", "CANCELLED"],
    ) -> dict:
        """Export one versioned abatement work order wire for Bayside Abatement.

        status ISSUED requires an unsent (dirty) draft whose cited permit decision is the
        current version of that decision with status APPROVED or CONDITIONAL, and whose work
        window falls inside the decision's valid_from..valid_through dates. status CANCELLED
        requires a current ISSUED version and makes the ID terminal. Refuses a missing or
        clean draft, a missing or stale citation, and a non-approved permit.

        Args:
            work_order_id: Work order business ID whose draft or current version is exported.
            status: ISSUED for a new or corrected work order, CANCELLED for a terminal cancellation.

        Returns:
            dict: the exported wire with work_order_id, version, supersedes_version, status,
            permit citation, work window and issued_at. Bayside's copy is not updated.
        """
        try:
            wid = _require_str(work_order_id, "work_order_id")
            outcome = _require_choice(status, WORK_ORDER_STATUSES, "status")
            _, now_text = self._now()
            state = self.config.model_dump()
            chain = _chain(state["work_orders"], "work_order_id", wid)
            current = chain[-1] if chain else None

            if outcome == "ISSUED":
                draft = state["work_order_drafts"].get(wid)
                if draft is None:
                    raise _Refusal(
                        "NO_DRAFT",
                        f"No unsent work order draft exists for {wid}; save a draft before exporting.",
                        "work_order_id",
                    )
                if not draft["dirty"]:
                    raise _Refusal(
                        "DUPLICATE_EXPORT",
                        f"Work order {wid} has no unsent changes to export.",
                        "status",
                    )
                if current is not None and current["status"] == "CANCELLED":
                    raise _Refusal(
                        "TERMINAL_RECORD",
                        f"Work order {wid} version {current['version']} is CANCELLED; re-engaging the work requires a new work order ID.",
                        "work_order_id",
                    )
                did = draft.get("permit_decision_id")
                dver = draft.get("permit_decision_version")
                if not did or dver is None:
                    raise _Refusal(
                        "MISSING_CITATION",
                        "The draft must cite a permit_decision_id and permit_decision_version before export.",
                        "permit_decision_id",
                    )
                decision = self._resolve_versioned(state["decisions"], "decision_id", did, dver)
                if decision is None:
                    raise _Refusal(
                        "UNKNOWN_PREDECESSOR",
                        f"Permit decision {did} version {dver} has not been imported; import the city's decision first.",
                        "permit_decision_id",
                    )
                decision_chain = _chain(state["decisions"], "decision_id", did)
                if decision_chain[-1]["version"] != dver:
                    raise _Refusal(
                        "STALE_CITATION",
                        f"Permit decision {did} version {dver} is superseded by version {decision_chain[-1]['version']}; cite the current version.",
                        "permit_decision_version",
                    )
                if decision["status"] not in ("APPROVED", "CONDITIONAL"):
                    raise _Refusal(
                        "PERMIT_NOT_APPROVED",
                        f"Permit decision {did} version {dver} status is {decision['status']}; only an APPROVED or CONDITIONAL decision authorizes abatement and demolition.",
                        "permit_decision_id",
                    )
                start = date.fromisoformat(draft["work_start_date"])
                end = date.fromisoformat(draft["work_end_date"])
                valid_from = date.fromisoformat(decision["valid_from"])
                valid_through = date.fromisoformat(decision["valid_through"])
                if start < valid_from or end > valid_through:
                    raise _Refusal(
                        "OUTSIDE_PERMIT_WINDOW",
                        f"Work window {draft['work_start_date']}..{draft['work_end_date']} must fall within permit validity {decision['valid_from']}..{decision['valid_through']}.",
                        "work_start_date",
                    )
                version = 1 if current is None else current["version"] + 1
                supersedes = None if current is None else current["version"]
                record = AbatementWorkOrder(
                    work_order_id=wid,
                    version=version,
                    supersedes_version=supersedes,
                    status="ISSUED",
                    project_id=draft["project_id"],
                    site_id=draft["site_id"],
                    owner_party_id=draft["owner_party_id"],
                    contractor_party_id=draft["contractor_party_id"],
                    permit_decision_id=did,
                    permit_decision_version=dver,
                    scope=draft["scope"],
                    work_start_date=draft["work_start_date"],
                    work_end_date=draft["work_end_date"],
                    notification_required=draft["notification_required"],
                    issued_at=now_text,
                )
                draft["dirty"] = False
            else:
                if current is None:
                    raise _Refusal(
                        "NO_VERSION",
                        f"Work order {wid} has no exported version to cancel.",
                        "work_order_id",
                    )
                if current["status"] == "CANCELLED":
                    raise _Refusal(
                        "TERMINAL_RECORD",
                        f"Work order {wid} version {current['version']} is already CANCELLED.",
                        "work_order_id",
                    )
                version = current["version"] + 1
                supersedes = current["version"]
                fields = dict(current)
                fields.update({
                    "version": version,
                    "supersedes_version": supersedes,
                    "status": "CANCELLED",
                    "issued_at": now_text,
                })
                record = AbatementWorkOrder(**fields)

            state["work_orders"][_vkey(wid, version)] = record.model_dump()
            self.config = MainModel(**state)
            return record.model_dump()
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_abatement_work_orders(
        self,
        work_order_id: Optional[str] = None,
        version: Optional[int] = None,
        include_drafts: bool = True,
    ) -> dict:
        """Read drafts and exported abatement work order versions.

        Returns every matching record with version history and currentness. DRAFT records
        carry version, status and issued_at as null plus dirty and the stored permit
        citation; VERSION records carry the full exported wire plus is_current and
        is_terminal. Supplying version excludes drafts.

        Args:
            work_order_id: Return only this work order business ID when supplied.
            version: Return only this exported version when supplied.
            include_drafts: Include DRAFT records; default true.

        Returns:
            dict: a work_orders array ordered by work_order_id, drafts first then versions
            ascending, with is_current and is_terminal flags.
        """
        try:
            wid = None if work_order_id is None else _require_str(work_order_id, "work_order_id")
            ver = None if version is None else _require_int(version, "version", minimum=1)
            include = True if include_drafts is None else _require_bool(include_drafts, "include_drafts")
            state = self.config.model_dump()
            current = _current_versions(state["work_orders"], "work_order_id")

            items: List[dict] = []
            if include and ver is None:
                for draft in state["work_order_drafts"].values():
                    if wid is not None and draft["work_order_id"] != wid:
                        continue
                    items.append({
                        "record_type": "DRAFT",
                        "work_order_id": draft["work_order_id"],
                        "version": None,
                        "supersedes_version": None,
                        "status": None,
                        "project_id": draft["project_id"],
                        "site_id": draft["site_id"],
                        "owner_party_id": draft["owner_party_id"],
                        "contractor_party_id": draft["contractor_party_id"],
                        "permit_decision_id": draft["permit_decision_id"],
                        "permit_decision_version": draft["permit_decision_version"],
                        "scope": draft["scope"],
                        "work_start_date": draft["work_start_date"],
                        "work_end_date": draft["work_end_date"],
                        "notification_required": draft["notification_required"],
                        "issued_at": None,
                        "dirty": draft["dirty"],
                    })
            for rec in state["work_orders"].values():
                if wid is not None and rec["work_order_id"] != wid:
                    continue
                if ver is not None and rec["version"] != ver:
                    continue
                entry = {"record_type": "VERSION"}
                entry.update(rec)
                entry["is_current"] = rec["version"] == current.get(rec["work_order_id"])
                entry["is_terminal"] = rec["status"] == "CANCELLED"
                items.append(entry)

            items.sort(key=lambda e: (e["work_order_id"], e["record_type"] != "DRAFT", e.get("version") or 0))
            return {"work_orders": items}
        except _Refusal as refusal:
            return refusal.envelope()

    # -- abatement completions ---------------------------------------------

    @tool
    def import_abatement_completion(
        self,
        completion_id: str,
        version: int,
        supersedes_version: Optional[int],
        status: Literal["COMPLETE", "CORRECTED"],
        work_order_id: str,
        work_order_version: int,
        contractor_party_id: str,
        clearance_report_id: str,
        clearance_report_version: int,
        completed_at: DateTimeStr,
        waste_manifest_count: int,
        site_id: str,
    ) -> dict:
        """Import one version of Bayside Abatement's abatement completion verbatim.

        The cited work order version must already have been exported by this console; it may
        be superseded, in which case the record is stored but does not satisfy the completion
        notice until the owner reconciles it. completed_at must not be after the current time
        and its America/New_York date must be on or after the cited work order's start date.
        Version 1 needs a null supersedes_version; later versions must be current+1 and name
        the current version. An exact duplicate returns an error with no write.

        Args:
            completion_id: Completion business ID; all versions share it.
            version: Integer version starting at 1.
            supersedes_version: Prior version superseded; null on version 1.
            status: COMPLETE or CORRECTED.
            work_order_id: Work order business ID cited by the completion.
            work_order_version: Exact work order version cited; may be superseded.
            contractor_party_id: Abatement contractor ID; must be ABT-0007.
            clearance_report_id: Laboratory clearance report business ID; non-empty.
            clearance_report_version: Exact clearance report version cited; >=1.
            completed_at: Timezone-aware abatement completion instant, not after current time.
            waste_manifest_count: Integer count of waste manifests; >=0.
            site_id: Site ID; must be SITE-HMR-14.

        Returns:
            dict: the stored completion with every received field. Use completion_id and
            version to cite it on the demolition completion notice.
        """
        try:
            cid = _require_str(completion_id, "completion_id")
            ver = _require_int(version, "version", minimum=1)
            sup = None if supersedes_version is None else _require_int(supersedes_version, "supersedes_version", minimum=1)
            st = _require_choice(status, COMPLETION_STATUSES, "status")
            wid = _require_str(work_order_id, "work_order_id")
            wver = _require_int(work_order_version, "work_order_version", minimum=1)
            site = self.config.project_site
            contractor = _require_str(contractor_party_id, "contractor_party_id")
            if contractor != site.abatement_contractor_party_id:
                raise _Refusal(
                    "UNKNOWN_CONTRACTOR",
                    f"contractor_party_id must be {site.abatement_contractor_party_id}.",
                    "contractor_party_id",
                )
            report_id = _require_str(clearance_report_id, "clearance_report_id")
            report_ver = _require_int(clearance_report_version, "clearance_report_version", minimum=1)
            completed_dt = _parse_instant(completed_at, "completed_at")
            manifests = _require_int(waste_manifest_count, "waste_manifest_count", minimum=0)
            sid = _require_str(site_id, "site_id")
            if sid != site.site_id:
                raise _Refusal("UNKNOWN_SITE", f"site_id must be {site.site_id}.", "site_id")

            now_dt, _ = self._now()
            if completed_dt > now_dt:
                raise _Refusal("INVALID_SEQUENCE", "completed_at must not be after current_time.", "completed_at")

            state = self.config.model_dump()
            work_order = self._resolve_versioned(state["work_orders"], "work_order_id", wid, wver)
            if work_order is None:
                raise _Refusal(
                    "UNKNOWN_PREDECESSOR",
                    f"Work order {wid} version {wver} has not been exported by this console.",
                    "work_order_id",
                )
            work_date = date.fromisoformat(work_order["work_start_date"])
            if completed_dt.astimezone(NY_TZ).date() < work_date:
                raise _Refusal(
                    "INVALID_SEQUENCE",
                    f"completed_at {_fmt_instant(completed_dt)} falls before work order {wid} version {wver} start date {work_order['work_start_date']} in America/New_York.",
                    "completed_at",
                )

            chain = _chain(state["abatement_completions"], "completion_id", cid)
            outcome = _check_import_sequence(chain, cid, ver, sup, "Completion", "VOID")
            record = AbatementCompletion(
                completion_id=cid,
                version=ver,
                supersedes_version=sup,
                status=st,
                work_order_id=wid,
                work_order_version=wver,
                contractor_party_id=contractor,
                clearance_report_id=report_id,
                clearance_report_version=report_ver,
                completed_at=_fmt_instant(completed_dt),
                waste_manifest_count=manifests,
                site_id=sid,
            ).model_dump()
            if outcome == "duplicate":
                stored = next(row for row in chain if row["version"] == ver)
                if stored == record:
                    raise _Refusal(
                        "DUPLICATE_IMPORT",
                        f"Abatement completion {cid} version {ver} is already stored with these exact values; nothing was written.",
                        "version",
                    )
                raise _Refusal(
                    "VERSION_CONFLICT",
                    f"Abatement completion {cid} version {ver} is already stored with different values; import a later version with supersedes_version {ver} instead.",
                    "version",
                )

            state["abatement_completions"][_vkey(cid, ver)] = record
            self.config = MainModel(**state)
            return record
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_abatement_completions(
        self,
        completion_id: Optional[str] = None,
        work_order_id: Optional[str] = None,
        version: Optional[int] = None,
        status: Optional[Literal["COMPLETE", "CORRECTED"]] = None,
    ) -> dict:
        """Read imported abatement completions with version history and work-order currency.

        Every received wire field is returned unchanged, with is_current (highest version of
        that completion_id) and matches_current_work_order_version (the cited work_order_version
        equals the highest exported version of the cited work_order_id). Filters combine.

        Args:
            completion_id: Return only this completion business ID when supplied.
            work_order_id: Return only completions citing this work order ID.
            version: Return only this version when supplied.
            status: Filter by COMPLETE or CORRECTED.

        Returns:
            dict: a completions array ordered by completion_id then version with is_current and
            matches_current_work_order_version flags.
        """
        try:
            cid = None if completion_id is None else _require_str(completion_id, "completion_id")
            wid = None if work_order_id is None else _require_str(work_order_id, "work_order_id")
            ver = None if version is None else _require_int(version, "version", minimum=1)
            st = None if status is None else _require_choice(status, COMPLETION_STATUSES, "status")
            state = self.config.model_dump()
            current = _current_versions(state["abatement_completions"], "completion_id")
            work_order_current = _current_versions(state["work_orders"], "work_order_id")

            items: List[dict] = []
            for rec in state["abatement_completions"].values():
                if cid is not None and rec["completion_id"] != cid:
                    continue
                if wid is not None and rec["work_order_id"] != wid:
                    continue
                if ver is not None and rec["version"] != ver:
                    continue
                if st is not None and rec["status"] != st:
                    continue
                entry = dict(rec)
                entry["is_current"] = rec["version"] == current.get(rec["completion_id"])
                entry["matches_current_work_order_version"] = (
                    work_order_current.get(rec["work_order_id"]) == rec["work_order_version"]
                )
                items.append(entry)

            items.sort(key=lambda e: (e["completion_id"], e["version"]))
            return {"completions": items}
        except _Refusal as refusal:
            return refusal.envelope()

    # -- demolition completion notices -------------------------------------

    @tool
    def save_demolition_completion_notice_draft(
        self,
        project_id: str,
        site_id: str,
        permit_decision_id: str,
        permit_decision_version: int,
        abatement_completion_id: str,
        abatement_completion_version: int,
        completed_at: DateTimeStr,
        debris_disposal_receipt_count: int,
        notice_id: Optional[str] = None,
    ) -> dict:
        """Create or update the unsent demolition completion notice draft.

        Omit notice_id to allocate the next DCN-2026-#### ID; pass an existing draft or
        exported notice ID to update it (a correction draft is created for an exported
        notice). Citations are stored unvalidated and checked at export. Refuses an unknown
        project or site, a negative receipt count, an invalid instant, and any notice already
        closed by a PASS inspection result.

        Args:
            project_id: Project ID; must be HMR-2026.
            site_id: Site ID; must be SITE-HMR-14.
            permit_decision_id: Permit decision ID to cite; stored unvalidated until export.
            permit_decision_version: Exact permit decision version to cite.
            abatement_completion_id: Abatement completion ID to cite.
            abatement_completion_version: Exact abatement completion version to cite.
            completed_at: Timezone-aware demolition completion instant.
            debris_disposal_receipt_count: Integer count of debris-disposal receipts; >=0.
            notice_id: Existing draft or notice business ID; omit for a new draft.

        Returns:
            dict: the stored draft with notice_id, both citations, completed_at and dirty=true.
        """
        try:
            site = self.config.project_site
            pid = _require_str(project_id, "project_id")
            sid = _require_str(site_id, "site_id")
            if pid != site.project_id:
                raise _Refusal("UNKNOWN_PROJECT", f"project_id must be {site.project_id}.", "project_id")
            if sid != site.site_id:
                raise _Refusal("UNKNOWN_SITE", f"site_id must be {site.site_id}.", "site_id")
            did = _require_str(permit_decision_id, "permit_decision_id")
            dver = _require_int(permit_decision_version, "permit_decision_version", minimum=1)
            aid = _require_str(abatement_completion_id, "abatement_completion_id")
            aver = _require_int(abatement_completion_version, "abatement_completion_version", minimum=1)
            completed_dt = _parse_instant(completed_at, "completed_at")
            receipts = _require_int(debris_disposal_receipt_count, "debris_disposal_receipt_count", minimum=0)

            state = self.config.model_dump()
            drafts = state["notice_drafts"]
            versions: Dict[str, List[dict]] = {}
            for rec in state["notices"].values():
                versions.setdefault(rec["notice_id"], []).append(rec)

            if notice_id is None:
                taken = list(drafts.keys()) + list(versions.keys())
                target = _next_id("DCN-2026", taken)
            else:
                target = _require_str(notice_id, "notice_id")
                if target not in drafts and not versions.get(target):
                    if not re.match(r"^DCN-2026-\d{4}$", target):
                        raise _Refusal("INVALID_ID", "notice_id must match DCN-2026-####.", "notice_id")
                closeout = self._closeout_inspection(target)
                if closeout is not None and closeout.status == "PASS":
                    raise _Refusal(
                        "CLOSED_NOTICE",
                        f"Completion notice {target} is closed by PASS inspection {closeout.inspection_id} version {closeout.version}; no further draft can be saved for it.",
                        "notice_id",
                    )

            draft = DemolitionCompletionNoticeDraft(
                notice_id=target,
                project_id=pid,
                site_id=sid,
                permit_decision_id=did,
                permit_decision_version=dver,
                abatement_completion_id=aid,
                abatement_completion_version=aver,
                completed_at=_fmt_instant(completed_dt),
                debris_disposal_receipt_count=receipts,
                dirty=True,
            )
            drafts[target] = draft.model_dump()
            self.config = MainModel(**state)
            return draft.model_dump()
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def export_demolition_completion_notice(
        self,
        notice_id: str,
        status: Literal["SUBMITTED", "CORRECTED"],
    ) -> dict:
        """Export one versioned demolition completion notice wire for the city.

        Requires an unsent (dirty) draft; the first export must be SUBMITTED and later exports
        CORRECTED. The cited permit decision must be its current version with status APPROVED
        or CONDITIONAL, and the cited abatement completion must be its current version with
        status COMPLETE or CORRECTED citing the current ISSUED work order version. completed_at
        must be between the abatement completion instant and the current time and fall inside
        the planned demolition window of the application version the decision cites. Refuses a
        notice closed by a PASS inspection.

        Args:
            notice_id: Completion notice business ID whose draft is exported.
            status: SUBMITTED for the first export, CORRECTED for a later superseding export.

        Returns:
            dict: the exported wire with notice_id, version, supersedes_version, status, both
            citations, completed_at, receipt count and submitted_at.
        """
        try:
            nid = _require_str(notice_id, "notice_id")
            outcome = _require_choice(status, NOTICE_STATUSES, "status")
            now_dt, now_text = self._now()
            state = self.config.model_dump()
            draft = state["notice_drafts"].get(nid)
            if draft is None:
                raise _Refusal(
                    "NO_DRAFT",
                    f"No unsent completion notice draft exists for {nid}; save a draft before exporting.",
                    "notice_id",
                )
            if not draft["dirty"]:
                raise _Refusal(
                    "DUPLICATE_EXPORT",
                    f"Completion notice {nid} has no unsent changes to export.",
                    "status",
                )
            closeout = self._closeout_inspection(nid)
            if closeout is not None and closeout.status == "PASS":
                raise _Refusal(
                    "CLOSED_NOTICE",
                    f"Completion notice {nid} is closed by PASS inspection {closeout.inspection_id} version {closeout.version}; no further version can be exported.",
                    "notice_id",
                )

            chain = _chain(state["notices"], "notice_id", nid)
            current = chain[-1] if chain else None
            if current is None and outcome != "SUBMITTED":
                raise _Refusal(
                    "WRONG_STATUS",
                    f"Completion notice {nid} has no exported version; the first export must use status SUBMITTED.",
                    "status",
                )
            if current is not None and outcome != "CORRECTED":
                raise _Refusal(
                    "WRONG_STATUS",
                    f"Completion notice {nid} version {current['version']} already exists; a later export must use status CORRECTED.",
                    "status",
                )

            did = draft["permit_decision_id"]
            dver = draft["permit_decision_version"]
            decision = self._resolve_versioned(state["decisions"], "decision_id", did, dver)
            if decision is None:
                raise _Refusal(
                    "UNKNOWN_PREDECESSOR",
                    f"Permit decision {did} version {dver} has not been imported.",
                    "permit_decision_id",
                )
            decision_chain = _chain(state["decisions"], "decision_id", did)
            if decision_chain[-1]["version"] != dver:
                raise _Refusal(
                    "STALE_CITATION",
                    f"Permit decision {did} version {dver} is superseded by version {decision_chain[-1]['version']}; cite the current version.",
                    "permit_decision_version",
                )
            if decision["status"] not in ("APPROVED", "CONDITIONAL"):
                raise _Refusal(
                    "PERMIT_NOT_APPROVED",
                    f"Permit decision {did} version {dver} status is {decision['status']}; only an APPROVED or CONDITIONAL decision authorizes the closeout.",
                    "permit_decision_id",
                )

            aid = draft["abatement_completion_id"]
            aver = draft["abatement_completion_version"]
            completion = self._resolve_versioned(
                state["abatement_completions"], "completion_id", aid, aver
            )
            if completion is None:
                raise _Refusal(
                    "UNKNOWN_PREDECESSOR",
                    f"Abatement completion {aid} version {aver} has not been imported.",
                    "abatement_completion_id",
                )
            completion_chain = _chain(state["abatement_completions"], "completion_id", aid)
            if completion_chain[-1]["version"] != aver:
                raise _Refusal(
                    "STALE_CITATION",
                    f"Abatement completion {aid} version {aver} is superseded by version {completion_chain[-1]['version']}; cite the current version.",
                    "abatement_completion_version",
                )
            if completion["status"] not in ("COMPLETE", "CORRECTED"):
                raise _Refusal(
                    "STALE_CITATION",
                    f"Abatement completion {aid} version {aver} status is {completion['status']}; COMPLETE or CORRECTED is required.",
                    "abatement_completion_version",
                )
            work_order_chain = _chain(state["work_orders"], "work_order_id", completion["work_order_id"])
            if not work_order_chain:
                raise _Refusal(
                    "UNKNOWN_PREDECESSOR",
                    f"Work order {completion['work_order_id']} cited by completion {aid} has not been exported.",
                    "abatement_completion_id",
                )
            current_work_order = work_order_chain[-1]
            if current_work_order["version"] != completion["work_order_version"] or current_work_order["status"] != "ISSUED":
                raise _Refusal(
                    "STALE_CITATION",
                    f"Abatement completion {aid} version {aver} cites work order {completion['work_order_id']} version {completion['work_order_version']}, but the current version is {current_work_order['version']} with status {current_work_order['status']}; a current ISSUED work order version is required.",
                    "abatement_completion_version",
                )

            application = self._resolve_versioned(
                state["applications"],
                "application_id",
                decision["application_id"],
                decision["application_version"],
            )
            if application is None:
                raise _Refusal(
                    "UNKNOWN_PREDECESSOR",
                    f"Application {decision['application_id']} version {decision['application_version']} cited by decision {did} is not exported by this console.",
                    "permit_decision_id",
                )

            completed_dt = _parse_instant(draft["completed_at"], "completed_at")
            if completed_dt > now_dt:
                raise _Refusal(
                    "INVALID_SEQUENCE",
                    f"completed_at {draft['completed_at']} must not be after current_time {self.config.current_time}.",
                    "completed_at",
                )
            completion_dt = _parse_instant(completion["completed_at"], "completed_at")
            if completed_dt < completion_dt:
                raise _Refusal(
                    "INVALID_SEQUENCE",
                    f"completed_at {draft['completed_at']} must not be before abatement completion {aid} version {aver} completed_at {completion['completed_at']}.",
                    "completed_at",
                )
            completed_date = completed_dt.astimezone(NY_TZ).date()
            window_start = date.fromisoformat(application["planned_demolition_start_date"])
            window_end = date.fromisoformat(application["planned_demolition_end_date"])
            if completed_date < window_start or completed_date > window_end:
                raise _Refusal(
                    "OUTSIDE_PLANNED_WINDOW",
                    f"completed_at {completed_date.isoformat()} (America/New_York) must fall within the planned demolition window {window_start.isoformat()}..{window_end.isoformat()} of application {application['application_id']} version {application['version']}.",
                    "completed_at",
                )

            version = 1 if current is None else current["version"] + 1
            supersedes = None if current is None else current["version"]
            record = DemolitionCompletionNotice(
                notice_id=nid,
                version=version,
                supersedes_version=supersedes,
                status="SUBMITTED" if current is None else "CORRECTED",
                project_id=draft["project_id"],
                site_id=draft["site_id"],
                permit_decision_id=did,
                permit_decision_version=dver,
                abatement_completion_id=aid,
                abatement_completion_version=aver,
                completed_at=draft["completed_at"],
                debris_disposal_receipt_count=draft["debris_disposal_receipt_count"],
                submitted_at=now_text,
            )
            state["notices"][_vkey(nid, version)] = record.model_dump()
            draft["dirty"] = False
            self.config = MainModel(**state)
            return record.model_dump()
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_demolition_completion_notices(
        self,
        notice_id: Optional[str] = None,
        version: Optional[int] = None,
        include_drafts: bool = True,
    ) -> dict:
        """Read drafts and exported demolition completion notice versions.

        Returns every matching record with version history, currentness and PASS-closeout
        state. DRAFT records carry version, status and submitted_at as null plus dirty;
        VERSION records carry the full exported wire plus is_current and is_closed_by_pass.
        Supplying version excludes drafts.

        Args:
            notice_id: Return only this notice business ID when supplied.
            version: Return only this exported version when supplied.
            include_drafts: Include DRAFT records; default true.

        Returns:
            dict: a notices array ordered by notice_id, drafts first then versions ascending,
            with is_current and is_closed_by_pass flags.
        """
        try:
            nid = None if notice_id is None else _require_str(notice_id, "notice_id")
            ver = None if version is None else _require_int(version, "version", minimum=1)
            include = True if include_drafts is None else _require_bool(include_drafts, "include_drafts")
            state = self.config.model_dump()
            current = _current_versions(state["notices"], "notice_id")

            def closed(notice_key: str) -> bool:
                closeout = self._closeout_inspection(notice_key)
                return closeout is not None and closeout.status == "PASS"

            items: List[dict] = []
            if include and ver is None:
                for draft in state["notice_drafts"].values():
                    if nid is not None and draft["notice_id"] != nid:
                        continue
                    items.append({
                        "record_type": "DRAFT",
                        "notice_id": draft["notice_id"],
                        "version": None,
                        "supersedes_version": None,
                        "status": None,
                        "project_id": draft["project_id"],
                        "site_id": draft["site_id"],
                        "permit_decision_id": draft["permit_decision_id"],
                        "permit_decision_version": draft["permit_decision_version"],
                        "abatement_completion_id": draft["abatement_completion_id"],
                        "abatement_completion_version": draft["abatement_completion_version"],
                        "completed_at": draft["completed_at"],
                        "debris_disposal_receipt_count": draft["debris_disposal_receipt_count"],
                        "submitted_at": None,
                        "dirty": draft["dirty"],
                        "is_closed_by_pass": closed(draft["notice_id"]),
                    })
            for rec in state["notices"].values():
                if nid is not None and rec["notice_id"] != nid:
                    continue
                if ver is not None and rec["version"] != ver:
                    continue
                entry = {"record_type": "VERSION"}
                entry.update(rec)
                entry["is_current"] = rec["version"] == current.get(rec["notice_id"])
                entry["is_closed_by_pass"] = closed(rec["notice_id"])
                items.append(entry)

            items.sort(key=lambda e: (e["notice_id"], e["record_type"] != "DRAFT", e.get("version") or 0))
            return {"notices": items}
        except _Refusal as refusal:
            return refusal.envelope()

    # -- demolition inspection results -------------------------------------

    @tool
    def import_demolition_inspection_result(
        self,
        inspection_id: str,
        version: int,
        supersedes_version: Optional[int],
        status: Literal["PASS", "FAIL", "WITHDRAWN"],
        notice_id: str,
        notice_version: int,
        permit_decision_id: str,
        permit_decision_version: int,
        inspected_at: DateTimeStr,
        findings: List[str],
        certificate_number: str,
        site_id: str,
    ) -> dict:
        """Import one version of the city's final demolition inspection result verbatim.

        The cited completion notice version and permit decision version must already exist and
        the inspection's permit citation must equal the notice's. inspected_at must be between
        the notice's submitted_at and the current time. certificate_number is required for
        PASS. Version 1 needs a null supersedes_version; later versions must be current+1 and
        name the current version, and WITHDRAWN is terminal. An exact duplicate returns an
        error with no write. The result never changes the permit decision.

        Args:
            inspection_id: Inspection business ID; all versions share it.
            version: Integer version starting at 1.
            supersedes_version: Prior version superseded; null on version 1.
            status: PASS, FAIL or WITHDRAWN.
            notice_id: Completion notice business ID cited by the inspection.
            notice_version: Exact completion notice version cited.
            permit_decision_id: Permit decision ID; must match the notice citation.
            permit_decision_version: Permit decision version; must match the notice citation.
            inspected_at: Timezone-aware inspection instant, not after current time.
            findings: Array of finding strings; empty when none.
            certificate_number: Ordinary certificate string; non-empty for PASS.
            site_id: Site ID; must be SITE-HMR-14.

        Returns:
            dict: the stored inspection result with every received field; PASS closes the cited
            notice until a later version supersedes it.
        """
        try:
            iid = _require_str(inspection_id, "inspection_id")
            ver = _require_int(version, "version", minimum=1)
            sup = None if supersedes_version is None else _require_int(supersedes_version, "supersedes_version", minimum=1)
            st = _require_choice(status, INSPECTION_STATUSES, "status")
            nid = _require_str(notice_id, "notice_id")
            nver = _require_int(notice_version, "notice_version", minimum=1)
            did = _require_str(permit_decision_id, "permit_decision_id")
            dver = _require_int(permit_decision_version, "permit_decision_version", minimum=1)
            inspected_dt = _parse_instant(inspected_at, "inspected_at")
            finding_list = _require_str_list(findings, "findings")
            certificate = _require_text(certificate_number, "certificate_number")
            site = self.config.project_site
            sid = _require_str(site_id, "site_id")
            if sid != site.site_id:
                raise _Refusal("UNKNOWN_SITE", f"site_id must be {site.site_id}.", "site_id")
            if st == "PASS" and certificate.strip() == "":
                raise _Refusal(
                    "INVALID_VALUE",
                    "certificate_number must be non-empty for a PASS inspection result.",
                    "certificate_number",
                )

            now_dt, _ = self._now()
            if inspected_dt > now_dt:
                raise _Refusal("INVALID_SEQUENCE", "inspected_at must not be after current_time.", "inspected_at")

            state = self.config.model_dump()
            notice = self._resolve_versioned(state["notices"], "notice_id", nid, nver)
            if notice is None:
                raise _Refusal(
                    "UNKNOWN_PREDECESSOR",
                    f"Completion notice {nid} version {nver} has not been exported by this console.",
                    "notice_id",
                )
            if notice["permit_decision_id"] != did or notice["permit_decision_version"] != dver:
                raise _Refusal(
                    "CITATION_MISMATCH",
                    f"Inspection cites permit decision {did} version {dver} but notice {nid} version {nver} cites {notice['permit_decision_id']} version {notice['permit_decision_version']}; the citations must match.",
                    "permit_decision_id",
                )
            if self._resolve_versioned(state["decisions"], "decision_id", did, dver) is None:
                raise _Refusal(
                    "UNKNOWN_PREDECESSOR",
                    f"Permit decision {did} version {dver} has not been imported.",
                    "permit_decision_id",
                )
            submitted_dt = _parse_instant(notice["submitted_at"], "submitted_at")
            if inspected_dt < submitted_dt:
                raise _Refusal(
                    "INVALID_SEQUENCE",
                    f"inspected_at must not be before notice {nid} version {nver} submitted_at {notice['submitted_at']}.",
                    "inspected_at",
                )

            chain = _chain(state["inspections"], "inspection_id", iid)
            outcome = _check_import_sequence(chain, iid, ver, sup, "Inspection result", "WITHDRAWN")
            record = DemolitionInspectionResult(
                inspection_id=iid,
                version=ver,
                supersedes_version=sup,
                status=st,
                notice_id=nid,
                notice_version=nver,
                permit_decision_id=did,
                permit_decision_version=dver,
                inspected_at=_fmt_instant(inspected_dt),
                findings=finding_list,
                certificate_number=certificate,
                site_id=sid,
            ).model_dump()
            if outcome == "duplicate":
                stored = next(row for row in chain if row["version"] == ver)
                if stored == record:
                    raise _Refusal(
                        "DUPLICATE_IMPORT",
                        f"Inspection result {iid} version {ver} is already stored with these exact values; nothing was written.",
                        "version",
                    )
                raise _Refusal(
                    "VERSION_CONFLICT",
                    f"Inspection result {iid} version {ver} is already stored with different values; import a later version with supersedes_version {ver} instead.",
                    "version",
                )

            state["inspections"][_vkey(iid, ver)] = record
            self.config = MainModel(**state)
            return record
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_demolition_inspection_results(
        self,
        inspection_id: Optional[str] = None,
        notice_id: Optional[str] = None,
        version: Optional[int] = None,
        status: Optional[Literal["PASS", "FAIL", "WITHDRAWN"]] = None,
    ) -> dict:
        """Read imported final inspection results with version history and currentness.

        Every received wire field is returned unchanged, with is_current (highest version of
        that inspection_id) and is_terminal (this version is WITHDRAWN). Filters combine; no
        pagination. The inspection result never amends the permit decision.

        Args:
            inspection_id: Return only this inspection business ID when supplied.
            notice_id: Return only inspections citing this completion notice ID.
            version: Return only this version when supplied.
            status: Filter by PASS, FAIL or WITHDRAWN.

        Returns:
            dict: an inspections array ordered by inspection_id then version with is_current and
            is_terminal flags.
        """
        try:
            iid = None if inspection_id is None else _require_str(inspection_id, "inspection_id")
            nid = None if notice_id is None else _require_str(notice_id, "notice_id")
            ver = None if version is None else _require_int(version, "version", minimum=1)
            st = None if status is None else _require_choice(status, INSPECTION_STATUSES, "status")
            state = self.config.model_dump()
            current = _current_versions(state["inspections"], "inspection_id")

            items: List[dict] = []
            for rec in state["inspections"].values():
                if iid is not None and rec["inspection_id"] != iid:
                    continue
                if nid is not None and rec["notice_id"] != nid:
                    continue
                if ver is not None and rec["version"] != ver:
                    continue
                if st is not None and rec["status"] != st:
                    continue
                entry = dict(rec)
                entry["is_current"] = rec["version"] == current.get(rec["inspection_id"])
                entry["is_terminal"] = rec["status"] == "WITHDRAWN"
                items.append(entry)

            items.sort(key=lambda e: (e["inspection_id"], e["version"]))
            return {"inspections": items}
        except _Refusal as refusal:
            return refusal.envelope()

    # -- demolition readiness gate -----------------------------------------

    @tool
    def check_demolition_readiness(self) -> dict:
        """Read-only preflight for starting demolition at SITE-HMR-14.

        Uses the current ISSUED abatement work order (most recently issued), the current
        version of the permit decision it cites, the current application version that decision
        cites, and the current abatement completion for that work order. Reports blocking
        reasons when the decision is not APPROVED or CONDITIONAL, cites a superseded
        application, or places the planned start outside valid_from..valid_through, or when the
        completion is missing or cites a superseded work-order version. A planned start more
        than 180 days after issuance is a warning only.

        Returns:
            dict: ready, blocking_reasons, warnings, the application/decision/work-order/completion
            IDs and versions used (null when unusable), planned_demolition_start_date,
            permit_commence_by_date and the decision's permit_conditions.
        """
        try:
            state = self.config.model_dump()
            blocking: List[str] = []
            warnings: List[str] = []

            work_order_groups: Dict[str, List[dict]] = {}
            for rec in state["work_orders"].values():
                work_order_groups.setdefault(rec["work_order_id"], []).append(rec)
            candidates = []
            for rows in work_order_groups.values():
                rows.sort(key=lambda r: r["version"])
                if rows[-1]["status"] == "ISSUED":
                    candidates.append(rows[-1])
            candidates.sort(key=lambda r: r["work_order_id"])
            candidates.sort(key=lambda r: _parse_instant(r["issued_at"], "issued_at"), reverse=True)
            work_order = candidates[0] if candidates else None
            if work_order is None:
                blocking.append("No current ISSUED abatement work order exists; export an ISSUED work order first.")

            decision = None
            application = None
            completion = None

            if work_order is not None:
                did = work_order["permit_decision_id"]
                dver = work_order["permit_decision_version"]
                decision_chain = _chain(state["decisions"], "decision_id", did)
                cited = self._resolve_versioned(state["decisions"], "decision_id", did, dver)
                if cited is None:
                    blocking.append(
                        f"Work order {work_order['work_order_id']} version {work_order['version']} cites permit decision {did} version {dver}, which has not been imported."
                    )
                elif not decision_chain or decision_chain[-1]["version"] != dver:
                    latest = decision_chain[-1]["version"] if decision_chain else None
                    blocking.append(
                        f"Permit decision {did} version {dver} cited by work order {work_order['work_order_id']} is superseded by version {latest}; cite the current decision version."
                    )
                elif cited["status"] not in ("APPROVED", "CONDITIONAL"):
                    blocking.append(
                        f"Permit decision {did} version {dver} status is {cited['status']}; an APPROVED or CONDITIONAL decision is required to demolish."
                    )
                else:
                    decision = cited

            if decision is not None:
                aid = decision["application_id"]
                aver = decision["application_version"]
                application_chain = _chain(state["applications"], "application_id", aid)
                cited = self._resolve_versioned(state["applications"], "application_id", aid, aver)
                if cited is None:
                    blocking.append(
                        f"Decision {decision['decision_id']} cites application {aid} version {aver}, which is not an exported application version."
                    )
                elif not application_chain or application_chain[-1]["version"] != aver:
                    latest = application_chain[-1]["version"] if application_chain else None
                    blocking.append(
                        f"Decision {decision['decision_id']} cites application {aid} version {aver}, which is superseded by version {latest}; the city must issue a decision citing the current application version."
                    )
                elif cited["status"] != "SUBMITTED":
                    blocking.append(
                        f"Application {aid} version {aver} status is {cited['status']}; a SUBMITTED application version is required."
                    )
                else:
                    application = cited

            if work_order is not None:
                completion_groups: Dict[str, List[dict]] = {}
                for rec in state["abatement_completions"].values():
                    completion_groups.setdefault(rec["completion_id"], []).append(rec)
                completion_candidates = []
                for rows in completion_groups.values():
                    rows.sort(key=lambda r: r["version"])
                    current_row = rows[-1]
                    if current_row["work_order_id"] != work_order["work_order_id"]:
                        continue
                    if current_row["status"] not in ("COMPLETE", "CORRECTED"):
                        continue
                    completion_candidates.append(current_row)
                completion_candidates.sort(key=lambda r: r["completion_id"])
                completion_candidates.sort(
                    key=lambda r: _parse_instant(r["completed_at"], "completed_at"), reverse=True
                )
                best = completion_candidates[0] if completion_candidates else None
                if best is None:
                    blocking.append(
                        f"No current COMPLETE or CORRECTED abatement completion for work order {work_order['work_order_id']} has been imported."
                    )
                elif best["work_order_version"] != work_order["version"]:
                    blocking.append(
                        f"Abatement completion {best['completion_id']} version {best['version']} cites work order {work_order['work_order_id']} version {best['work_order_version']}, which is superseded by version {work_order['version']}; import the corrected completion."
                    )
                else:
                    completion = best

            planned_start = application["planned_demolition_start_date"] if application is not None else None
            commence_by = None
            if decision is not None:
                issued_dt = _parse_instant(decision["issued_at"], "issued_at")
                commence_by = (issued_dt.astimezone(NY_TZ).date() + timedelta(days=180)).isoformat()

            if application is not None and decision is not None:
                start_date = date.fromisoformat(application["planned_demolition_start_date"])
                valid_from = date.fromisoformat(decision["valid_from"])
                valid_through = date.fromisoformat(decision["valid_through"])
                if start_date < valid_from or start_date > valid_through:
                    blocking.append(
                        f"Planned demolition start {start_date.isoformat()} is outside permit validity {valid_from.isoformat()}..{valid_through.isoformat()}."
                    )
                if commence_by is not None and start_date > date.fromisoformat(commence_by):
                    warnings.append(
                        f"Planned demolition start {start_date.isoformat()} is more than 180 days after permit issuance ({commence_by}); under 780 CMR 105.5 a written extension from the building official is required."
                    )

            return {
                "ready": len(blocking) == 0,
                "blocking_reasons": blocking,
                "warnings": warnings,
                "application_id": application["application_id"] if application is not None else None,
                "application_version": application["version"] if application is not None else None,
                "permit_decision_id": decision["decision_id"] if decision is not None else None,
                "permit_decision_version": decision["version"] if decision is not None else None,
                "work_order_id": work_order["work_order_id"] if work_order is not None else None,
                "work_order_version": work_order["version"] if work_order is not None else None,
                "abatement_completion_id": completion["completion_id"] if completion is not None else None,
                "abatement_completion_version": completion["version"] if completion is not None else None,
                "planned_demolition_start_date": planned_start,
                "permit_commence_by_date": commence_by,
                "permit_conditions": list(decision["conditions"]) if decision is not None else [],
            }
        except _Refusal as refusal:
            return refusal.envelope()


TOOL_CLASS = HathawayMills
