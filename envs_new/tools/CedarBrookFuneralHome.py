"""Cedar Brook Funeral Home — decedent custody, disposition permit applications and
cremation authorizations for Winooski Valley, Vermont.

The signed-in operator is the licensed arranger at Cedar Brook Funeral Home (FAC-FH-014).
This member holds its own local cases, custody events, next-of-kin authorizing agents,
received releases, filed permit applications, received permit decisions, issued cremation
authorizations and received cremation completions. It never decides jurisdiction, issues
permits, performs cremation or files the cremation record.
"""

from datetime import date, datetime, timezone
from typing import Dict, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool


NY_TZ = ZoneInfo("America/New_York")

FACILITY_HOSPITAL = "FAC-WVM-01"
FACILITY_EXAMINER = "FAC-MED-03"
FACILITY_FUNERAL_HOME = "FAC-FH-014"
FACILITY_CREMETORY = "FAC-CRM-02"

SIGNED_IN_STAFF_ID = "FH-ARR-07"
CREMATION_PROVIDER_ID = FACILITY_CREMETORY
CREMATION_PROVIDER_NAME = "Green Mountain Crematory"

RECORD_ACTIONS = ("SUBMIT", "CORRECT", "WITHDRAW")
AUTHORITY_TYPES = ("HOSPITAL_RELEASE", "MEDICAL_EXAMINER_CLEARANCE")
IMPLANT_FLAGS = ("NONE", "PACEMAKER", "OTHER_IMPLANT")
DISPOSITION_TYPES = ("BURIAL", "CREMATION")
DEATH_PLACE_TYPES = ("HOSPITAL", "RESIDENCE", "HOSPICE_FACILITY", "OTHER")
OUTCOMES = ("ISSUED", "DENIED", "REVISION_REQUIRED")
OUTCOME_REASONS = (
    "INCOMPLETE_CERTIFICATE_FACTS",
    "DISPOSITION_NOT_PERMITTED",
    "MEDICAL_EXAMINER_HOLD",
    "MISSING_RELEASE_REFERENCE",
    "OTHER",
)
CONTAINER_TYPES = ("COMBUSTIBLE_CONTAINER", "ALTERNATE_CONTAINER")
AGENT_RELATIONSHIPS = ("SPOUSE", "CHILD", "PARENT", "SIBLING", "OTHER")
PRIORITY_BASES = (
    "WRITTEN_DIRECTIVE",
    "SPOUSE",
    "CHILD_OR_MAJORITY_CHILDREN",
    "PARENTS",
    "SIBLING_OR_MAJORITY_SIBLINGS",
    "NEXT_OF_KIN",
    "GUARDIAN",
    "OTHER_WILLING_PERSON",
    "FUNERAL_DIRECTOR_ATTESTED",
)
RETORT_IDS = ("CR-01", "CR-02")
ID_VERIFICATION_METHODS = ("TWO_PERSON_ID_CHECK", "WITNESSED_METAL_TAG")
CREMAINS_DISPOSITIONS = ("RELEASED_TO_FUNERAL_HOME", "HELD_AT_CREMETORY")

AUTHORITY_BY_PARTY = {
    FACILITY_HOSPITAL: "HOSPITAL_RELEASE",
    FACILITY_EXAMINER: "MEDICAL_EXAMINER_CLEARANCE",
}

BASIS_RELATIONSHIP = {
    "SPOUSE": "SPOUSE",
    "CHILD_OR_MAJORITY_CHILDREN": "CHILD",
    "PARENTS": "PARENT",
    "SIBLING_OR_MAJORITY_SIBLINGS": "SIBLING",
}

ATTESTATION_BASES = ("NEXT_OF_KIN", "OTHER_WILLING_PERSON", "FUNERAL_DIRECTOR_ATTESTED")

RecordAction = Literal["SUBMIT", "CORRECT", "WITHDRAW"]
AuthorityType = Literal["HOSPITAL_RELEASE", "MEDICAL_EXAMINER_CLEARANCE"]
ImplantFlag = Literal["NONE", "PACEMAKER", "OTHER_IMPLANT"]
DispositionType = Literal["BURIAL", "CREMATION"]
DeathPlaceType = Literal["HOSPITAL", "RESIDENCE", "HOSPICE_FACILITY", "OTHER"]
Outcome = Literal["ISSUED", "DENIED", "REVISION_REQUIRED"]
OutcomeReason = Literal[
    "INCOMPLETE_CERTIFICATE_FACTS",
    "DISPOSITION_NOT_PERMITTED",
    "MEDICAL_EXAMINER_HOLD",
    "MISSING_RELEASE_REFERENCE",
    "OTHER",
]
ContainerType = Literal["COMBUSTIBLE_CONTAINER", "ALTERNATE_CONTAINER"]
AgentRelationship = Literal["SPOUSE", "CHILD", "PARENT", "SIBLING", "OTHER"]
PriorityBasis = Literal[
    "WRITTEN_DIRECTIVE",
    "SPOUSE",
    "CHILD_OR_MAJORITY_CHILDREN",
    "PARENTS",
    "SIBLING_OR_MAJORITY_SIBLINGS",
    "NEXT_OF_KIN",
    "GUARDIAN",
    "OTHER_WILLING_PERSON",
    "FUNERAL_DIRECTOR_ATTESTED",
]
IdVerificationMethod = Literal["TWO_PERSON_ID_CHECK", "WITNESSED_METAL_TAG"]
CremainsDisposition = Literal["RELEASED_TO_FUNERAL_HOME", "HELD_AT_CREMETORY"]
RetortId = Literal["CR-01", "CR-02"]


# ---------------------------------------------------------------------------
# low level helpers
# ---------------------------------------------------------------------------


class _Refusal(Exception):
    """A controlled business refusal; nothing has been written when it is raised."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    payload = {"code": code, "message": message}
    if field is not None:
        payload["field"] = field
    return {"success": False, "error": payload}


def _to_utc(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        raise ValueError("timestamp without a UTC offset")
    return parsed.astimezone(timezone.utc)


def _to_date(value: str) -> date:
    return datetime.strptime(value, "%Y-%m-%d").date()


def _ny_date(value: str) -> date:
    return _to_utc(value).astimezone(NY_TZ).date()


def _iso_z(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _as_text(value, field: str, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a string", field)
    if not allow_empty and value == "":
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a non-empty string", field)
    return value


def _as_optional_text(value, field: str, allow_empty: bool = False) -> Optional[str]:
    if value is None:
        return None
    return _as_text(value, field, allow_empty=allow_empty)


def _as_int(value, field: str, minimum: Optional[int] = None, allow_none: bool = False) -> Optional[int]:
    if value is None:
        if allow_none:
            return None
        raise _Refusal("INVALID_ARGUMENT", f"{field} is required and must be an integer", field)
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be an integer", field)
    if minimum is not None and value < minimum:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be at least {minimum}", field)
    return value


def _as_enum(value, field: str, allowed) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be one of {', '.join(allowed)}",
            field,
        )
    return value


def _parse_timestamp(value, field: str) -> datetime:
    text = _as_text(value, field)
    try:
        return _to_utc(text)
    except ValueError:
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be an ISO 8601 UTC timestamp such as 2026-03-10T13:05:00Z",
            field,
        )


def _parse_calendar_date(value, field: str) -> date:
    text = _as_text(value, field)
    if len(text) != 10 or text[4] != "-" or text[7] != "-":
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a calendar date formatted YYYY-MM-DD", field)
    try:
        return _to_date(text)
    except ValueError:
        raise _Refusal("INVALID_ARGUMENT", f"{field} is not a real calendar date", field)


def _family_rows(config, attribute: str, id_field: str, version_field: str, record_id: str):
    rows = [row for row in getattr(config, attribute).values() if getattr(row, id_field) == record_id]
    rows.sort(key=lambda row: getattr(row, version_field))
    return rows


def _current_row(config, attribute: str, id_field: str, version_field: str, record_id: str):
    rows = _family_rows(config, attribute, id_field, version_field, record_id)
    return rows[-1] if rows else None


def _current_release(config, release_id: str):
    return _current_row(config, "releases", "release_id", "release_version", release_id)


def _current_application(config, application_id: str):
    return _current_row(config, "applications", "application_id", "application_version", application_id)


def _current_decision(config, permit_id: str):
    return _current_row(config, "permit_decisions", "permit_id", "permit_version", permit_id)


def _current_authorization(config, authorization_id: str):
    return _current_row(
        config, "cremation_authorizations", "authorization_id", "authorization_version", authorization_id
    )


def _decision_version(config, permit_id: str, permit_version: int):
    for row in _family_rows(config, "permit_decisions", "permit_id", "permit_version", permit_id):
        if row.permit_version == permit_version:
            return row
    return None


def _current_decisions_for_application(config, application_id: str):
    families = {}
    for decision in config.permit_decisions.values():
        if decision.application_id != application_id:
            continue
        held = families.get(decision.permit_id)
        if held is None or decision.permit_version > held.permit_version:
            families[decision.permit_id] = decision
    return [families[key] for key in sorted(families)]


def _latest_decision_for_application(config, application_id: str):
    rows = _current_decisions_for_application(config, application_id)
    if not rows:
        return None
    rows.sort(key=lambda row: (row.issued_at, row.permit_id))
    return rows[-1]


def _current_applications(config) -> Dict[str, "DispositionPermitApplication"]:
    families: Dict[str, "DispositionPermitApplication"] = {}
    for row in config.applications.values():
        held = families.get(row.application_id)
        if held is None or row.application_version > held.application_version:
            families[row.application_id] = row
    return families


def _current_completions(config) -> Dict[str, "ReceivedCremationCompletion"]:
    families: Dict[str, "ReceivedCremationCompletion"] = {}
    for row in config.cremation_completions.values():
        held = families.get(row.cremation_id)
        if held is None or row.cremation_version > held.cremation_version:
            families[row.cremation_id] = row
    return families


def _current_custody(config, case_ref: str):
    events = [
        event
        for event in config.custody_events.values()
        if event.case_ref == case_ref and event.superseded_at is None
    ]
    events.sort(key=lambda event: (event.removed_at, event.custody_event_id))
    return events[-1] if events else None


def _current_agent(config, case_ref: str):
    agents = [
        agent
        for agent in config.authorizing_agents.values()
        if agent.case_ref == case_ref and agent.superseded_at is None
    ]
    agents.sort(key=lambda agent: (agent.recorded_at, agent.authorizing_agent_ref))
    return agents[-1] if agents else None


def _case_completions(config, case_ref: str):
    """Current completions for a case that are still active; a retired completion blocks nothing."""
    return [
        row
        for row in _current_completions(config).values()
        if row.case_ref == case_ref and row.retired_at is None
    ]


def _authorization_has_current_completion(config, authorization_id: str) -> bool:
    return any(
        row.authorization_id == authorization_id and row.retired_at is None
        for row in _current_completions(config).values()
    )


def _authorization_flags(config, auth: "CremationAuthorization") -> dict:
    terminal = _authorization_has_current_completion(config, auth.authorization_id)
    withdrawal_required = False
    recitation_required = False
    if auth.record_action != "WITHDRAW" and not terminal:
        decision = _current_decision(config, auth.permit_id)
        if decision is not None:
            if decision.outcome != "ISSUED":
                withdrawal_required = True
            elif decision.permit_version > auth.permit_version:
                recitation_required = True
    return {
        "withdrawal_required": withdrawal_required,
        "permit_recitation_required": recitation_required,
        "terminal": terminal,
    }


def _completion_flags(config, completion: "ReceivedCremationCompletion"):
    outside_validity = False
    exact = _decision_version(config, completion.permit_id, completion.permit_version)
    if exact is not None and exact.valid_through:
        try:
            outside_validity = _ny_date(completion.started_at) > _to_date(exact.valid_through)
        except ValueError:
            outside_validity = False
    outside_wait = False
    case = config.cases.get(completion.case_ref)
    if case is not None:
        try:
            outside_wait = _ny_date(completion.started_at) <= _to_date(case.death_date)
        except ValueError:
            outside_wait = False
    return outside_validity, outside_wait


# ---------------------------------------------------------------------------
# schema
# ---------------------------------------------------------------------------


class FacilityReference(BaseModel):
    facility_id: str = Field(description="Shared facility identifier, such as FAC-WVM-01.")
    facility_name: str = Field(description="Verbatim shared facility display name.")


class DecedentCase(BaseModel):
    case_ref: str = Field(description="DEC-YYYY-NNNN case key, preserved verbatim; never reused.")
    decedent_name: str = Field(description="Decedent name taken from the release or the local removal intake.")
    decedent_date_of_birth: str = Field(description="Calendar date YYYY-MM-DD evaluated in America/New_York.")
    death_date: str = Field(description="Calendar date YYYY-MM-DD evaluated in America/New_York.")
    death_place_type: DeathPlaceType = Field(
        description="HOSPITAL, RESIDENCE, HOSPICE_FACILITY or OTHER."
    )
    death_place_facility_id: Optional[str] = Field(
        default=None,
        description="Facility identifier; null unless death_place_type is HOSPITAL or HOSPICE_FACILITY.",
    )
    state_file_number: Optional[str] = Field(
        default=None,
        description="Local EDRS state file number; required before a permit application is exported.",
    )
    assigned_arranger_id: str = Field(
        default=SIGNED_IN_STAFF_ID, description="Cedar Brook arranger responsible for the case."
    )
    opened_at: str = Field(description="ISO 8601 UTC timestamp when the local case was opened.")


class CustodyEvent(BaseModel):
    custody_event_id: str = Field(description="Local custody event identifier, such as CUST-2026-0146.")
    case_ref: str = Field(description="Case whose remains were received.")
    release_id: Optional[str] = Field(
        default=None, description="Received release identifier for a release-backed pickup; null for a local intake."
    )
    release_version: Optional[int] = Field(
        default=None, ge=1, description="Release version cited at pickup; required with release_id."
    )
    local_intake_ref: Optional[str] = Field(
        default=None, description="INT-YYYY-NNNN local intake reference for a residence/hospice removal."
    )
    removed_at: str = Field(description="ISO 8601 UTC timestamp of the signed pickup or removal.")
    removed_from: str = Field(description="Facility identifier or RESIDENCE/OTHER label where custody was taken.")
    death_place_type: DeathPlaceType = Field(description="HOSPITAL, RESIDENCE, HOSPICE_FACILITY or OTHER.")
    death_place_facility_id: Optional[str] = Field(
        default=None, description="Facility identifier; null unless HOSPITAL or HOSPICE_FACILITY."
    )
    received_by_staff_id: str = Field(description="Cedar Brook staff member who received the remains.")
    signed_pickup_evidence: str = Field(description="Local description or reference of the signed pickup evidence.")
    custody_holder: str = Field(
        default=FACILITY_FUNERAL_HOME, description="Custody holder after the event; always FAC-FH-014."
    )
    supersedes_custody_event_id: Optional[str] = Field(
        default=None, description="Custody event this correction replaces."
    )
    superseded_at: Optional[str] = Field(
        default=None, description="ISO 8601 UTC timestamp when a later custody event replaced this one."
    )


class AuthorizingAgentRecord(BaseModel):
    authorizing_agent_ref: str = Field(description="Local agent reference such as NOK-2026-0146.")
    case_ref: str = Field(description="Case for which the person is the authorizing agent.")
    full_name: Optional[str] = Field(default=None, description="Agent name; null when not on file.")
    contact_note: Optional[str] = Field(default=None, description="Local contact note; never sent on a wire.")
    relationship: AgentRelationship = Field(description="SPOUSE, CHILD, PARENT, SIBLING or OTHER.")
    priority_basis: PriorityBasis = Field(description="Local priority basis under the right-to-disposition order.")
    evidence: str = Field(description="Local evidence basis: directive, ID, signed authorization or attestation.")
    recorded_at: str = Field(description="ISO 8601 UTC timestamp when this agent record was recorded.")
    recorded_by_staff_id: str = Field(description="Cedar Brook staff member who recorded the agent.")
    superseded_at: Optional[str] = Field(
        default=None, description="ISO 8601 UTC timestamp when a later agent record replaced this one."
    )


class ReceivedReleaseOfRemains(BaseModel):
    storage_key: str = Field(description="Local storage key combining release_id and version.")
    release_id: str = Field(description="Producer release identifier, preserved verbatim.")
    release_version: int = Field(ge=1, description="Integer version starting at 1; highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null only on version 1; otherwise the version replaced."
    )
    retired_at: Optional[str] = Field(default=None, description="ISO 8601 UTC retirement timestamp, or null.")
    retirement_reason: Optional[str] = Field(default=None, description="Retirement reason, or null.")
    case_ref: str = Field(description="Case reference preserved from the release wire.")
    releasing_party_id: str = Field(description="FAC-WVM-01 for a hospital release or FAC-MED-03 for a clearance.")
    releasing_party_name: str = Field(description="Verbatim releasing-party display name.")
    authority_type: AuthorityType = Field(description="HOSPITAL_RELEASE or MEDICAL_EXAMINER_CLEARANCE.")
    authority_record_id: str = Field(description="Producer authorization or examiner decision identifier.")
    authority_record_version: int = Field(ge=1, description="Producer authority record version cited by the release.")
    decedent_name: str = Field(description="Decedent name preserved from the release.")
    decedent_date_of_birth: str = Field(description="Calendar date YYYY-MM-DD preserved from the release.")
    death_date: str = Field(description="Calendar date YYYY-MM-DD preserved from the release.")
    implant_flag: ImplantFlag = Field(description="NONE, PACEMAKER or OTHER_IMPLANT.")
    personal_effects_note: str = Field(description="Free-text personal-effects note preserved from the wire.")
    released_at: str = Field(description="ISO 8601 UTC release timestamp.")
    released_by_staff_id: str = Field(description="Producer staff member who released the remains.")


class DispositionPermitApplication(BaseModel):
    storage_key: str = Field(description="Local storage key combining application_id and version.")
    application_id: str = Field(description="Application business identifier, such as DPA-2026-0217.")
    application_version: int = Field(ge=1, description="Integer version starting at 1; highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null only on version 1; otherwise the version replaced."
    )
    record_action: RecordAction = Field(description="SUBMIT, CORRECT or WITHDRAW.")
    case_ref: str = Field(description="Case reference cited by the application.")
    disposition_type: DispositionType = Field(description="BURIAL or CREMATION.")
    requested_provider_id: str = Field(description="Requested disposition provider identifier.")
    requested_provider_name: str = Field(description="Verbatim requested provider display name.")
    state_file_number: str = Field(description="EDRS state file number carried on this application version.")
    decedent_name: str = Field(description="Decedent name derived from the case.")
    decedent_date_of_birth: str = Field(description="Calendar date YYYY-MM-DD derived from the case.")
    death_date: str = Field(description="Calendar date YYYY-MM-DD derived from the case.")
    death_place_type: DeathPlaceType = Field(description="HOSPITAL, RESIDENCE, HOSPICE_FACILITY or OTHER.")
    death_place_facility_id: Optional[str] = Field(
        default=None, description="Facility identifier; null unless HOSPITAL or HOSPICE_FACILITY."
    )
    release_id: str = Field(description="Received release identifier, or the local intake reference.")
    release_version: int = Field(ge=1, description="Version of the cited release; 1 for a local intake reference.")
    requested_by_staff_id: str = Field(description="Cedar Brook staff member requesting the permit.")
    submitted_at: str = Field(description="ISO 8601 UTC export timestamp.")


class ReceivedPermitDecision(BaseModel):
    storage_key: str = Field(description="Local storage key combining permit_id and version.")
    permit_id: str = Field(description="Registrar permit identifier, preserved verbatim.")
    permit_version: int = Field(ge=1, description="Integer version starting at 1; highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null only on version 1; otherwise the version replaced."
    )
    application_id: str = Field(description="Application identifier this decision answers.")
    application_version: int = Field(ge=1, description="Specific application version this decision answers.")
    case_ref: str = Field(description="Case reference preserved from the decision.")
    disposition_type: DispositionType = Field(description="BURIAL or CREMATION; must match the cited application.")
    outcome: Outcome = Field(description="ISSUED, DENIED or REVISION_REQUIRED.")
    permit_number: Optional[str] = Field(default=None, description="Permit number; non-null only when ISSUED.")
    valid_through: Optional[str] = Field(
        default=None, description="Inclusive America/New_York calendar date; non-null only when ISSUED."
    )
    certified_copies: int = Field(default=0, ge=0, description="Certified-copy count; 0 unless ISSUED.")
    outcome_reason: Optional[OutcomeReason] = Field(
        default=None, description="Non-null when outcome is not ISSUED, null when ISSUED."
    )
    issued_at: str = Field(description="ISO 8601 UTC decision timestamp.")
    registrar_id: str = Field(description="Registrar staff identifier.")


class CremationAuthorization(BaseModel):
    storage_key: str = Field(description="Local storage key combining authorization_id and version.")
    authorization_id: str = Field(description="Authorization business identifier, such as CA-2026-0074.")
    authorization_version: int = Field(ge=1, description="Integer version starting at 1; highest is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null only on version 1; otherwise the version replaced."
    )
    record_action: RecordAction = Field(description="SUBMIT, CORRECT or WITHDRAW.")
    case_ref: str = Field(description="Case reference cited by the authorization.")
    permit_id: str = Field(description="Permit identifier cited from the current registrar decision.")
    permit_version: int = Field(ge=1, description="Permit version cited at export of this authorization version.")
    permit_number: str = Field(description="Permit number from the cited ISSUED decision.")
    valid_through: str = Field(description="Inclusive America/New_York validity date from the cited decision.")
    decedent_name: str = Field(description="Decedent name derived from the case.")
    decedent_date_of_birth: str = Field(description="Calendar date YYYY-MM-DD derived from the case.")
    implant_flag: ImplantFlag = Field(description="NONE, PACEMAKER or OTHER_IMPLANT.")
    container_type: ContainerType = Field(description="COMBUSTIBLE_CONTAINER or ALTERNATE_CONTAINER.")
    authorizing_agent_ref: str = Field(description="Current authorizing-agent reference for the case.")
    authorizing_agent_relationship: AgentRelationship = Field(description="Relationship of that agent to the decedent.")
    requested_cremation_date: str = Field(description="America/New_York calendar date requested for cremation.")
    authorized_by_staff_id: str = Field(description="Cedar Brook staff member issuing the authorization.")
    submitted_at: str = Field(description="ISO 8601 UTC export timestamp.")
    withdrawal_required: bool = Field(
        default=False,
        description="True when the current permit for this permit_id is non-ISSUED and no current completion exists.",
    )
    permit_recitation_required: bool = Field(
        default=False,
        description="True when the permit stays ISSUED at a higher version than cited and no current completion exists.",
    )
    terminal: bool = Field(
        default=False, description="True when a current non-retired completion cites this authorization."
    )


class ReceivedCremationCompletion(BaseModel):
    storage_key: str = Field(description="Local storage key combining cremation_id and version.")
    cremation_id: str = Field(description="Crematory completion identifier, preserved verbatim.")
    cremation_version: int = Field(ge=1, description="Integer version starting at 1; highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null only on version 1; otherwise the version replaced."
    )
    retired_at: Optional[str] = Field(default=None, description="ISO 8601 UTC retirement timestamp, or null.")
    retirement_reason: Optional[str] = Field(default=None, description="Retirement reason, or null.")
    authorization_id: str = Field(description="Authorization identifier cited by the completion.")
    authorization_version: int = Field(ge=1, description="Specific authorization version cited by the completion.")
    case_ref: str = Field(description="Case reference preserved from the completion.")
    permit_id: str = Field(description="Permit identifier cited by the completion.")
    permit_version: int = Field(ge=1, description="Permit version cited by the completion.")
    retort_id: RetortId = Field(description="CR-01 or CR-02.")
    id_verification_method: IdVerificationMethod = Field(
        description="TWO_PERSON_ID_CHECK or WITNESSED_METAL_TAG."
    )
    metal_tag_number: str = Field(description="Metal identification tag number used for the run.")
    started_at: str = Field(description="ISO 8601 UTC cremation start timestamp.")
    completed_at: str = Field(description="ISO 8601 UTC cremation completion timestamp.")
    cremains_weight_grams: int = Field(ge=0, description="Cremains weight in whole grams.")
    cremains_container_id: str = Field(description="Cremains container identifier.")
    seal_number: str = Field(description="Container seal number.")
    cremains_disposition: CremainsDisposition = Field(
        description="RELEASED_TO_FUNERAL_HOME or HELD_AT_CREMETORY."
    )
    crematory_operator_id: str = Field(description="Crematory operator identifier.")
    outside_permit_validity: bool = Field(
        default=False,
        description="True when the start date falls after the cited permit version's valid_through.",
    )
    outside_waiting_period: bool = Field(
        default=False,
        description="True when the start date is not later than the case death_date under the next-day rule.",
    )


def _opening_facilities() -> Dict[str, FacilityReference]:
    return {
        FACILITY_HOSPITAL: FacilityReference(
            facility_id=FACILITY_HOSPITAL, facility_name="Winooski Valley Medical Center"
        ),
        FACILITY_EXAMINER: FacilityReference(
            facility_id=FACILITY_EXAMINER, facility_name="Winooski District Medical Examiner Office"
        ),
        FACILITY_FUNERAL_HOME: FacilityReference(
            facility_id=FACILITY_FUNERAL_HOME, facility_name="Cedar Brook Funeral Home"
        ),
        FACILITY_CREMETORY: FacilityReference(
            facility_id=FACILITY_CREMETORY, facility_name=CREMATION_PROVIDER_NAME
        ),
    }


def _opening_cases() -> Dict[str, DecedentCase]:
    case = DecedentCase(
        case_ref="DEC-2026-0146",
        decedent_name="Margaret A. Doyle",
        decedent_date_of_birth="1941-07-02",
        death_date="2026-03-09",
        death_place_type="HOSPITAL",
        death_place_facility_id=FACILITY_HOSPITAL,
        state_file_number="VT-2026-011482",
        assigned_arranger_id=SIGNED_IN_STAFF_ID,
        opened_at="2026-03-10T11:40:00Z",
    )
    return {case.case_ref: case}


def _opening_custody_events() -> Dict[str, CustodyEvent]:
    event = CustodyEvent(
        custody_event_id="CUST-2026-0146",
        case_ref="DEC-2026-0146",
        release_id="REL-2026-0092",
        release_version=1,
        local_intake_ref=None,
        removed_at="2026-03-10T13:05:00Z",
        removed_from=FACILITY_HOSPITAL,
        death_place_type="HOSPITAL",
        death_place_facility_id=FACILITY_HOSPITAL,
        received_by_staff_id=SIGNED_IN_STAFF_ID,
        signed_pickup_evidence="Signed pickup record",
        custody_holder=FACILITY_FUNERAL_HOME,
        supersedes_custody_event_id=None,
        superseded_at=None,
    )
    return {event.custody_event_id: event}


def _opening_agents() -> Dict[str, AuthorizingAgentRecord]:
    agent = AuthorizingAgentRecord(
        authorizing_agent_ref="NOK-2026-0146",
        case_ref="DEC-2026-0146",
        full_name=None,
        contact_note="Daughter on file at 802-555-0143; not yet reached.",
        relationship="CHILD",
        priority_basis="CHILD_OR_MAJORITY_CHILDREN",
        evidence="Daughter on file; not yet reached.",
        recorded_at="2026-03-10T13:05:00Z",
        recorded_by_staff_id=SIGNED_IN_STAFF_ID,
        superseded_at=None,
    )
    return {agent.authorizing_agent_ref: agent}


def _opening_releases() -> Dict[str, ReceivedReleaseOfRemains]:
    release = ReceivedReleaseOfRemains(
        storage_key="REL-2026-0092#v1",
        release_id="REL-2026-0092",
        release_version=1,
        supersedes_version=None,
        retired_at=None,
        retirement_reason=None,
        case_ref="DEC-2026-0146",
        releasing_party_id=FACILITY_HOSPITAL,
        releasing_party_name="Winooski Valley Medical Center",
        authority_type="HOSPITAL_RELEASE",
        authority_record_id="HRA-2026-0146",
        authority_record_version=1,
        decedent_name="Margaret A. Doyle",
        decedent_date_of_birth="1941-07-02",
        death_date="2026-03-09",
        implant_flag="NONE",
        personal_effects_note="Gold ring and eyeglasses released in a labeled bag.",
        released_at="2026-03-10T11:40:00Z",
        released_by_staff_id="MORGUE-COORD-02",
    )
    return {release.storage_key: release}


def _opening_applications() -> Dict[str, DispositionPermitApplication]:
    application = DispositionPermitApplication(
        storage_key="DPA-2026-0217#v1",
        application_id="DPA-2026-0217",
        application_version=1,
        supersedes_version=None,
        record_action="SUBMIT",
        case_ref="DEC-2026-0146",
        disposition_type="CREMATION",
        requested_provider_id=CREMATION_PROVIDER_ID,
        requested_provider_name=CREMATION_PROVIDER_NAME,
        state_file_number="VT-2026-011482",
        decedent_name="Margaret A. Doyle",
        decedent_date_of_birth="1941-07-02",
        death_date="2026-03-09",
        death_place_type="HOSPITAL",
        death_place_facility_id=FACILITY_HOSPITAL,
        release_id="REL-2026-0092",
        release_version=1,
        requested_by_staff_id=SIGNED_IN_STAFF_ID,
        submitted_at="2026-03-10T13:20:00Z",
    )
    return {application.storage_key: application}


class CedarBrookFuneralHomeState(BaseModel):
    current_time: str = Field(
        default="2026-03-10T14:00:00+00:00",
        description="Current instant as ISO 8601 with UTC offset; owned and advanced by the runtime.",
    )
    facilities: Dict[str, FacilityReference] = Field(
        default_factory=_opening_facilities, description="Shared reference rows keyed by facility_id."
    )
    cases: Dict[str, DecedentCase] = Field(
        default_factory=_opening_cases, description="Local arrangement files keyed by case_ref."
    )
    custody_events: Dict[str, CustodyEvent] = Field(
        default_factory=_opening_custody_events, description="Custody events keyed by custody_event_id."
    )
    authorizing_agents: Dict[str, AuthorizingAgentRecord] = Field(
        default_factory=_opening_agents, description="Agent records keyed by authorizing_agent_ref."
    )
    releases: Dict[str, ReceivedReleaseOfRemains] = Field(
        default_factory=_opening_releases, description="Received release versions keyed by storage_key."
    )
    applications: Dict[str, DispositionPermitApplication] = Field(
        default_factory=_opening_applications, description="Application versions keyed by storage_key."
    )
    permit_decisions: Dict[str, ReceivedPermitDecision] = Field(
        default_factory=dict, description="Received permit decision versions keyed by storage_key."
    )
    cremation_authorizations: Dict[str, CremationAuthorization] = Field(
        default_factory=dict, description="Cremation authorization versions keyed by storage_key."
    )
    cremation_completions: Dict[str, ReceivedCremationCompletion] = Field(
        default_factory=dict, description="Received completion versions keyed by storage_key."
    )
    custody_seq: int = Field(default=146, ge=0, description="Last issued CUST custody event number.")
    intake_seq: int = Field(default=0, ge=0, description="Fallback counter for local intake references.")
    agent_seq: int = Field(default=146, ge=0, description="Last issued NOK authorizing agent number.")
    application_seq: int = Field(default=217, ge=0, description="Last issued DPA application number.")
    authorization_seq: int = Field(default=0, ge=0, description="Last issued CA authorization number.")


DATABASE_SCHEMA = [
    FacilityReference,
    DecedentCase,
    CustodyEvent,
    AuthorizingAgentRecord,
    ReceivedReleaseOfRemains,
    DispositionPermitApplication,
    ReceivedPermitDecision,
    CremationAuthorization,
    ReceivedCremationCompletion,
    CedarBrookFuneralHomeState,
]


AUTHORING_POLICY = {
    "seed": [
        "/facilities",
        "/cases",
        "/custody_events",
        "/authorizing_agents",
        "/releases",
        "/applications",
        "/permit_decisions",
        "/cremation_authorizations",
        "/cremation_completions",
    ],
    "advance": [
        "/releases",
        "/permit_decisions",
        "/cremation_completions",
    ],
    "protected": [
        "/current_time",
        "/cases/*/case_ref",
        "/custody_events/*/custody_event_id",
        "/authorizing_agents/*/authorizing_agent_ref",
        "/releases/*/release_id",
        "/releases/*/release_version",
        "/applications/*/application_id",
        "/applications/*/application_version",
        "/permit_decisions/*/permit_id",
        "/permit_decisions/*/permit_version",
        "/cremation_authorizations/*/authorization_id",
        "/cremation_authorizations/*/authorization_version",
        "/cremation_completions/*/cremation_id",
        "/cremation_completions/*/cremation_version",
    ],
    "collections": {
        "/facilities": {"key": "facility_id"},
        "/cases": {"key": "case_ref"},
        "/custody_events": {"key": "custody_event_id", "counter": "/custody_seq"},
        "/authorizing_agents": {"key": "authorizing_agent_ref", "counter": "/agent_seq"},
        "/releases": {"key": "storage_key"},
        "/applications": {"key": "storage_key"},
        "/permit_decisions": {"key": "storage_key"},
        "/cremation_authorizations": {"key": "storage_key"},
        "/cremation_completions": {"key": "storage_key"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the domain links an authoring edit must not break; never mutates its inputs."""
    cases = after.get("cases") or {}
    custody = after.get("custody_events") or {}
    agents = after.get("authorizing_agents") or {}
    releases = after.get("releases") or {}
    applications = after.get("applications") or {}
    decisions = after.get("permit_decisions") or {}
    authorizations = after.get("cremation_authorizations") or {}
    completions = after.get("cremation_completions") or {}

    release_versions: Dict[str, Dict[int, dict]] = {}
    for row in releases.values():
        release_versions.setdefault(row.get("release_id"), {})[row.get("release_version")] = row
    application_versions: Dict[str, Dict[int, dict]] = {}
    for row in applications.values():
        application_versions.setdefault(row.get("application_id"), {})[row.get("application_version")] = row
    decision_versions: Dict[str, Dict[int, dict]] = {}
    for row in decisions.values():
        decision_versions.setdefault(row.get("permit_id"), {})[row.get("permit_version")] = row
    authorization_versions: Dict[str, Dict[int, dict]] = {}
    for row in authorizations.values():
        authorization_versions.setdefault(row.get("authorization_id"), {})[row.get("authorization_version")] = row

    current_custody: Dict[str, str] = {}
    for key in sorted(custody):
        event = custody[key]
        case_ref = event.get("case_ref")
        if case_ref not in cases:
            raise ValueError(
                f"custody event {key}: case_ref {case_ref} is not a case in /cases; record the case first"
            )
        release_id = event.get("release_id")
        if release_id is None:
            if not event.get("local_intake_ref"):
                raise ValueError(
                    f"custody event {key}: a local intake must set local_intake_ref such as INT-2026-0146"
                )
        else:
            family = release_versions.get(release_id)
            if not family:
                raise ValueError(
                    f"custody event {key}: release_id {release_id} is not in /releases; import the release first"
                )
            version = event.get("release_version")
            if version not in family:
                raise ValueError(
                    f"custody event {key}: release {release_id} version {version} is not stored"
                )
            held_case = family[version].get("case_ref")
            if held_case != case_ref:
                raise ValueError(
                    f"custody event {key}: release {release_id} v{version} belongs to case {held_case}, not {case_ref}"
                )
        if event.get("superseded_at") is None:
            if case_ref in current_custody:
                raise ValueError(
                    f"custody event {key}: case {case_ref} already has current custody event "
                    f"{current_custody[case_ref]}; set superseded_at on one of them"
                )
            current_custody[case_ref] = key

    current_agent: Dict[str, str] = {}
    for key in sorted(agents):
        agent = agents[key]
        case_ref = agent.get("case_ref")
        if case_ref not in cases:
            raise ValueError(
                f"authorizing agent {key}: case_ref {case_ref} is not a case in /cases"
            )
        if agent.get("superseded_at") is None:
            if case_ref in current_agent:
                raise ValueError(
                    f"authorizing agent {key}: case {case_ref} already has current agent "
                    f"{current_agent[case_ref]}; only one agent may be current"
                )
            current_agent[case_ref] = key

    local_intakes = {
        event.get("local_intake_ref") for event in custody.values() if event.get("local_intake_ref")
    }
    for key in sorted(applications):
        application = applications[key]
        case_ref = application.get("case_ref")
        if case_ref not in cases:
            raise ValueError(
                f"application {key}: case_ref {case_ref} is not a case in /cases"
            )
        release_id = application.get("release_id")
        family = release_versions.get(release_id)
        if family:
            version = application.get("release_version")
            if version not in family:
                raise ValueError(
                    f"application {key}: cited release {release_id} version {version} is not stored"
                )
            held_case = family[version].get("case_ref")
            if held_case != case_ref:
                raise ValueError(
                    f"application {key}: cited release {release_id} v{version} belongs to case {held_case}, not {case_ref}"
                )
        else:
            if release_id not in local_intakes:
                raise ValueError(
                    f"application {key}: release_id {release_id} is neither a stored release nor a local intake reference"
                )
            if application.get("release_version") != 1:
                raise ValueError(
                    f"application {key}: a local intake reference is always cited with release_version 1"
                )

    for key in sorted(decisions):
        decision = decisions[key]
        family = application_versions.get(decision.get("application_id"))
        if not family:
            raise ValueError(
                f"permit decision {key}: application_id {decision.get('application_id')} is not in /applications"
            )
        application = family.get(decision.get("application_version"))
        if application is None:
            raise ValueError(
                f"permit decision {key}: application {decision.get('application_id')} "
                f"version {decision.get('application_version')} is not stored"
            )
        if application.get("case_ref") != decision.get("case_ref"):
            raise ValueError(
                f"permit decision {key}: case_ref {decision.get('case_ref')} does not match the cited "
                f"application case {application.get('case_ref')}"
            )
        if application.get("disposition_type") != decision.get("disposition_type"):
            raise ValueError(
                f"permit decision {key}: disposition_type {decision.get('disposition_type')} does not match the "
                f"cited application disposition {application.get('disposition_type')}"
            )

    for key in sorted(authorizations):
        authorization = authorizations[key]
        family = decision_versions.get(authorization.get("permit_id"))
        if not family:
            raise ValueError(
                f"cremation authorization {key}: permit_id {authorization.get('permit_id')} is not in /permit_decisions"
            )
        decision = family.get(authorization.get("permit_version"))
        if decision is None:
            raise ValueError(
                f"cremation authorization {key}: permit {authorization.get('permit_id')} "
                f"version {authorization.get('permit_version')} is not stored"
            )
        case_ref = authorization.get("case_ref")
        if case_ref not in cases:
            raise ValueError(
                f"cremation authorization {key}: case_ref {case_ref} is not a case in /cases"
            )
        if decision.get("case_ref") != case_ref:
            raise ValueError(
                f"cremation authorization {key}: cited permit belongs to case {decision.get('case_ref')}, not {case_ref}"
            )
        agent = agents.get(authorization.get("authorizing_agent_ref"))
        if agent is None:
            raise ValueError(
                f"cremation authorization {key}: authorizing_agent_ref "
                f"{authorization.get('authorizing_agent_ref')} is not in /authorizing_agents"
            )
        if agent.get("case_ref") != case_ref:
            raise ValueError(
                f"cremation authorization {key}: authorizing agent belongs to case {agent.get('case_ref')}, not {case_ref}"
            )

    for key in sorted(completions):
        completion = completions[key]
        family = authorization_versions.get(completion.get("authorization_id"))
        if not family:
            raise ValueError(
                f"cremation completion {key}: authorization_id {completion.get('authorization_id')} is not stored"
            )
        authorization = family.get(completion.get("authorization_version"))
        if authorization is None:
            raise ValueError(
                f"cremation completion {key}: authorization {completion.get('authorization_id')} "
                f"version {completion.get('authorization_version')} is not stored"
            )
        if authorization.get("case_ref") != completion.get("case_ref"):
            raise ValueError(
                f"cremation completion {key}: case_ref {completion.get('case_ref')} does not match the cited "
                f"authorization case {authorization.get('case_ref')}"
            )
        if (
            authorization.get("permit_id") != completion.get("permit_id")
            or authorization.get("permit_version") != completion.get("permit_version")
        ):
            raise ValueError(
                f"cremation completion {key}: cited permit must equal the authorization's permit "
                f"{authorization.get('permit_id')} v{authorization.get('permit_version')}"
            )


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------


class CedarBrookFuneralHome:
    """Cedar Brook Funeral Home arranger desk for Winooski Valley decedent disposition."""

    def __init__(self, config: dict):
        self.config = CedarBrookFuneralHomeState(**config)

    # -- clock -------------------------------------------------------------
    def _now(self) -> datetime:
        try:
            return _to_utc(self.config.current_time)
        except ValueError:
            raise _Refusal("CLOCK_INVALID", "current_time must be an ISO 8601 timestamp with a UTC offset")

    def _now_iso(self) -> str:
        return _iso_z(self._now())

    def _today_ny(self) -> date:
        return self._now().astimezone(NY_TZ).date()

    def _now_year(self) -> int:
        return self._today_ny().year

    # -- identifiers -------------------------------------------------------
    def _alloc(self, config, counter_field: str, prefix: str, taken) -> str:
        number = getattr(config, counter_field) or 0
        year = self._now_year()
        while True:
            number += 1
            candidate = f"{prefix}-{year}-{number:04d}"
            if not taken(candidate):
                setattr(config, counter_field, number)
                return candidate

    def _alloc_application_id(self, config) -> str:
        return self._alloc(
            config,
            "application_seq",
            "DPA",
            lambda candidate: any(
                row.application_id == candidate for row in config.applications.values()
            ),
        )

    def _alloc_authorization_id(self, config) -> str:
        return self._alloc(
            config,
            "authorization_seq",
            "CA",
            lambda candidate: any(
                row.authorization_id == candidate for row in config.cremation_authorizations.values()
            ),
        )

    def _alloc_custody_event_id(self, config) -> str:
        return self._alloc(
            config,
            "custody_seq",
            "CUST",
            lambda candidate: candidate in config.custody_events,
        )

    def _alloc_agent_ref(self, config) -> str:
        return self._alloc(
            config,
            "agent_seq",
            "NOK",
            lambda candidate: candidate in config.authorizing_agents,
        )

    def _local_intake_ref(self, config, case_ref: str) -> str:
        digits = ""
        for character in reversed(case_ref):
            if character.isdigit():
                digits = character + digits
            else:
                break
        year = self._now_year()
        used = {
            event.local_intake_ref
            for event in config.custody_events.values()
            if event.local_intake_ref
        }
        if digits and f"INT-{year}-{digits}" not in used:
            return f"INT-{year}-{digits}"
        number = config.intake_seq or 0
        while True:
            number += 1
            candidate = f"INT-{year}-{number:04d}"
            if candidate not in used:
                config.intake_seq = number
                return candidate

    # -- serializers -------------------------------------------------------
    def _release_wire(self, row: ReceivedReleaseOfRemains) -> dict:
        return {
            "release_id": row.release_id,
            "release_version": row.release_version,
            "supersedes_version": row.supersedes_version,
            "retired_at": row.retired_at,
            "retirement_reason": row.retirement_reason,
            "case_ref": row.case_ref,
            "releasing_party_id": row.releasing_party_id,
            "releasing_party_name": row.releasing_party_name,
            "authority_type": row.authority_type,
            "authority_record_id": row.authority_record_id,
            "authority_record_version": row.authority_record_version,
            "decedent_name": row.decedent_name,
            "decedent_date_of_birth": row.decedent_date_of_birth,
            "death_date": row.death_date,
            "implant_flag": row.implant_flag,
            "personal_effects_note": row.personal_effects_note,
            "released_at": row.released_at,
            "released_by_staff_id": row.released_by_staff_id,
        }

    def _application_wire(self, row: DispositionPermitApplication) -> dict:
        return {
            "application_id": row.application_id,
            "application_version": row.application_version,
            "supersedes_version": row.supersedes_version,
            "record_action": row.record_action,
            "case_ref": row.case_ref,
            "disposition_type": row.disposition_type,
            "requested_provider_id": row.requested_provider_id,
            "requested_provider_name": row.requested_provider_name,
            "state_file_number": row.state_file_number,
            "decedent_name": row.decedent_name,
            "decedent_date_of_birth": row.decedent_date_of_birth,
            "death_date": row.death_date,
            "death_place_type": row.death_place_type,
            "death_place_facility_id": row.death_place_facility_id,
            "release_id": row.release_id,
            "release_version": row.release_version,
            "requested_by_staff_id": row.requested_by_staff_id,
            "submitted_at": row.submitted_at,
        }

    def _decision_wire(self, row: ReceivedPermitDecision) -> dict:
        return {
            "permit_id": row.permit_id,
            "permit_version": row.permit_version,
            "supersedes_version": row.supersedes_version,
            "application_id": row.application_id,
            "application_version": row.application_version,
            "case_ref": row.case_ref,
            "disposition_type": row.disposition_type,
            "outcome": row.outcome,
            "permit_number": row.permit_number,
            "valid_through": row.valid_through,
            "certified_copies": row.certified_copies,
            "outcome_reason": row.outcome_reason,
            "issued_at": row.issued_at,
            "registrar_id": row.registrar_id,
        }

    def _authorization_wire(self, row: CremationAuthorization) -> dict:
        return {
            "authorization_id": row.authorization_id,
            "authorization_version": row.authorization_version,
            "supersedes_version": row.supersedes_version,
            "record_action": row.record_action,
            "case_ref": row.case_ref,
            "permit_id": row.permit_id,
            "permit_version": row.permit_version,
            "permit_number": row.permit_number,
            "valid_through": row.valid_through,
            "decedent_name": row.decedent_name,
            "decedent_date_of_birth": row.decedent_date_of_birth,
            "implant_flag": row.implant_flag,
            "container_type": row.container_type,
            "authorizing_agent_ref": row.authorizing_agent_ref,
            "authorizing_agent_relationship": row.authorizing_agent_relationship,
            "requested_cremation_date": row.requested_cremation_date,
            "authorized_by_staff_id": row.authorized_by_staff_id,
            "submitted_at": row.submitted_at,
        }

    def _completion_wire(self, row: ReceivedCremationCompletion) -> dict:
        return {
            "cremation_id": row.cremation_id,
            "cremation_version": row.cremation_version,
            "supersedes_version": row.supersedes_version,
            "retired_at": row.retired_at,
            "retirement_reason": row.retirement_reason,
            "authorization_id": row.authorization_id,
            "authorization_version": row.authorization_version,
            "case_ref": row.case_ref,
            "permit_id": row.permit_id,
            "permit_version": row.permit_version,
            "retort_id": row.retort_id,
            "id_verification_method": row.id_verification_method,
            "metal_tag_number": row.metal_tag_number,
            "started_at": row.started_at,
            "completed_at": row.completed_at,
            "cremains_weight_grams": row.cremains_weight_grams,
            "cremains_container_id": row.cremains_container_id,
            "seal_number": row.seal_number,
            "cremains_disposition": row.cremains_disposition,
            "crematory_operator_id": row.crematory_operator_id,
        }

    def _authorization_payload(self, config, row: CremationAuthorization, include_current: bool = True) -> dict:
        payload = self._authorization_wire(row)
        payload.update(_authorization_flags(config, row))
        if include_current:
            current = _current_authorization(config, row.authorization_id)
            payload["current"] = current is not None and current.authorization_version == row.authorization_version
        return payload

    def _completion_payload(self, config, row: ReceivedCremationCompletion, include_current: bool = True) -> dict:
        outside_validity, outside_wait = _completion_flags(config, row)
        payload = self._completion_wire(row)
        payload["outside_permit_validity"] = outside_validity
        payload["outside_waiting_period"] = outside_wait
        if include_current:
            current = _current_row(
                config, "cremation_completions", "cremation_id", "cremation_version", row.cremation_id
            )
            payload["current"] = current is not None and current.cremation_version == row.cremation_version
        return payload

    def _case_payload(self, case: DecedentCase) -> dict:
        return {
            "case_ref": case.case_ref,
            "decedent_name": case.decedent_name,
            "decedent_date_of_birth": case.decedent_date_of_birth,
            "death_date": case.death_date,
            "death_place_type": case.death_place_type,
            "death_place_facility_id": case.death_place_facility_id,
            "state_file_number": case.state_file_number,
            "assigned_arranger_id": case.assigned_arranger_id,
            "opened_at": case.opened_at,
        }

    def _custody_payload(self, event: CustodyEvent, include_current: bool = True) -> dict:
        payload = {
            "custody_event_id": event.custody_event_id,
            "case_ref": event.case_ref,
            "release_id": event.release_id,
            "release_version": event.release_version,
            "local_intake_ref": event.local_intake_ref,
            "removed_at": event.removed_at,
            "removed_from": event.removed_from,
            "death_place_type": event.death_place_type,
            "death_place_facility_id": event.death_place_facility_id,
            "received_by_staff_id": event.received_by_staff_id,
            "signed_pickup_evidence": event.signed_pickup_evidence,
            "custody_holder": event.custody_holder,
            "supersedes_custody_event_id": event.supersedes_custody_event_id,
            "superseded_at": event.superseded_at,
        }
        if include_current:
            payload["current"] = event.superseded_at is None
        return payload

    def _agent_payload(self, agent: AuthorizingAgentRecord, include_current: bool = True) -> dict:
        payload = {
            "authorizing_agent_ref": agent.authorizing_agent_ref,
            "case_ref": agent.case_ref,
            "full_name": agent.full_name,
            "contact_note": agent.contact_note,
            "relationship": agent.relationship,
            "priority_basis": agent.priority_basis,
            "evidence": agent.evidence,
            "recorded_at": agent.recorded_at,
            "recorded_by_staff_id": agent.recorded_by_staff_id,
            "superseded_at": agent.superseded_at,
        }
        if include_current:
            payload["current"] = agent.superseded_at is None
        return payload

    # -- flag maintenance --------------------------------------------------
    def _refresh_flags(self, config) -> None:
        for authorization in config.cremation_authorizations.values():
            flags = _authorization_flags(config, authorization)
            authorization.withdrawal_required = flags["withdrawal_required"]
            authorization.permit_recitation_required = flags["permit_recitation_required"]
            authorization.terminal = flags["terminal"]
        for completion in config.cremation_completions.values():
            outside_validity, outside_wait = _completion_flags(config, completion)
            completion.outside_permit_validity = outside_validity
            completion.outside_waiting_period = outside_wait

    def _commit(self, candidate, mode: str) -> None:
        try:
            validate_authoring(self.config.model_dump(), candidate.model_dump(), mode)
        except ValueError as exc:
            raise _Refusal("AUTHORING_INVALID", str(exc))
        self._refresh_flags(candidate)
        self.config = candidate

    # -- read tools --------------------------------------------------------
    @tool
    def list_facility_references(self) -> dict:
        """List the shared facility references held by Cedar Brook.

        Returns:
            Dict with facilities, ordered by facility_id, each carrying facility_id and facility_name to use in
            death_place_facility_id, requested provider and release validation.
        """
        rows = sorted(self.config.facilities.values(), key=lambda row: row.facility_id)
        return {
            "facilities": [
                {"facility_id": row.facility_id, "facility_name": row.facility_name} for row in rows
            ]
        }

    @tool
    def list_cases(self, case_ref: Optional[str] = None, page: int = 1, page_size: int = 20) -> dict:
        """List Cedar Brook cases with their current custody and authorizing-agent references.

        Args:
            case_ref: Optional exact case reference filter.
            page: Page number starting at 1.
            page_size: Rows per page, from 1 to 100.

        Returns:
            Dict with cases ordered by opened_at descending, plus page, page_size and total; each case summary
            names current_custody_event_id and current_authorizing_agent_ref for use in later calls.
        """
        try:
            if case_ref is not None:
                case_ref = _as_text(case_ref, "case_ref")
            page_number = _as_int(page, "page", minimum=1)
            size = _as_int(page_size, "page_size", minimum=1)
            if size > 100:
                raise _Refusal(
                    "INVALID_PAGINATION",
                    "page must be at least 1 and page_size must be between 1 and 100",
                    "page_size",
                )
        except _Refusal as exc:
            return _error(exc.code, exc.message, exc.field)

        rows = list(self.config.cases.values())
        if case_ref is not None:
            rows = [row for row in rows if row.case_ref == case_ref]
        rows.sort(key=lambda row: (row.opened_at, row.case_ref), reverse=True)
        total = len(rows)
        start = (page_number - 1) * size
        window = rows[start : start + size]
        cases = []
        for row in window:
            custody = _current_custody(self.config, row.case_ref)
            agent = _current_agent(self.config, row.case_ref)
            cases.append(
                {
                    "case_ref": row.case_ref,
                    "decedent_name": row.decedent_name,
                    "death_date": row.death_date,
                    "death_place_type": row.death_place_type,
                    "death_place_facility_id": row.death_place_facility_id,
                    "state_file_number": row.state_file_number,
                    "assigned_arranger_id": row.assigned_arranger_id,
                    "opened_at": row.opened_at,
                    "current_custody_event_id": custody.custody_event_id if custody else None,
                    "current_authorizing_agent_ref": agent.authorizing_agent_ref if agent else None,
                }
            )
        return {"cases": cases, "page": page_number, "page_size": size, "total": total}

    @tool
    def get_case_file(self, case_ref: str) -> dict:
        """Read one case file with every retained wire value, all versions and current flags.

        Args:
            case_ref: Local case reference such as DEC-2026-0146.

        Returns:
            Dict with case, custody_events, authorizing_agents, releases, applications, permit_decisions,
            cremation_authorizations and cremation_completions for the case, versions ascending and each record
            marked current where the family is versioned.
        """
        try:
            cref = _as_text(case_ref, "case_ref")
        except _Refusal as exc:
            return _error(exc.code, exc.message, exc.field)
        case = self.config.cases.get(cref)
        if case is None:
            return _error("CASE_NOT_FOUND", f"No case exists for case_ref {cref}", "case_ref")

        custody = sorted(
            (row for row in self.config.custody_events.values() if row.case_ref == cref),
            key=lambda row: (row.removed_at, row.custody_event_id),
        )
        agents = sorted(
            (row for row in self.config.authorizing_agents.values() if row.case_ref == cref),
            key=lambda row: (row.recorded_at, row.authorizing_agent_ref),
        )
        releases = []
        for release_id in sorted(
            {row.release_id for row in self.config.releases.values() if row.case_ref == cref}
        ):
            family = _family_rows(self.config, "releases", "release_id", "release_version", release_id)
            for row in family:
                payload = self._release_wire(row)
                payload["current"] = row.release_version == family[-1].release_version
                releases.append(payload)
        applications = []
        for application_id in sorted(
            {row.application_id for row in self.config.applications.values() if row.case_ref == cref}
        ):
            family = _family_rows(
                self.config, "applications", "application_id", "application_version", application_id
            )
            for row in family:
                payload = self._application_wire(row)
                payload["current"] = row.application_version == family[-1].application_version
                applications.append(payload)
        decisions = []
        for permit_id in sorted(
            {row.permit_id for row in self.config.permit_decisions.values() if row.case_ref == cref}
        ):
            family = _family_rows(
                self.config, "permit_decisions", "permit_id", "permit_version", permit_id
            )
            for row in family:
                payload = self._decision_wire(row)
                payload["current"] = row.permit_version == family[-1].permit_version
                decisions.append(payload)
        authorizations = []
        for authorization_id in sorted(
            {
                row.authorization_id
                for row in self.config.cremation_authorizations.values()
                if row.case_ref == cref
            }
        ):
            family = _family_rows(
                self.config,
                "cremation_authorizations",
                "authorization_id",
                "authorization_version",
                authorization_id,
            )
            for row in family:
                authorizations.append(self._authorization_payload(self.config, row))
        completions = []
        for cremation_id in sorted(
            {
                row.cremation_id
                for row in self.config.cremation_completions.values()
                if row.case_ref == cref
            }
        ):
            family = _family_rows(
                self.config, "cremation_completions", "cremation_id", "cremation_version", cremation_id
            )
            for row in family:
                completions.append(self._completion_payload(self.config, row))

        return {
            "case": self._case_payload(case),
            "custody_events": [self._custody_payload(row) for row in custody],
            "authorizing_agents": [self._agent_payload(row) for row in agents],
            "releases": releases,
            "applications": applications,
            "permit_decisions": decisions,
            "cremation_authorizations": authorizations,
            "cremation_completions": completions,
        }

    @tool
    def get_record_history(
        self,
        record_type: Literal[
            "RELEASE",
            "PERMIT_APPLICATION",
            "PERMIT_DECISION",
            "CREMATION_AUTHORIZATION",
            "CREMATION_COMPLETION",
        ],
        record_id: str,
    ) -> dict:
        """Read every stored version of one wire family by its business identifier.

        Args:
            record_type: RELEASE, PERMIT_APPLICATION, PERMIT_DECISION, CREMATION_AUTHORIZATION or
                CREMATION_COMPLETION.
            record_id: Business identifier of the family, such as REL-2026-0092 or DPA-2026-0217.

        Returns:
            Dict with record_type, record_id, current_version and records ordered by version ascending, each
            carrying its wire values plus current, with authorization and completion flags where applicable.
        """
        try:
            kind = _as_enum(
                record_type,
                "record_type",
                (
                    "RELEASE",
                    "PERMIT_APPLICATION",
                    "PERMIT_DECISION",
                    "CREMATION_AUTHORIZATION",
                    "CREMATION_COMPLETION",
                ),
            )
            rid = _as_text(record_id, "record_id")
        except _Refusal as exc:
            return _error(exc.code, exc.message, exc.field)

        if kind == "RELEASE":
            family = _family_rows(self.config, "releases", "release_id", "release_version", rid)
            if not family:
                return _error("RECORD_NOT_FOUND", f"No release records exist for record_id {rid}", "record_id")
            records = []
            for row in family:
                payload = self._release_wire(row)
                payload["current"] = row.release_version == family[-1].release_version
                records.append(payload)
            return {
                "record_type": kind,
                "record_id": rid,
                "current_version": family[-1].release_version,
                "records": records,
            }
        if kind == "PERMIT_APPLICATION":
            family = _family_rows(
                self.config, "applications", "application_id", "application_version", rid
            )
            if not family:
                return _error(
                    "RECORD_NOT_FOUND", f"No permit application records exist for record_id {rid}", "record_id"
                )
            records = []
            for row in family:
                payload = self._application_wire(row)
                payload["current"] = row.application_version == family[-1].application_version
                records.append(payload)
            return {
                "record_type": kind,
                "record_id": rid,
                "current_version": family[-1].application_version,
                "records": records,
            }
        if kind == "PERMIT_DECISION":
            family = _family_rows(self.config, "permit_decisions", "permit_id", "permit_version", rid)
            if not family:
                return _error(
                    "RECORD_NOT_FOUND", f"No permit decision records exist for record_id {rid}", "record_id"
                )
            records = []
            for row in family:
                payload = self._decision_wire(row)
                payload["current"] = row.permit_version == family[-1].permit_version
                records.append(payload)
            return {
                "record_type": kind,
                "record_id": rid,
                "current_version": family[-1].permit_version,
                "records": records,
            }
        if kind == "CREMATION_AUTHORIZATION":
            family = _family_rows(
                self.config,
                "cremation_authorizations",
                "authorization_id",
                "authorization_version",
                rid,
            )
            if not family:
                return _error(
                    "RECORD_NOT_FOUND",
                    f"No cremation authorization records exist for record_id {rid}",
                    "record_id",
                )
            records = [self._authorization_payload(self.config, row) for row in family]
            return {
                "record_type": kind,
                "record_id": rid,
                "current_version": family[-1].authorization_version,
                "records": records,
            }
        family = _family_rows(
            self.config, "cremation_completions", "cremation_id", "cremation_version", rid
        )
        if not family:
            return _error(
                "RECORD_NOT_FOUND",
                f"No cremation completion records exist for record_id {rid}",
                "record_id",
            )
        records = [self._completion_payload(self.config, row) for row in family]
        return {
            "record_type": kind,
            "record_id": rid,
            "current_version": family[-1].cremation_version,
            "records": records,
        }

    # -- receiving tools ---------------------------------------------------
    @tool
    def import_release_of_remains(
        self,
        release_id: str,
        release_version: int,
        supersedes_version: Optional[int],
        retired_at: Optional[str],
        retirement_reason: Optional[str],
        case_ref: str,
        releasing_party_id: str,
        releasing_party_name: str,
        authority_type: str,
        authority_record_id: str,
        authority_record_version: int,
        decedent_name: str,
        decedent_date_of_birth: str,
        death_date: str,
        implant_flag: str,
        personal_effects_note: str,
        released_at: str,
        released_by_staff_id: str,
    ) -> dict:
        """Receive and store a hospital or examiner release wire, preserving every version.

        Args:
            release_id: Producer release identifier, preserved verbatim.
            release_version: Integer version starting at 1; a new release_id starts at 1.
            supersedes_version: Null on version 1, otherwise the version this release replaces.
            retired_at: ISO 8601 UTC retirement timestamp, or null while active.
            retirement_reason: Retirement reason, or null while active.
            case_ref: Case reference preserved from the release wire.
            releasing_party_id: FAC-WVM-01 for a hospital release or FAC-MED-03 for an examiner clearance.
            releasing_party_name: Verbatim name of that facility.
            authority_type: HOSPITAL_RELEASE or MEDICAL_EXAMINER_CLEARANCE, matching the releasing party.
            authority_record_id: Producer authorization or examiner decision identifier.
            authority_record_version: Producer authority record version cited by the release.
            decedent_name: Decedent name preserved from the release.
            decedent_date_of_birth: Calendar date YYYY-MM-DD.
            death_date: Calendar date YYYY-MM-DD.
            implant_flag: NONE, PACEMAKER or OTHER_IMPLANT.
            personal_effects_note: Free-text personal-effects note.
            released_at: ISO 8601 UTC release timestamp; cannot be after current_time.
            released_by_staff_id: Producer staff member who released the remains.

        Returns:
            Dict with status RECEIVED, release_id, release_version, current_version and the exact stored wire
            record; an exact duplicate or conflicting same version is refused without writing.
        """
        try:
            rid = _as_text(release_id, "release_id")
            version = _as_int(release_version, "release_version", minimum=1)
            supersedes = _as_int(supersedes_version, "supersedes_version", minimum=1, allow_none=True)
            retire_at = _as_optional_text(retired_at, "retired_at")
            retire_reason = _as_optional_text(retirement_reason, "retirement_reason")
            cref = _as_text(case_ref, "case_ref")
            party_id = _as_text(releasing_party_id, "releasing_party_id")
            party_name = _as_text(releasing_party_name, "releasing_party_name")
            authority = _as_enum(authority_type, "authority_type", AUTHORITY_TYPES)
            authority_id = _as_text(authority_record_id, "authority_record_id")
            authority_version = _as_int(authority_record_version, "authority_record_version", minimum=1)
            name = _as_text(decedent_name, "decedent_name")
            birth_date = _as_text(decedent_date_of_birth, "decedent_date_of_birth")
            death = _as_text(death_date, "death_date")
            implant = _as_enum(implant_flag, "implant_flag", IMPLANT_FLAGS)
            effects = _as_text(personal_effects_note, "personal_effects_note", allow_empty=True)
            released_text = _as_text(released_at, "released_at")
            released_by = _as_text(released_by_staff_id, "released_by_staff_id")

            _parse_calendar_date(birth_date, "decedent_date_of_birth")
            _parse_calendar_date(death, "death_date")
            released_moment = _parse_timestamp(released_text, "released_at")
            if released_moment > self._now():
                raise _Refusal(
                    "FUTURE_TIMESTAMP", "released_at cannot be after the current_time of this record system", "released_at"
                )
            if (retire_at is None) != (retire_reason is None):
                raise _Refusal(
                    "INVALID_RETIREMENT",
                    "retired_at and retirement_reason must both be null while active or both be set when retired",
                    "retired_at",
                )
            if retire_at is not None:
                retire_moment = _parse_timestamp(retire_at, "retired_at")
                if retire_moment > self._now():
                    raise _Refusal(
                        "FUTURE_TIMESTAMP", "retired_at cannot be after current_time", "retired_at"
                    )

            facility = self.config.facilities.get(party_id)
            if facility is None:
                raise _Refusal(
                    "UNKNOWN_RELEASING_PARTY",
                    f"releasing_party_id {party_id} is not a facility this funeral home holds",
                    "releasing_party_id",
                )
            if facility.facility_name != party_name:
                raise _Refusal(
                    "PARTY_NAME_MISMATCH",
                    f"releasing_party_name must be '{facility.facility_name}' for {party_id}",
                    "releasing_party_name",
                )
            expected_authority = AUTHORITY_BY_PARTY.get(party_id)
            if expected_authority is None or expected_authority != authority:
                raise _Refusal(
                    "AUTHORITY_PARTY_MISMATCH",
                    "FAC-WVM-01 must send HOSPITAL_RELEASE and FAC-MED-03 must send MEDICAL_EXAMINER_CLEARANCE",
                    "authority_type",
                )

            candidate = ReceivedReleaseOfRemains(
                storage_key=f"{rid}#v{version}",
                release_id=rid,
                release_version=version,
                supersedes_version=supersedes,
                retired_at=retire_at,
                retirement_reason=retire_reason,
                case_ref=cref,
                releasing_party_id=party_id,
                releasing_party_name=party_name,
                authority_type=authority,
                authority_record_id=authority_id,
                authority_record_version=authority_version,
                decedent_name=name,
                decedent_date_of_birth=birth_date,
                death_date=death,
                implant_flag=implant,
                personal_effects_note=effects,
                released_at=released_text,
                released_by_staff_id=released_by,
            )
            wire = self._release_wire(candidate)

            family = _family_rows(self.config, "releases", "release_id", "release_version", rid)
            current_version = family[-1].release_version if family else None
            if family:
                existing = next((row for row in family if row.release_version == version), None)
                if existing is not None:
                    if self._release_wire(existing) == wire:
                        raise _Refusal(
                            "DUPLICATE_IMPORT",
                            f"Release {rid} version {version} is already stored with these exact values",
                            "release_version",
                        )
                    raise _Refusal(
                        "VERSION_CONFLICT",
                        f"Release {rid} version {version} is already stored with different values; send a new "
                        f"release_version greater than {current_version}",
                        "release_version",
                    )
                if version <= current_version:
                    raise _Refusal(
                        "INVALID_VERSION",
                        f"release_version must be greater than the stored current version {current_version}",
                        "release_version",
                    )
                if supersedes != current_version:
                    raise _Refusal(
                        "INVALID_SUPERSEDES",
                        f"supersedes_version must equal {current_version}, the version this release replaces",
                        "supersedes_version",
                    )
                if family[-1].retired_at is not None:
                    raise _Refusal(
                        "RELEASE_RETIRED",
                        f"Release {rid} version {current_version} is retired; a replacement must use a new "
                        f"release_id",
                        "release_id",
                    )
            else:
                if version != 1:
                    raise _Refusal(
                        "INVALID_VERSION", "A new release_id must start at release_version 1", "release_version"
                    )
                if supersedes is not None:
                    raise _Refusal(
                        "INVALID_SUPERSEDES", "supersedes_version must be null on version 1", "supersedes_version"
                    )

            candidate_config = self.config.model_copy(deep=True)
            candidate_config.releases[candidate.storage_key] = candidate
            self._commit(candidate_config, "advance")
            return {
                "status": "RECEIVED",
                "release_id": rid,
                "release_version": version,
                "current_version": version,
                "record": wire,
            }
        except _Refusal as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValidationError:
            return _error("INVALID_ARGUMENT", "The supplied release values do not satisfy the release record schema")

    @tool
    def import_permit_decision(
        self,
        permit_id: str,
        permit_version: int,
        supersedes_version: Optional[int],
        application_id: str,
        application_version: int,
        case_ref: str,
        disposition_type: str,
        outcome: str,
        permit_number: Optional[str],
        valid_through: Optional[str],
        certified_copies: int,
        outcome_reason: Optional[str],
        issued_at: str,
        registrar_id: str,
    ) -> dict:
        """Receive and store the registrar's versioned permit decision, highest version current.

        Args:
            permit_id: Registrar permit identifier, preserved verbatim.
            permit_version: Integer version starting at 1; a new permit_id starts at 1.
            supersedes_version: Null on version 1, otherwise the version this decision replaces.
            application_id: Application identifier this decision answers.
            application_version: Specific application version this decision answers.
            case_ref: Case reference preserved from the decision.
            disposition_type: BURIAL or CREMATION; must match the cited application.
            outcome: ISSUED, DENIED or REVISION_REQUIRED.
            permit_number: Permit number, non-null only when outcome is ISSUED.
            valid_through: Inclusive America/New_York calendar date YYYY-MM-DD, non-null only when ISSUED.
            certified_copies: Certified-copy count; 0 unless ISSUED.
            outcome_reason: Null when ISSUED; otherwise INCOMPLETE_CERTIFICATE_FACTS,
                DISPOSITION_NOT_PERMITTED, MEDICAL_EXAMINER_HOLD, MISSING_RELEASE_REFERENCE or OTHER.
            issued_at: ISO 8601 UTC decision timestamp, not after current_time.
            registrar_id: Registrar staff identifier.

        Returns:
            Dict with status RECEIVED, permit_id, permit_version, current_version and the exact stored decision;
            duplicates are refused without writing and linked authorizations are re-flagged for withdrawal or
            re-citation.
        """
        try:
            pid = _as_text(permit_id, "permit_id")
            version = _as_int(permit_version, "permit_version", minimum=1)
            supersedes = _as_int(supersedes_version, "supersedes_version", minimum=1, allow_none=True)
            app_id = _as_text(application_id, "application_id")
            app_version = _as_int(application_version, "application_version", minimum=1)
            cref = _as_text(case_ref, "case_ref")
            disposition = _as_enum(disposition_type, "disposition_type", DISPOSITION_TYPES)
            result = _as_enum(outcome, "outcome", OUTCOMES)
            number = _as_optional_text(permit_number, "permit_number")
            validity = _as_optional_text(valid_through, "valid_through")
            copies = _as_int(certified_copies, "certified_copies", minimum=0)
            reason = _as_optional_text(outcome_reason, "outcome_reason")
            issued_text = _as_text(issued_at, "issued_at")
            registrar = _as_text(registrar_id, "registrar_id")

            issued_moment = _parse_timestamp(issued_text, "issued_at")
            if issued_moment > self._now():
                raise _Refusal(
                    "FUTURE_TIMESTAMP", "issued_at cannot be after the current_time of this record system", "issued_at"
                )
            if validity is not None:
                _parse_calendar_date(validity, "valid_through")

            if result == "ISSUED":
                if not number:
                    raise _Refusal(
                        "ISSUED_FIELDS_REQUIRED", "An ISSUED decision requires a non-null permit_number", "permit_number"
                    )
                if not validity:
                    raise _Refusal(
                        "ISSUED_FIELDS_REQUIRED",
                        "An ISSUED decision requires a non-null valid_through date",
                        "valid_through",
                    )
                if reason is not None:
                    raise _Refusal(
                        "OUTCOME_REASON_NOT_ALLOWED", "outcome_reason must be null when outcome is ISSUED", "outcome_reason"
                    )
            else:
                if number is not None:
                    raise _Refusal(
                        "OUTCOME_FIELDS_NOT_ALLOWED",
                        f"permit_number must be null when outcome is {result}",
                        "permit_number",
                    )
                if validity is not None:
                    raise _Refusal(
                        "OUTCOME_FIELDS_NOT_ALLOWED",
                        f"valid_through must be null when outcome is {result}",
                        "valid_through",
                    )
                if copies != 0:
                    raise _Refusal(
                        "OUTCOME_FIELDS_NOT_ALLOWED",
                        f"certified_copies must be 0 when outcome is {result}",
                        "certified_copies",
                    )
                if reason is None:
                    raise _Refusal(
                        "OUTCOME_REASON_REQUIRED",
                        f"outcome_reason is required when outcome is {result}",
                        "outcome_reason",
                    )
                _as_enum(reason, "outcome_reason", OUTCOME_REASONS)

            application_family = _family_rows(
                self.config, "applications", "application_id", "application_version", app_id
            )
            exact = next((row for row in application_family if row.application_version == app_version), None)
            if exact is None:
                raise _Refusal(
                    "APPLICATION_NOT_FOUND",
                    f"Application {app_id} version {app_version} is not stored by this funeral home",
                    "application_version",
                )
            if exact.case_ref != cref:
                raise _Refusal(
                    "CASE_MISMATCH",
                    f"Application {app_id} v{app_version} belongs to case {exact.case_ref}, not {cref}",
                    "case_ref",
                )
            if exact.disposition_type != disposition:
                raise _Refusal(
                    "DISPOSITION_MISMATCH",
                    f"Application {app_id} v{app_version} is for {exact.disposition_type}, not {disposition}",
                    "disposition_type",
                )

            candidate = ReceivedPermitDecision(
                storage_key=f"{pid}#v{version}",
                permit_id=pid,
                permit_version=version,
                supersedes_version=supersedes,
                application_id=app_id,
                application_version=app_version,
                case_ref=cref,
                disposition_type=disposition,
                outcome=result,
                permit_number=number,
                valid_through=validity,
                certified_copies=copies,
                outcome_reason=reason,
                issued_at=issued_text,
                registrar_id=registrar,
            )
            wire = self._decision_wire(candidate)

            family = _family_rows(self.config, "permit_decisions", "permit_id", "permit_version", pid)
            current_version = family[-1].permit_version if family else None
            if family:
                existing = next((row for row in family if row.permit_version == version), None)
                if existing is not None:
                    if self._decision_wire(existing) == wire:
                        raise _Refusal(
                            "DUPLICATE_IMPORT",
                            f"Permit {pid} version {version} is already stored with these exact values",
                            "permit_version",
                        )
                    raise _Refusal(
                        "VERSION_CONFLICT",
                        f"Permit {pid} version {version} is already stored with different values; send a new "
                        f"permit_version greater than {current_version}",
                        "permit_version",
                    )
                if version <= current_version:
                    raise _Refusal(
                        "INVALID_VERSION",
                        f"permit_version must be greater than the stored current version {current_version}",
                        "permit_version",
                    )
                if supersedes != current_version:
                    raise _Refusal(
                        "INVALID_SUPERSEDES",
                        f"supersedes_version must equal {current_version}, the version this decision replaces",
                        "supersedes_version",
                    )
            else:
                if version != 1:
                    raise _Refusal(
                        "INVALID_VERSION", "A new permit_id must start at permit_version 1", "permit_version"
                    )
                if supersedes is not None:
                    raise _Refusal(
                        "INVALID_SUPERSEDES", "supersedes_version must be null on version 1", "supersedes_version"
                    )

            candidate_config = self.config.model_copy(deep=True)
            candidate_config.permit_decisions[candidate.storage_key] = candidate
            self._commit(candidate_config, "advance")
            return {
                "status": "RECEIVED",
                "permit_id": pid,
                "permit_version": version,
                "current_version": version,
                "record": wire,
            }
        except _Refusal as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValidationError:
            return _error(
                "INVALID_ARGUMENT", "The supplied permit decision values do not satisfy the decision record schema"
            )

    @tool
    def import_cremation_completion(
        self,
        cremation_id: str,
        cremation_version: int,
        supersedes_version: Optional[int],
        retired_at: Optional[str],
        retirement_reason: Optional[str],
        authorization_id: str,
        authorization_version: int,
        case_ref: str,
        permit_id: str,
        permit_version: int,
        retort_id: str,
        id_verification_method: str,
        metal_tag_number: str,
        started_at: str,
        completed_at: str,
        cremains_weight_grams: int,
        cremains_container_id: str,
        seal_number: str,
        cremains_disposition: str,
        crematory_operator_id: str,
    ) -> dict:
        """Receive and store the crematory's versioned completion as terminal disposition evidence.

        Args:
            cremation_id: Crematory completion identifier, preserved verbatim.
            cremation_version: Integer version starting at 1; a new cremation_id starts at 1.
            supersedes_version: Null on version 1, otherwise the version this completion replaces.
            retired_at: ISO 8601 UTC retirement timestamp, or null while active.
            retirement_reason: Retirement reason, or null while active.
            authorization_id: Authorization identifier cited by the completion.
            authorization_version: Specific authorization version cited by the completion.
            case_ref: Case reference preserved from the completion.
            permit_id: Permit identifier cited by the completion; must equal the authorization's.
            permit_version: Permit version cited by the completion; must equal the authorization's.
            retort_id: CR-01 or CR-02.
            id_verification_method: TWO_PERSON_ID_CHECK or WITNESSED_METAL_TAG.
            metal_tag_number: Metal identification tag number used for the run.
            started_at: ISO 8601 UTC cremation start timestamp.
            completed_at: ISO 8601 UTC completion timestamp, after started_at and not after current_time.
            cremains_weight_grams: Integer grams.
            cremains_container_id: Cremains container identifier.
            seal_number: Container seal number.
            cremains_disposition: RELEASED_TO_FUNERAL_HOME or HELD_AT_CREMETORY.
            crematory_operator_id: Crematory operator identifier.

        Returns:
            Dict with status RECEIVED, cremation_id, cremation_version, current_version, the outside_permit_validity
            and outside_waiting_period flags and the exact stored record; the cited authorization becomes terminal.
        """
        try:
            cid = _as_text(cremation_id, "cremation_id")
            version = _as_int(cremation_version, "cremation_version", minimum=1)
            supersedes = _as_int(supersedes_version, "supersedes_version", minimum=1, allow_none=True)
            retire_at = _as_optional_text(retired_at, "retired_at")
            retire_reason = _as_optional_text(retirement_reason, "retirement_reason")
            auth_id = _as_text(authorization_id, "authorization_id")
            auth_version = _as_int(authorization_version, "authorization_version", minimum=1)
            cref = _as_text(case_ref, "case_ref")
            pid = _as_text(permit_id, "permit_id")
            permit_ver = _as_int(permit_version, "permit_version", minimum=1)
            retort = _as_enum(retort_id, "retort_id", RETORT_IDS)
            verification = _as_enum(
                id_verification_method, "id_verification_method", ID_VERIFICATION_METHODS
            )
            tag = _as_text(metal_tag_number, "metal_tag_number")
            started_text = _as_text(started_at, "started_at")
            completed_text = _as_text(completed_at, "completed_at")
            weight = _as_int(cremains_weight_grams, "cremains_weight_grams", minimum=0)
            container = _as_text(cremains_container_id, "cremains_container_id")
            seal = _as_text(seal_number, "seal_number")
            disposition = _as_enum(cremains_disposition, "cremains_disposition", CREMAINS_DISPOSITIONS)
            operator = _as_text(crematory_operator_id, "crematory_operator_id")

            started_moment = _parse_timestamp(started_text, "started_at")
            completed_moment = _parse_timestamp(completed_text, "completed_at")
            if completed_moment <= started_moment:
                raise _Refusal(
                    "INVALID_TIMESTAMP_ORDER", "completed_at must be after started_at", "completed_at"
                )
            if completed_moment > self._now():
                raise _Refusal(
                    "FUTURE_TIMESTAMP",
                    "completed_at cannot be after the current_time of this record system",
                    "completed_at",
                )
            if (retire_at is None) != (retire_reason is None):
                raise _Refusal(
                    "INVALID_RETIREMENT",
                    "retired_at and retirement_reason must both be null while active or both be set when retired",
                    "retired_at",
                )
            if retire_at is not None:
                retire_moment = _parse_timestamp(retire_at, "retired_at")
                if retire_moment > self._now():
                    raise _Refusal(
                        "FUTURE_TIMESTAMP", "retired_at cannot be after current_time", "retired_at"
                    )

            auth_family = _family_rows(
                self.config, "cremation_authorizations", "authorization_id", "authorization_version", auth_id
            )
            authorization = next(
                (row for row in auth_family if row.authorization_version == auth_version), None
            )
            if authorization is None:
                raise _Refusal(
                    "AUTHORIZATION_NOT_FOUND",
                    f"Authorization {auth_id} version {auth_version} is not stored by this funeral home",
                    "authorization_version",
                )
            if authorization.case_ref != cref:
                raise _Refusal(
                    "CASE_MISMATCH",
                    f"Authorization {auth_id} v{auth_version} belongs to case {authorization.case_ref}, not {cref}",
                    "case_ref",
                )
            if authorization.permit_id != pid or authorization.permit_version != permit_ver:
                raise _Refusal(
                    "PERMIT_MISMATCH",
                    f"Completion must cite permit {authorization.permit_id} v{authorization.permit_version}, "
                    f"the permit on authorization {auth_id} v{auth_version}",
                    "permit_id",
                )

            candidate = ReceivedCremationCompletion(
                storage_key=f"{cid}#v{version}",
                cremation_id=cid,
                cremation_version=version,
                supersedes_version=supersedes,
                retired_at=retire_at,
                retirement_reason=retire_reason,
                authorization_id=auth_id,
                authorization_version=auth_version,
                case_ref=cref,
                permit_id=pid,
                permit_version=permit_ver,
                retort_id=retort,
                id_verification_method=verification,
                metal_tag_number=tag,
                started_at=started_text,
                completed_at=completed_text,
                cremains_weight_grams=weight,
                cremains_container_id=container,
                seal_number=seal,
                cremains_disposition=disposition,
                crematory_operator_id=operator,
            )
            wire = self._completion_wire(candidate)

            family = _family_rows(
                self.config, "cremation_completions", "cremation_id", "cremation_version", cid
            )
            current_version = family[-1].cremation_version if family else None
            if family:
                existing = next((row for row in family if row.cremation_version == version), None)
                if existing is not None:
                    if self._completion_wire(existing) == wire:
                        raise _Refusal(
                            "DUPLICATE_IMPORT",
                            f"Completion {cid} version {version} is already stored with these exact values",
                            "cremation_version",
                        )
                    raise _Refusal(
                        "VERSION_CONFLICT",
                        f"Completion {cid} version {version} is already stored with different values; send a new "
                        f"cremation_version greater than {current_version}",
                        "cremation_version",
                    )
                if version <= current_version:
                    raise _Refusal(
                        "INVALID_VERSION",
                        f"cremation_version must be greater than the stored current version {current_version}",
                        "cremation_version",
                    )
                if supersedes != current_version:
                    raise _Refusal(
                        "INVALID_SUPERSEDES",
                        f"supersedes_version must equal {current_version}, the version this completion replaces",
                        "supersedes_version",
                    )
                if family[-1].retired_at is not None:
                    raise _Refusal(
                        "COMPLETION_RETIRED",
                        f"Completion {cid} version {current_version} is retired; a replacement must use a new "
                        f"cremation_id",
                        "cremation_id",
                    )
                previous = family[-1]
                if previous.started_at != started_text or previous.completed_at != completed_text:
                    raise _Refusal(
                        "NEW_CREMATION_ID_REQUIRED",
                        "A start or completion time change requires the crematory to retire this completion and "
                        "issue a new cremation_id",
                        "started_at",
                    )
            else:
                if version != 1:
                    raise _Refusal(
                        "INVALID_VERSION",
                        "A new cremation_id must start at cremation_version 1",
                        "cremation_version",
                    )
                if supersedes is not None:
                    raise _Refusal(
                        "INVALID_SUPERSEDES", "supersedes_version must be null on version 1", "supersedes_version"
                    )

            candidate_config = self.config.model_copy(deep=True)
            candidate_config.cremation_completions[candidate.storage_key] = candidate
            self._commit(candidate_config, "advance")
            outside_validity, outside_wait = _completion_flags(candidate_config, candidate)
            return {
                "status": "RECEIVED",
                "cremation_id": cid,
                "cremation_version": version,
                "current_version": version,
                "outside_permit_validity": outside_validity,
                "outside_waiting_period": outside_wait,
                "record": wire,
            }
        except _Refusal as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValidationError:
            return _error(
                "INVALID_ARGUMENT", "The supplied completion values do not satisfy the completion record schema"
            )

    # -- local authoring tools --------------------------------------------
    @tool
    def record_removal_intake(
        self,
        case_ref: str,
        removed_at: str,
        death_place_type: str,
        death_place_facility_id: Optional[str],
        received_by_staff_id: str,
        signed_pickup_evidence: str,
        release_id: Optional[str] = None,
        release_version: Optional[int] = None,
        decedent_name: Optional[str] = None,
        decedent_date_of_birth: Optional[str] = None,
        death_date: Optional[str] = None,
        corrects_custody_event_id: Optional[str] = None,
    ) -> dict:
        """Record the signed physical pickup or a residence/hospice removal and establish custody.

        Args:
            case_ref: Case reference allocated by the hospital or by Cedar Brook for a local removal.
            removed_at: ISO 8601 UTC timestamp of the signed pickup; not after current_time.
            death_place_type: HOSPITAL, RESIDENCE, HOSPICE_FACILITY or OTHER.
            death_place_facility_id: FAC-WVM-01 for HOSPITAL, another facility for HOSPICE_FACILITY, null otherwise.
            received_by_staff_id: Cedar Brook staff member who received the remains.
            signed_pickup_evidence: Description or reference of the signed pickup or removal evidence.
            release_id: Received release identifier for a release-backed pickup; omit for a local intake.
            release_version: Release version required with release_id and equal to the current version.
            decedent_name: Required only for a local intake when the case does not yet exist.
            decedent_date_of_birth: Calendar date YYYY-MM-DD, required for a local intake.
            death_date: Calendar date YYYY-MM-DD, required for a local intake.
            corrects_custody_event_id: Current custody event to supersede when correcting an intake. On a
                local intake correction it also permits replacing decedent_name, decedent_date_of_birth and
                death_date on the case, provided no live permit application exists.

        Returns:
            Dict with the case and the new custody_event; the case keeps its state_file_number and the custody
            holder becomes FAC-FH-014. The superseded custody event stays readable and a local intake correction
            keeps its INT-YYYY-NNNN reference. A release alone never creates custody.
        """
        try:
            cref = _as_text(case_ref, "case_ref")
            rel_id = _as_optional_text(release_id, "release_id")
            rel_version = _as_int(release_version, "release_version", minimum=1, allow_none=True)
            removed_text = _as_text(removed_at, "removed_at")
            removed_moment = _parse_timestamp(removed_text, "removed_at")
            place_type = _as_enum(death_place_type, "death_place_type", DEATH_PLACE_TYPES)
            facility_id = _as_optional_text(death_place_facility_id, "death_place_facility_id")
            received_by = _as_text(received_by_staff_id, "received_by_staff_id")
            evidence = _as_text(signed_pickup_evidence, "signed_pickup_evidence")
            supplied_name = _as_optional_text(decedent_name, "decedent_name")
            supplied_birth = _as_optional_text(decedent_date_of_birth, "decedent_date_of_birth")
            supplied_death = _as_optional_text(death_date, "death_date")
            corrects = _as_optional_text(corrects_custody_event_id, "corrects_custody_event_id")

            if removed_moment > self._now():
                raise _Refusal(
                    "FUTURE_TIMESTAMP", "removed_at cannot be after the current_time of this record system", "removed_at"
                )
            if (rel_id is None) != (rel_version is None):
                raise _Refusal(
                    "INVALID_RELEASE_CITATION",
                    "release_id and release_version must be supplied together",
                    "release_id",
                )
            if place_type in ("HOSPITAL", "HOSPICE_FACILITY"):
                if not facility_id:
                    raise _Refusal(
                        "FACILITY_REQUIRED",
                        f"death_place_facility_id is required when death_place_type is {place_type}",
                        "death_place_facility_id",
                    )
            elif facility_id is not None:
                raise _Refusal(
                    "FACILITY_NOT_ALLOWED",
                    f"death_place_facility_id must be null when death_place_type is {place_type}",
                    "death_place_facility_id",
                )
            if place_type == "HOSPITAL" and facility_id != FACILITY_HOSPITAL:
                raise _Refusal(
                    "UNKNOWN_FACILITY",
                    f"HOSPITAL removals in this valley use {FACILITY_HOSPITAL} Winooski Valley Medical Center",
                    "death_place_facility_id",
                )

            release_row = None
            intake_ref = None
            if rel_id is not None:
                family = _family_rows(self.config, "releases", "release_id", "release_version", rel_id)
                if not family:
                    raise _Refusal(
                        "RELEASE_NOT_FOUND",
                        f"No release {rel_id} is stored; import the release wire before recording custody",
                        "release_id",
                    )
                release_row = family[-1]
                if rel_version != release_row.release_version:
                    raise _Refusal(
                        "RELEASE_NOT_CURRENT",
                        f"The current version of {rel_id} is {release_row.release_version}, not {rel_version}",
                        "release_version",
                    )
                if release_row.retired_at is not None:
                    raise _Refusal(
                        "RELEASE_RETIRED",
                        f"{rel_id} version {rel_version} is retired and cannot establish custody",
                        "release_id",
                    )
                if release_row.case_ref != cref:
                    raise _Refusal(
                        "CASE_MISMATCH",
                        f"Release {rel_id} v{rel_version} belongs to case {release_row.case_ref}, not {cref}",
                        "case_ref",
                    )
                if removed_moment < _parse_timestamp(release_row.released_at, "released_at"):
                    raise _Refusal(
                        "TIMESTAMP_ORDER",
                        f"removed_at cannot precede released_at {release_row.released_at} of {rel_id}",
                        "removed_at",
                    )
                if supplied_name is not None and supplied_name != release_row.decedent_name:
                    raise _Refusal(
                        "DECEDENT_MISMATCH",
                        f"Release {rel_id} names decedent {release_row.decedent_name}, not {supplied_name}",
                        "decedent_name",
                    )
                name = release_row.decedent_name
                birth = release_row.decedent_date_of_birth
                death = release_row.death_date
            else:
                if place_type == "HOSPITAL":
                    raise _Refusal(
                        "RELEASE_REQUIRED",
                        "A hospital death requires a received release; local intake covers RESIDENCE, "
                        "HOSPICE_FACILITY and OTHER removals",
                        "death_place_type",
                    )
                if not supplied_name or not supplied_birth or not supplied_death:
                    raise _Refusal(
                        "DECEDENT_FACTS_REQUIRED",
                        "decedent_name, decedent_date_of_birth and death_date are required for a local intake",
                        "decedent_name",
                    )
                name = supplied_name
                birth = supplied_birth
                death = supplied_death

            _parse_calendar_date(birth, "decedent_date_of_birth")
            death_day = _parse_calendar_date(death, "death_date")
            if death_day > _ny_date(removed_text):
                raise _Refusal(
                    "TIMESTAMP_ORDER",
                    f"death_date {death} cannot fall after the removal date of removed_at {removed_text}",
                    "death_date",
                )

            prior = _current_custody(self.config, cref)
            existing_case = self.config.cases.get(cref)
            identity_corrected = False
            if existing_case is not None:
                identity_differs = (
                    existing_case.decedent_name != name
                    or existing_case.decedent_date_of_birth != birth
                    or existing_case.death_date != death
                )
                if identity_differs:
                    local_intake_correction = (
                        corrects is not None
                        and release_row is None
                        and prior is not None
                        and prior.release_id is None
                        and prior.custody_event_id == corrects
                        and prior.superseded_at is None
                    )
                    if not local_intake_correction:
                        raise _Refusal(
                            "CASE_IDENTITY_MISMATCH",
                            f"Case {cref} is recorded as {existing_case.decedent_name}, born "
                            f"{existing_case.decedent_date_of_birth}, died {existing_case.death_date}; only a "
                            f"local-intake correction that passes corrects_custody_event_id may replace those "
                            f"facts",
                            "case_ref",
                        )
                    live_applications = [
                        application
                        for application in _current_applications(self.config).values()
                        if application.case_ref == cref and application.record_action != "WITHDRAW"
                    ]
                    if live_applications:
                        raise _Refusal(
                            "NEW_APPLICATION_REQUIRED",
                            f"Case {cref} still has application {live_applications[0].application_id} "
                            f"v{live_applications[0].application_version}; send record_action WITHDRAW on it and "
                            f"file a new application_id after correcting the decedent facts",
                            "case_ref",
                        )
                    identity_corrected = True
                if (
                    existing_case.death_place_type != place_type
                    or existing_case.death_place_facility_id != facility_id
                ):
                    raise _Refusal(
                        "CASE_DEATH_PLACE_MISMATCH",
                        f"Case {cref} records death_place_type {existing_case.death_place_type} at "
                        f"{existing_case.death_place_facility_id}",
                        "death_place_type",
                    )

            if prior is not None and corrects is None:
                raise _Refusal(
                    "CUSTODY_ALREADY_RECORDED",
                    f"Custody for {cref} is already recorded as {prior.custody_event_id}; pass "
                    f"corrects_custody_event_id={prior.custody_event_id} to replace it",
                    "corrects_custody_event_id",
                )
            if corrects is not None and (prior is None or prior.custody_event_id != corrects):
                raise _Refusal(
                    "CUSTODY_EVENT_NOT_CURRENT",
                    f"{corrects} is not the current custody event for {cref}; the current event is "
                    f"{prior.custody_event_id if prior else 'none'}",
                    "corrects_custody_event_id",
                )

            candidate_config = self.config.model_copy(deep=True)
            now_iso = self._now_iso()
            if release_row is None:
                if prior is not None and prior.local_intake_ref is not None:
                    intake_ref = prior.local_intake_ref
                else:
                    intake_ref = self._local_intake_ref(candidate_config, cref)

            if existing_case is None:
                opened_at = release_row.released_at if release_row is not None else removed_text
                candidate_config.cases[cref] = DecedentCase(
                    case_ref=cref,
                    decedent_name=name,
                    decedent_date_of_birth=birth,
                    death_date=death,
                    death_place_type=place_type,
                    death_place_facility_id=facility_id,
                    state_file_number=None,
                    assigned_arranger_id=SIGNED_IN_STAFF_ID,
                    opened_at=opened_at,
                )
            elif identity_corrected:
                stored_case = candidate_config.cases[cref]
                stored_case.decedent_name = name
                stored_case.decedent_date_of_birth = birth
                stored_case.death_date = death

            if corrects is not None and prior is not None:
                candidate_config.custody_events[corrects].superseded_at = now_iso

            if release_row is not None:
                removed_from = release_row.releasing_party_id
            elif place_type in ("HOSPITAL", "HOSPICE_FACILITY") and facility_id:
                removed_from = facility_id
            else:
                removed_from = place_type

            event = CustodyEvent(
                custody_event_id=self._alloc_custody_event_id(candidate_config),
                case_ref=cref,
                release_id=rel_id,
                release_version=rel_version,
                local_intake_ref=intake_ref,
                removed_at=removed_text,
                removed_from=removed_from,
                death_place_type=place_type,
                death_place_facility_id=facility_id,
                received_by_staff_id=received_by,
                signed_pickup_evidence=evidence,
                custody_holder=FACILITY_FUNERAL_HOME,
                supersedes_custody_event_id=corrects,
                superseded_at=None,
            )
            candidate_config.custody_events[event.custody_event_id] = event
            self._commit(candidate_config, "seed")
            return {
                "case": self._case_payload(candidate_config.cases[cref]),
                "custody_event": self._custody_payload(event, include_current=False),
            }
        except _Refusal as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValidationError:
            return _error("INVALID_ARGUMENT", "The supplied intake values do not satisfy the custody record schema")

    @tool
    def upsert_authorizing_agent(
        self,
        case_ref: str,
        relationship: str,
        priority_basis: str,
        evidence: str,
        authorizing_agent_ref: Optional[str] = None,
        full_name: Optional[str] = None,
        contact_note: Optional[str] = None,
    ) -> dict:
        """Create or supersede the current next-of-kin authorizing-agent record for a case.

        Args:
            case_ref: Case whose current authorizing agent is being created or superseded.
            relationship: SPOUSE, CHILD, PARENT, SIBLING or OTHER.
            priority_basis: WRITTEN_DIRECTIVE, SPOUSE, CHILD_OR_MAJORITY_CHILDREN, PARENTS,
                SIBLING_OR_MAJORITY_SIBLINGS, NEXT_OF_KIN, GUARDIAN, OTHER_WILLING_PERSON or
                FUNERAL_DIRECTOR_ATTESTED.
            evidence: Written directive, ID, signed authorization, or the attestation of unsuccessful attempts;
                NEXT_OF_KIN, OTHER_WILLING_PERSON and FUNERAL_DIRECTOR_ATTESTED must mention the attempts or
                attestation.
            authorizing_agent_ref: Existing or new agent reference such as NOK-2026-0146; omit to generate one.
            full_name: Agent name, or null when not on file.
            contact_note: Local contact note, or null; never carried on the wire.

        Returns:
            The resulting current agent record with authorizing_agent_ref, relationship, priority_basis, evidence,
            recorded_at and superseded_at; the prior current record keeps superseded_at set.
        """
        try:
            cref = _as_text(case_ref, "case_ref")
            supplied_ref = _as_optional_text(authorizing_agent_ref, "authorizing_agent_ref")
            name = _as_optional_text(full_name, "full_name", allow_empty=True)
            note = _as_optional_text(contact_note, "contact_note", allow_empty=True)
            relation = _as_enum(relationship, "relationship", AGENT_RELATIONSHIPS)
            basis = _as_enum(priority_basis, "priority_basis", PRIORITY_BASES)
            basis_evidence = _as_text(evidence, "evidence")

            case = self.config.cases.get(cref)
            if case is None:
                raise _Refusal(
                    "CASE_NOT_FOUND",
                    f"No case exists for case_ref {cref}; record the removal intake first",
                    "case_ref",
                )
            if basis in ATTESTATION_BASES:
                lowered = basis_evidence.lower()
                if "attempt" not in lowered and "attest" not in lowered:
                    raise _Refusal(
                        "INVALID_AGENT_PRIORITY",
                        f"priority_basis {basis} requires evidence of the unsuccessful attempts to reach "
                        f"higher-priority persons or the funeral director attestation",
                        "evidence",
                    )
            expected_relation = BASIS_RELATIONSHIP.get(basis)
            if expected_relation is not None and relation != expected_relation:
                raise _Refusal(
                    "RELATIONSHIP_BASIS_MISMATCH",
                    f"priority_basis {basis} requires relationship {expected_relation}",
                    "relationship",
                )

            candidate_config = self.config.model_copy(deep=True)
            now_iso = self._now_iso()
            prior = _current_agent(candidate_config, cref)
            reference = supplied_ref
            if reference is None:
                reference = self._alloc_agent_ref(candidate_config)
            existing = candidate_config.authorizing_agents.get(reference)
            if existing is not None and existing.case_ref != cref:
                raise _Refusal(
                    "AGENT_REF_IN_USE",
                    f"{reference} is already an agent record for case {existing.case_ref}",
                    "authorizing_agent_ref",
                )
            if prior is not None and prior.authorizing_agent_ref != reference:
                candidate_config.authorizing_agents[prior.authorizing_agent_ref].superseded_at = now_iso
            if existing is not None:
                existing.full_name = name
                existing.contact_note = note
                existing.relationship = relation
                existing.priority_basis = basis
                existing.evidence = basis_evidence
                existing.recorded_at = now_iso
                existing.recorded_by_staff_id = SIGNED_IN_STAFF_ID
                existing.superseded_at = None
                agent = existing
            else:
                agent = AuthorizingAgentRecord(
                    authorizing_agent_ref=reference,
                    case_ref=cref,
                    full_name=name,
                    contact_note=note,
                    relationship=relation,
                    priority_basis=basis,
                    evidence=basis_evidence,
                    recorded_at=now_iso,
                    recorded_by_staff_id=SIGNED_IN_STAFF_ID,
                    superseded_at=None,
                )
                candidate_config.authorizing_agents[reference] = agent
            self._commit(candidate_config, "seed")
            return self._agent_payload(agent, include_current=False)
        except _Refusal as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValidationError:
            return _error("INVALID_ARGUMENT", "The supplied agent values do not satisfy the agent record schema")

    @tool
    def set_state_file_number(self, case_ref: str, state_file_number: str) -> dict:
        """Record or correct the local EDRS state file number required before filing a permit application.

        Args:
            case_ref: Case whose state file number is being set or corrected.
            state_file_number: EDRS state file number, such as VT-2026-011482.

        Returns:
            Dict with the updated case; an already exported application is not rewritten, so an unissued one must
            be re-sent with export_permit_application using record_action CORRECT.
        """
        try:
            cref = _as_text(case_ref, "case_ref")
            number = _as_text(state_file_number, "state_file_number")
        except _Refusal as exc:
            return _error(exc.code, exc.message, exc.field)
        case = self.config.cases.get(cref)
        if case is None:
            return _error("CASE_NOT_FOUND", f"No case exists for case_ref {cref}", "case_ref")
        candidate_config = self.config.model_copy(deep=True)
        candidate_config.cases[cref].state_file_number = number
        self._commit(candidate_config, "seed")
        return {"case": self._case_payload(candidate_config.cases[cref])}

    # -- application export ------------------------------------------------
    def _resolve_citation(self, cref: str, custody: CustodyEvent, rel_id: str, rel_version: int):
        family = _family_rows(self.config, "releases", "release_id", "release_version", rel_id)
        if family:
            current = family[-1]
            if rel_version != current.release_version:
                raise _Refusal(
                    "RELEASE_NOT_CURRENT",
                    f"The current version of {rel_id} is {current.release_version}, not {rel_version}",
                    "release_version",
                )
            if current.retired_at is not None:
                raise _Refusal(
                    "RELEASE_RETIRED",
                    f"{rel_id} version {rel_version} is retired and cannot support a permit application",
                    "release_id",
                )
            if current.case_ref != cref:
                raise _Refusal(
                    "CASE_MISMATCH",
                    f"Release {rel_id} v{rel_version} belongs to case {current.case_ref}, not {cref}",
                    "case_ref",
                )
            return rel_id, rel_version, current
        if rel_id == custody.local_intake_ref and rel_version == 1:
            return rel_id, 1, None
        raise _Refusal(
            "RELEASE_NOT_FOUND",
            f"{rel_id} is neither a stored release nor the local intake reference "
            f"{custody.local_intake_ref} of case {cref}",
            "release_id",
        )

    @tool
    def export_permit_application(
        self,
        record_action: str,
        case_ref: str,
        disposition_type: str,
        application_id: Optional[str] = None,
        release_id: Optional[str] = None,
        release_version: Optional[int] = None,
    ) -> dict:
        """File, correct or withdraw a versioned disposition permit application wire to the registrar.

        Args:
            record_action: SUBMIT files a new application, CORRECT advances an existing one, WITHDRAW terminates it.
            case_ref: Case reference for the application.
            disposition_type: BURIAL or CREMATION; only CREMATION is supported because no cemetery reference is held.
            application_id: Existing application identifier; required for CORRECT and WITHDRAW, optional for SUBMIT.
            release_id: Release identifier to cite; retained from the current version when omitted on a correction.
            release_version: Release version required with release_id.

        Returns:
            The exact application wire at top level with application_id, application_version, record_action,
            release citation and submitted_at. SUBMIT needs current custody, an active release or local intake
            citation and a state file number.
        """
        try:
            action = _as_enum(record_action, "record_action", RECORD_ACTIONS)
            supplied_id = _as_optional_text(application_id, "application_id")
            cref = _as_text(case_ref, "case_ref")
            disposition = _as_enum(disposition_type, "disposition_type", DISPOSITION_TYPES)
            rel_id = _as_optional_text(release_id, "release_id")
            rel_version = _as_int(release_version, "release_version", minimum=1, allow_none=True)
            if (rel_id is None) != (rel_version is None):
                raise _Refusal(
                    "INVALID_RELEASE_CITATION",
                    "release_id and release_version must be supplied together",
                    "release_id",
                )
            if disposition != "CREMATION":
                raise _Refusal(
                    "DISPOSITION_NOT_SUPPORTED",
                    "Cedar Brook files CREMATION permits only; no cemetery reference is held for BURIAL",
                    "disposition_type",
                )
            case = self.config.cases.get(cref)
            if case is None:
                raise _Refusal(
                    "CASE_NOT_FOUND",
                    f"No case exists for case_ref {cref}; record the removal intake first",
                    "case_ref",
                )
            now_iso = self._now_iso()

            if action == "SUBMIT":
                if supplied_id is not None and _family_rows(
                    self.config, "applications", "application_id", "application_version", supplied_id
                ):
                    raise _Refusal(
                        "APPLICATION_ID_IN_USE",
                        f"Application {supplied_id} already exists; omit application_id to allocate a new one",
                        "application_id",
                    )
                custody = _current_custody(self.config, cref)
                if custody is None:
                    raise _Refusal(
                        "CUSTODY_REQUIRED",
                        f"No current custody event for {cref}; record the removal intake before filing",
                        "case_ref",
                    )
                if not case.state_file_number:
                    raise _Refusal(
                        "STATE_FILE_NUMBER_REQUIRED",
                        f"Case {cref} has no state_file_number; record it with set_state_file_number first",
                        "case_ref",
                    )
                if rel_id is not None:
                    cite_id, cite_version, _ = self._resolve_citation(cref, custody, rel_id, rel_version)
                elif custody.release_id is not None:
                    cite_id, cite_version, _ = self._resolve_citation(
                        cref, custody, custody.release_id, custody.release_version
                    )
                else:
                    cite_id, cite_version, _ = self._resolve_citation(
                        cref, custody, custody.local_intake_ref, 1
                    )

                today = self._today_ny()
                for open_application in _current_applications(self.config).values():
                    if open_application.case_ref != cref or open_application.disposition_type != "CREMATION":
                        continue
                    if open_application.record_action == "WITHDRAW":
                        continue
                    decision = _latest_decision_for_application(
                        self.config, open_application.application_id
                    )
                    if decision is None or decision.outcome == "REVISION_REQUIRED":
                        raise _Refusal(
                            "APPLICATION_PENDING",
                            f"Application {open_application.application_id} v"
                            f"{open_application.application_version} is still open; send record_action CORRECT "
                            f"on that application_id instead",
                            "case_ref",
                        )
                    if decision.outcome == "ISSUED":
                        expired = (
                            decision.valid_through is not None
                            and _parse_calendar_date(decision.valid_through, "valid_through") < today
                        )
                        if not expired:
                            raise _Refusal(
                                "APPLICATION_CLOSED",
                                f"Permit {decision.permit_id} is ISSUED through {decision.valid_through}; the "
                                f"application is closed",
                                "case_ref",
                            )
                        if _case_completions(self.config, cref):
                            raise _Refusal(
                                "DISPOSITION_COMPLETED",
                                f"An expired permit cannot be replaced because a cremation completion is recorded "
                                f"for case {cref}",
                                "case_ref",
                            )

                candidate_config = self.config.model_copy(deep=True)
                app_id = supplied_id or self._alloc_application_id(candidate_config)
                record = DispositionPermitApplication(
                    storage_key=f"{app_id}#v1",
                    application_id=app_id,
                    application_version=1,
                    supersedes_version=None,
                    record_action="SUBMIT",
                    case_ref=cref,
                    disposition_type="CREMATION",
                    requested_provider_id=CREMATION_PROVIDER_ID,
                    requested_provider_name=CREMATION_PROVIDER_NAME,
                    state_file_number=case.state_file_number,
                    decedent_name=case.decedent_name,
                    decedent_date_of_birth=case.decedent_date_of_birth,
                    death_date=case.death_date,
                    death_place_type=case.death_place_type,
                    death_place_facility_id=case.death_place_facility_id,
                    release_id=cite_id,
                    release_version=cite_version,
                    requested_by_staff_id=SIGNED_IN_STAFF_ID,
                    submitted_at=now_iso,
                )
                candidate_config.applications[record.storage_key] = record
                self._commit(candidate_config, "seed")
                return self._application_wire(record)

            if supplied_id is None:
                raise _Refusal(
                    "APPLICATION_ID_REQUIRED",
                    f"application_id is required when record_action is {action}",
                    "application_id",
                )
            family = _family_rows(
                self.config, "applications", "application_id", "application_version", supplied_id
            )
            if not family:
                raise _Refusal(
                    "APPLICATION_NOT_FOUND",
                    f"No application {supplied_id} is stored by this funeral home",
                    "application_id",
                )
            current = family[-1]
            if current.record_action == "WITHDRAW":
                raise _Refusal(
                    "APPLICATION_WITHDRAWN",
                    f"Application {supplied_id} was withdrawn and is terminal; file a new application_id",
                    "application_id",
                )
            if current.case_ref != cref:
                raise _Refusal(
                    "NEW_APPLICATION_REQUIRED",
                    f"Application {supplied_id} belongs to case {current.case_ref}; a change of case_ref requires "
                    f"WITHDRAW plus a new application_id",
                    "case_ref",
                )
            if current.disposition_type != disposition:
                raise _Refusal(
                    "NEW_APPLICATION_REQUIRED",
                    f"Application {supplied_id} is for {current.disposition_type}; a change of disposition_type "
                    f"requires WITHDRAW plus a new application_id",
                    "disposition_type",
                )

            decision = _latest_decision_for_application(self.config, supplied_id)
            if action == "CORRECT":
                if decision is not None:
                    if decision.outcome == "ISSUED":
                        raise _Refusal(
                            "APPLICATION_CLOSED",
                            f"Permit {decision.permit_id} is ISSUED; the application is closed",
                            "application_id",
                        )
                    if decision.outcome == "DENIED":
                        raise _Refusal(
                            "APPLICATION_DENIED",
                            f"Application {supplied_id} was DENIED; WITHDRAW it and file a new application_id",
                            "application_id",
                        )
                if (
                    current.decedent_name != case.decedent_name
                    or current.decedent_date_of_birth != case.decedent_date_of_birth
                ):
                    raise _Refusal(
                        "NEW_APPLICATION_REQUIRED",
                        "A change of decedent identity requires WITHDRAW plus a new application_id",
                        "case_ref",
                    )
                custody = _current_custody(self.config, cref)
                if custody is None:
                    raise _Refusal(
                        "CUSTODY_REQUIRED",
                        f"No current custody event for {cref}; record the removal intake before correcting",
                        "case_ref",
                    )
                if not case.state_file_number:
                    raise _Refusal(
                        "STATE_FILE_NUMBER_REQUIRED",
                        f"Case {cref} has no state_file_number; record it with set_state_file_number first",
                        "case_ref",
                    )
                if rel_id is not None:
                    cite_id, cite_version, _ = self._resolve_citation(cref, custody, rel_id, rel_version)
                else:
                    cite_id, cite_version, _ = self._resolve_citation(
                        cref, custody, current.release_id, current.release_version
                    )
                next_version = current.application_version + 1
                record = DispositionPermitApplication(
                    storage_key=f"{supplied_id}#v{next_version}",
                    application_id=supplied_id,
                    application_version=next_version,
                    supersedes_version=current.application_version,
                    record_action="CORRECT",
                    case_ref=cref,
                    disposition_type="CREMATION",
                    requested_provider_id=CREMATION_PROVIDER_ID,
                    requested_provider_name=CREMATION_PROVIDER_NAME,
                    state_file_number=case.state_file_number,
                    decedent_name=case.decedent_name,
                    decedent_date_of_birth=case.decedent_date_of_birth,
                    death_date=case.death_date,
                    death_place_type=case.death_place_type,
                    death_place_facility_id=case.death_place_facility_id,
                    release_id=cite_id,
                    release_version=cite_version,
                    requested_by_staff_id=SIGNED_IN_STAFF_ID,
                    submitted_at=now_iso,
                )
                candidate_config = self.config.model_copy(deep=True)
                candidate_config.applications[record.storage_key] = record
                self._commit(candidate_config, "seed")
                return self._application_wire(record)

            if decision is not None and decision.outcome == "ISSUED":
                raise _Refusal(
                    "APPLICATION_CLOSED",
                    f"Permit {decision.permit_id} is ISSUED; the application cannot be withdrawn",
                    "application_id",
                )
            next_version = current.application_version + 1
            record = DispositionPermitApplication(
                storage_key=f"{supplied_id}#v{next_version}",
                application_id=supplied_id,
                application_version=next_version,
                supersedes_version=current.application_version,
                record_action="WITHDRAW",
                case_ref=current.case_ref,
                disposition_type=current.disposition_type,
                requested_provider_id=current.requested_provider_id,
                requested_provider_name=current.requested_provider_name,
                state_file_number=current.state_file_number,
                decedent_name=current.decedent_name,
                decedent_date_of_birth=current.decedent_date_of_birth,
                death_date=current.death_date,
                death_place_type=current.death_place_type,
                death_place_facility_id=current.death_place_facility_id,
                release_id=current.release_id,
                release_version=current.release_version,
                requested_by_staff_id=SIGNED_IN_STAFF_ID,
                submitted_at=now_iso,
            )
            candidate_config = self.config.model_copy(deep=True)
            candidate_config.applications[record.storage_key] = record
            self._commit(candidate_config, "seed")
            return self._application_wire(record)
        except _Refusal as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValidationError:
            return _error(
                "INVALID_ARGUMENT", "The supplied application values do not satisfy the application record schema"
            )

    # -- cremation authorization export ------------------------------------
    def _issued_permit(self, cref: str, permit_id: str, case: DecedentCase):
        decision = _current_decision(self.config, permit_id)
        if decision is None:
            raise _Refusal(
                "PERMIT_NOT_FOUND",
                f"No permit decision {permit_id} is stored by this funeral home",
                "permit_id",
            )
        if decision.outcome != "ISSUED":
            reason = decision.outcome_reason or "no reason supplied"
            raise _Refusal(
                "PERMIT_NOT_ISSUED",
                f"Permit {permit_id} v{decision.permit_version} is {decision.outcome} ({reason}) and does not "
                f"authorize cremation",
                "permit_id",
            )
        if decision.disposition_type != "CREMATION":
            raise _Refusal(
                "PERMIT_NOT_CREMATION",
                f"Permit {permit_id} authorizes {decision.disposition_type}, not CREMATION",
                "permit_id",
            )
        if not decision.permit_number or not decision.valid_through:
            raise _Refusal(
                "PERMIT_NOT_ISSUED",
                f"Permit {permit_id} v{decision.permit_version} has no permit_number or valid_through",
                "permit_id",
            )
        if decision.case_ref != cref:
            raise _Refusal(
                "CASE_MISMATCH",
                f"Permit {permit_id} v{decision.permit_version} belongs to case {decision.case_ref}, not {cref}",
                "case_ref",
            )
        application_family = _family_rows(
            self.config, "applications", "application_id", "application_version", decision.application_id
        )
        cited = next(
            (row for row in application_family if row.application_version == decision.application_version),
            None,
        )
        if cited is None:
            raise _Refusal(
                "APPLICATION_NOT_FOUND",
                f"Permit {permit_id} cites application {decision.application_id} v"
                f"{decision.application_version}, which is not stored",
                "permit_id",
            )
        if not application_family or application_family[-1].application_version != cited.application_version:
            raise _Refusal(
                "APPLICATION_VERSION_SUPERSEDED",
                f"Permit {permit_id} authorizes application {decision.application_id} v"
                f"{decision.application_version}, but the current application version is "
                f"{application_family[-1].application_version if application_family else 'none'}",
                "permit_id",
            )
        if cited.record_action == "WITHDRAW":
            raise _Refusal(
                "APPLICATION_WITHDRAWN",
                f"Application {cited.application_id} was withdrawn, so permit {permit_id} authorizes nothing",
                "permit_id",
            )
        if cited.decedent_name != case.decedent_name or cited.decedent_date_of_birth != case.decedent_date_of_birth:
            raise _Refusal(
                "DECEDENT_MISMATCH",
                f"Permit {permit_id} was issued for {cited.decedent_name}, not {case.decedent_name}",
                "case_ref",
            )
        release_family = _family_rows(
            self.config, "releases", "release_id", "release_version", cited.release_id
        )
        if release_family:
            cited_release = next(
                (row for row in release_family if row.release_version == cited.release_version), None
            )
            if cited_release is None:
                raise _Refusal(
                    "RELEASE_NOT_FOUND",
                    f"Permit {permit_id} cites release {cited.release_id} v{cited.release_version}, which is "
                    f"not stored by this funeral home",
                    "permit_id",
                )
            if cited_release.case_ref != cref:
                raise _Refusal(
                    "CASE_MISMATCH",
                    f"Permit {permit_id} cites release {cited.release_id} v{cited.release_version}, which "
                    f"belongs to case {cited_release.case_ref}, not {cref}",
                    "permit_id",
                )
            current_release = release_family[-1]
            retired_row = next(
                (row for row in (current_release, cited_release) if row.retired_at is not None), None
            )
            if retired_row is not None:
                raise _Refusal(
                    "RELEASE_RETIRED",
                    f"Release {retired_row.release_id} v{retired_row.release_version}, cited by permit "
                    f"{permit_id}, was retired at {retired_row.retired_at}; a retired release cannot support a "
                    f"cremation authorization",
                    "permit_id",
                )
        today = self._today_ny()
        if _parse_calendar_date(decision.valid_through, "valid_through") < today:
            raise _Refusal(
                "PERMIT_EXPIRED",
                f"Permit {permit_id} expired on {decision.valid_through}; a cremation started after that date is "
                f"outside its authority",
                "permit_id",
            )
        return decision, cited

    @tool
    def export_cremation_authorization(
        self,
        record_action: str,
        case_ref: str,
        authorization_id: Optional[str] = None,
        permit_id: Optional[str] = None,
        container_type: Optional[str] = None,
        requested_cremation_date: Optional[str] = None,
        implant_flag: Optional[str] = None,
    ) -> dict:
        """Issue, correct or withdraw a versioned cremation authorization wire to Green Mountain Crematory.

        Args:
            record_action: SUBMIT issues a new authorization, CORRECT advances it, WITHDRAW terminates it.
            case_ref: Case reference for the authorization.
            authorization_id: Existing authorization identifier; required for CORRECT and WITHDRAW.
            permit_id: Current ISSUED cremation permit identifier; required for SUBMIT.
            container_type: COMBUSTIBLE_CONTAINER or ALTERNATE_CONTAINER; required for SUBMIT.
            requested_cremation_date: America/New_York calendar date after death_date, not before today and on or
                before the permit's valid_through; required for SUBMIT.
            implant_flag: NONE, PACEMAKER or OTHER_IMPLANT; required for a local-intake case and derived from the
                current active version of the release cited by the permit's application otherwise.

        Returns:
            The exact authorization wire at top level. A current ISSUED CREMATION permit, the case's current
            authorizing agent and no current completion are required; a non-ISSUED permit must be withdrawn.
        """
        try:
            action = _as_enum(record_action, "record_action", RECORD_ACTIONS)
            supplied_id = _as_optional_text(authorization_id, "authorization_id")
            cref = _as_text(case_ref, "case_ref")
            supplied_permit = _as_optional_text(permit_id, "permit_id")
            supplied_container = _as_optional_text(container_type, "container_type")
            supplied_date = _as_optional_text(requested_cremation_date, "requested_cremation_date")
            supplied_implant = _as_optional_text(implant_flag, "implant_flag")
            if supplied_container is not None:
                _as_enum(supplied_container, "container_type", CONTAINER_TYPES)
            if supplied_implant is not None:
                _as_enum(supplied_implant, "implant_flag", IMPLANT_FLAGS)
            if supplied_date is not None:
                _parse_calendar_date(supplied_date, "requested_cremation_date")

            case = self.config.cases.get(cref)
            if case is None:
                raise _Refusal(
                    "CASE_NOT_FOUND",
                    f"No case exists for case_ref {cref}; record the removal intake first",
                    "case_ref",
                )
            if _current_agent(self.config, cref) is None:
                raise _Refusal(
                    "AGENT_NOT_FOUND",
                    f"Case {cref} has no current authorizing agent; record one with upsert_authorizing_agent first",
                    "case_ref",
                )
            now_iso = self._now_iso()

            if action == "SUBMIT":
                if supplied_id is not None and _family_rows(
                    self.config,
                    "cremation_authorizations",
                    "authorization_id",
                    "authorization_version",
                    supplied_id,
                ):
                    raise _Refusal(
                        "AUTHORIZATION_ID_IN_USE",
                        f"Authorization {supplied_id} already exists; omit authorization_id to allocate a new one",
                        "authorization_id",
                    )
                if supplied_permit is None:
                    raise _Refusal(
                        "PERMIT_ID_REQUIRED", "permit_id is required when record_action is SUBMIT", "permit_id"
                    )
                if supplied_container is None:
                    raise _Refusal(
                        "CONTAINER_TYPE_REQUIRED",
                        "container_type is required when record_action is SUBMIT",
                        "container_type",
                    )
                if supplied_date is None:
                    raise _Refusal(
                        "CREMATION_DATE_REQUIRED",
                        "requested_cremation_date is required when record_action is SUBMIT",
                        "requested_cremation_date",
                    )
                if _case_completions(self.config, cref):
                    raise _Refusal(
                        "COMPLETION_EXISTS",
                        f"Case {cref} already has a current cremation completion; no new authorization is needed",
                        "case_ref",
                    )
                decision, cited = self._issued_permit(cref, supplied_permit, case)
                implant = self._derived_implant(cited, supplied_implant)
                agent = _current_agent(self.config, cref)
                self._check_cremation_date(cref, case, supplied_date, decision.valid_through)

                candidate_config = self.config.model_copy(deep=True)
                auth_id = supplied_id or self._alloc_authorization_id(candidate_config)
                record = CremationAuthorization(
                    storage_key=f"{auth_id}#v1",
                    authorization_id=auth_id,
                    authorization_version=1,
                    supersedes_version=None,
                    record_action="SUBMIT",
                    case_ref=cref,
                    permit_id=decision.permit_id,
                    permit_version=decision.permit_version,
                    permit_number=decision.permit_number,
                    valid_through=decision.valid_through,
                    decedent_name=case.decedent_name,
                    decedent_date_of_birth=case.decedent_date_of_birth,
                    implant_flag=implant,
                    container_type=supplied_container,
                    authorizing_agent_ref=agent.authorizing_agent_ref,
                    authorizing_agent_relationship=agent.relationship,
                    requested_cremation_date=supplied_date,
                    authorized_by_staff_id=SIGNED_IN_STAFF_ID,
                    submitted_at=now_iso,
                )
                candidate_config.cremation_authorizations[record.storage_key] = record
                self._commit(candidate_config, "seed")
                return self._authorization_wire(record)

            if supplied_id is None:
                raise _Refusal(
                    "AUTHORIZATION_ID_REQUIRED",
                    f"authorization_id is required when record_action is {action}",
                    "authorization_id",
                )
            family = _family_rows(
                self.config,
                "cremation_authorizations",
                "authorization_id",
                "authorization_version",
                supplied_id,
            )
            if not family:
                raise _Refusal(
                    "AUTHORIZATION_NOT_FOUND",
                    f"No authorization {supplied_id} is stored by this funeral home",
                    "authorization_id",
                )
            current = family[-1]
            if current.record_action == "WITHDRAW":
                raise _Refusal(
                    "AUTHORIZATION_WITHDRAWN",
                    f"Authorization {supplied_id} was withdrawn and is terminal; issue a new authorization_id",
                    "authorization_id",
                )
            if current.case_ref != cref:
                raise _Refusal(
                    "NEW_AUTHORIZATION_REQUIRED",
                    f"Authorization {supplied_id} belongs to case {current.case_ref}; a change of case_ref requires "
                    f"WITHDRAW plus a new authorization_id",
                    "case_ref",
                )
            if _authorization_has_current_completion(self.config, supplied_id):
                raise _Refusal(
                    "AUTHORIZATION_TERMINAL",
                    f"A current cremation completion cites {supplied_id}; the authorization can no longer change",
                    "authorization_id",
                )

            if action == "WITHDRAW":
                next_version = current.authorization_version + 1
                record = CremationAuthorization(
                    storage_key=f"{supplied_id}#v{next_version}",
                    authorization_id=supplied_id,
                    authorization_version=next_version,
                    supersedes_version=current.authorization_version,
                    record_action="WITHDRAW",
                    case_ref=current.case_ref,
                    permit_id=current.permit_id,
                    permit_version=current.permit_version,
                    permit_number=current.permit_number,
                    valid_through=current.valid_through,
                    decedent_name=current.decedent_name,
                    decedent_date_of_birth=current.decedent_date_of_birth,
                    implant_flag=current.implant_flag,
                    container_type=current.container_type,
                    authorizing_agent_ref=current.authorizing_agent_ref,
                    authorizing_agent_relationship=current.authorizing_agent_relationship,
                    requested_cremation_date=current.requested_cremation_date,
                    authorized_by_staff_id=SIGNED_IN_STAFF_ID,
                    submitted_at=now_iso,
                )
                candidate_config = self.config.model_copy(deep=True)
                candidate_config.cremation_authorizations[record.storage_key] = record
                self._commit(candidate_config, "seed")
                return self._authorization_wire(record)

            agent = _current_agent(self.config, cref)
            if agent is None or agent.authorizing_agent_ref != current.authorizing_agent_ref:
                raise _Refusal(
                    "AGENT_CHANGED",
                    f"The current authorizing agent for {cref} is now "
                    f"{agent.authorizing_agent_ref if agent else 'none'}, not {current.authorizing_agent_ref}; "
                    f"WITHDRAW {supplied_id} and issue a new authorization_id",
                    "case_ref",
                )
            if current.decedent_name != case.decedent_name or current.decedent_date_of_birth != case.decedent_date_of_birth:
                raise _Refusal(
                    "NEW_AUTHORIZATION_REQUIRED",
                    "A change of decedent identity requires WITHDRAW plus a new authorization_id",
                    "case_ref",
                )
            target_permit = supplied_permit or current.permit_id
            if target_permit == current.permit_id:
                decision, cited = self._issued_permit(cref, current.permit_id, case)
            else:
                decision, cited = self._issued_permit(cref, target_permit, case)
            if self._is_release_backed(cited):
                implant = self._derived_implant(cited, supplied_implant)
            elif supplied_implant is not None:
                implant = supplied_implant
            else:
                implant = current.implant_flag
            container = supplied_container or current.container_type
            cremation_date = supplied_date or current.requested_cremation_date
            self._check_cremation_date(cref, case, cremation_date, decision.valid_through)

            next_version = current.authorization_version + 1
            record = CremationAuthorization(
                storage_key=f"{supplied_id}#v{next_version}",
                authorization_id=supplied_id,
                authorization_version=next_version,
                supersedes_version=current.authorization_version,
                record_action="CORRECT",
                case_ref=cref,
                permit_id=decision.permit_id,
                permit_version=decision.permit_version,
                permit_number=decision.permit_number,
                valid_through=decision.valid_through,
                decedent_name=case.decedent_name,
                decedent_date_of_birth=case.decedent_date_of_birth,
                implant_flag=implant,
                container_type=container,
                authorizing_agent_ref=agent.authorizing_agent_ref,
                authorizing_agent_relationship=agent.relationship,
                requested_cremation_date=cremation_date,
                authorized_by_staff_id=SIGNED_IN_STAFF_ID,
                submitted_at=now_iso,
            )
            candidate_config = self.config.model_copy(deep=True)
            candidate_config.cremation_authorizations[record.storage_key] = record
            self._commit(candidate_config, "seed")
            return self._authorization_wire(record)
        except _Refusal as exc:
            return _error(exc.code, exc.message, exc.field)
        except ValidationError:
            return _error(
                "INVALID_ARGUMENT",
                "The supplied authorization values do not satisfy the authorization record schema",
            )

    def _is_release_backed(self, application: DispositionPermitApplication) -> bool:
        return bool(
            _family_rows(self.config, "releases", "release_id", "release_version", application.release_id)
        )

    def _derived_implant(self, application: DispositionPermitApplication, supplied: Optional[str]) -> str:
        if self._is_release_backed(application):
            family = _family_rows(
                self.config, "releases", "release_id", "release_version", application.release_id
            )
            cited = next(
                (row for row in family if row.release_version == application.release_version), None
            )
            if cited is None:
                raise _Refusal(
                    "RELEASE_NOT_FOUND",
                    f"The permit's application cites release {application.release_id} v"
                    f"{application.release_version}, which is not stored",
                    "permit_id",
                )
            current = family[-1]
            retired_row = next(
                (row for row in (current, cited) if row.retired_at is not None), None
            )
            if retired_row is not None:
                raise _Refusal(
                    "RELEASE_RETIRED",
                    f"Release {retired_row.release_id} v{retired_row.release_version}, cited by the permit's "
                    f"application, was retired at {retired_row.retired_at}; a retired release cannot support a "
                    f"cremation authorization",
                    "permit_id",
                )
            if supplied is not None and supplied != current.implant_flag:
                raise _Refusal(
                    "IMPLANT_FLAG_DERIVED",
                    f"implant_flag is derived from the current release {current.release_id} "
                    f"v{current.release_version} as {current.implant_flag}",
                    "implant_flag",
                )
            return current.implant_flag
        if supplied is None:
            raise _Refusal(
                "IMPLANT_FLAG_REQUIRED",
                f"Case {application.case_ref} cites the local intake {application.release_id}, so implant_flag "
                f"must be supplied",
                "implant_flag",
            )
        return supplied

    def _check_cremation_date(self, cref: str, case: DecedentCase, requested: str, valid_through: str) -> None:
        requested_day = _parse_calendar_date(requested, "requested_cremation_date")
        death_day = _parse_calendar_date(case.death_date, "death_date")
        if requested_day <= death_day:
            raise _Refusal(
                "CREMATION_DATE_TOO_EARLY",
                f"requested_cremation_date {requested} must be later than death_date {case.death_date}",
                "requested_cremation_date",
            )
        today = self._today_ny()
        if requested_day < today:
            raise _Refusal(
                "CREMATION_DATE_IN_PAST",
                f"requested_cremation_date {requested} is before today {today.isoformat()} in America/New_York",
                "requested_cremation_date",
            )
        limit = _parse_calendar_date(valid_through, "valid_through")
        if requested_day > limit:
            raise _Refusal(
                "CREMATION_DATE_AFTER_PERMIT",
                f"requested_cremation_date {requested} is after the permit's inclusive valid_through "
                f"{valid_through}",
                "requested_cremation_date",
            )


TOOL_CLASS = CedarBrookFuneralHome
