"""Winooski Valley Medical Center morgue-coordinator environment.

The hospital desk records hospital deaths (pronouncement, next-of-kin contact
attempts), exports versioned death referrals to the Winooski District Medical
Examiner Office, imports the examiner's jurisdiction decisions that gate the
morgue door, and exports, corrects or retires hospital releases of remains to
Cedar Brook Funeral Home.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timezone
from typing import Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

LOCAL_TZ = ZoneInfo("America/New_York")

OWN_FACILITY_ID = "FAC-WVM-01"
OWN_FACILITY_NAME = "Winooski Valley Medical Center"
ME_OFFICE_ID = "FAC-MED-03"
FUNERAL_HOME_ID = "FAC-FH-014"

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
CASE_REF_RE = re.compile(r"^DEC-\d{4}-\d{4}$")
CASE_REF_PARTS_RE = re.compile(r"^DEC-(\d{4})-(\d{4})$")
TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")

StaffRole = Literal["MORGUE_COORDINATOR", "CLINICIAN"]
ContactMethod = Literal["PHONE", "IN_PERSON", "LETTER", "OTHER"]
ContactOutcome = Literal["REACHED", "NO_ANSWER", "LEFT_MESSAGE", "WRONG_NUMBER", "DECLINED"]
ReportableCriteria = Literal[
    "UNATTENDED_DEATH",
    "SUSPICIOUS_CIRCUMSTANCES",
    "TRAUMATIC_INJURY",
    "DEATH_WITHIN_24H_OF_ADMISSION",
    "OTHER",
]
RecordAction = Literal["SUBMIT", "CORRECT", "WITHDRAW"]
Jurisdiction = Literal["ACCEPTED", "DECLINED"]
CustodyHolder = Literal["MEDICAL_EXAMINER", "HOSPITAL"]
DeclinedReason = Literal["NOT_REPORTABLE", "ATTENDING_PHYSICIAN_CERTIFIES", "OTHER"]
ImplantFlag = Literal["NONE", "PACEMAKER", "OTHER_IMPLANT"]
DraftStatus = Literal["NONE", "DRAFT", "STAGED_CORRECTION", "DISCARDED"]

REPORTABLE_CRITERIA = {
    "UNATTENDED_DEATH",
    "SUSPICIOUS_CIRCUMSTANCES",
    "TRAUMATIC_INJURY",
    "DEATH_WITHIN_24H_OF_ADMISSION",
    "OTHER",
}
RECORD_ACTIONS = {"SUBMIT", "CORRECT", "WITHDRAW"}
JURISDICTIONS = {"ACCEPTED", "DECLINED"}
CUSTODY_HOLDERS = {"MEDICAL_EXAMINER", "HOSPITAL"}
DECLINED_REASONS = {"NOT_REPORTABLE", "ATTENDING_PHYSICIAN_CERTIFIES", "OTHER"}
IMPLANT_FLAGS = {"NONE", "PACEMAKER", "OTHER_IMPLANT"}
CONTACT_METHODS = {"PHONE", "IN_PERSON", "LETTER", "OTHER"}
CONTACT_OUTCOMES = {"REACHED", "NO_ANSWER", "LEFT_MESSAGE", "WRONG_NUMBER", "DECLINED"}
STAFF_ROLES = {"MORGUE_COORDINATOR", "CLINICIAN"}


class _Refusal(Exception):
    """Internal refusal carrying the native error envelope."""

    def __init__(self, code: str, message: str, field: str) -> None:
        super().__init__(message)
        self.payload = {"error": {"code": code, "message": message, "field": field}}


# ---------------------------------------------------------------------------
# Argument helpers (the ToolManager does not validate or coerce arguments)
# ---------------------------------------------------------------------------


def _require_str(value: object, field: str, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a string.", field)
    if not allow_empty and not value.strip():
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a non-empty string.", field)
    return value


def _require_int(value: object, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be an integer.", field)
    if minimum is not None and value < minimum:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be >= {minimum}.", field)
    return value


def _require_enum(value: object, allowed: set, field: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        listed = ", ".join(sorted(allowed))
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be one of: {listed}.", field)
    return value


def _require_date(value: object, field: str) -> date:
    text = _require_str(value, field)
    if not DATE_RE.match(text):
        raise _Refusal("INVALID_DATE", f"{field} must be a calendar date in YYYY-MM-DD format.", field)
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise _Refusal("INVALID_DATE", f"{field} is not a real calendar date: {text}.", field) from exc


def _normalize_nullable(value: object) -> object:
    if isinstance(value, str) and value.strip().lower() in ("", "null"):
        return None
    return value


def _parse_ts(value: object, field: str) -> datetime:
    text = _require_str(value, field)
    if not TS_RE.match(text):
        raise _Refusal(
            "INVALID_TIMESTAMP",
            f"{field} must be an ISO 8601 UTC timestamp ending in Z, e.g. 2026-03-10T14:00:00Z.",
            field,
        )
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def _parse_state_ts(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _local_date_of(moment: datetime) -> date:
    return moment.astimezone(LOCAL_TZ).date()


def _format_ts(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------


class StaffMember(BaseModel):
    staff_id: str = Field(default="", description="Identifier carried on wires, e.g. MORGUE-COORD-02.")
    role: StaffRole = Field(default="MORGUE_COORDINATOR", description="MORGUE_COORDINATOR or CLINICIAN.")
    facility_id: str = Field(default=OWN_FACILITY_ID, description="Facility where the staff member works.")
    active: bool = Field(default=True, description="Whether the id may be used on a new record.")


class FacilityReference(BaseModel):
    facility_id: str = Field(default="", description="Reference facility id, e.g. FAC-MED-03.")
    facility_name: str = Field(default="", description="Verbatim display name used on wires.")


class Pronouncement(BaseModel):
    pronouncement_id: str = Field(default="", description="Local id PRN-YYYY-NNNN.")
    case_ref: str = Field(default="", description="Hospital-allocated DEC-YYYY-NNNN case reference; immutable.")
    decedent_name: str = Field(default="", description="Name of the decedent.")
    decedent_date_of_birth: str = Field(default="", description="Calendar date YYYY-MM-DD in America/New_York.")
    pronouncing_clinician_id: str = Field(default="", description="Active CLINICIAN staff id.")
    pronounced_at: str = Field(default="", description="ISO 8601 UTC timestamp ending in Z.")
    pronouncement_unit: str = Field(default="", description="Hospital unit or location of pronouncement.")
    recorded_at: str = Field(default="", description="ISO 8601 UTC timestamp when the record was created.")
    updated_at: str = Field(default="", description="ISO 8601 UTC timestamp of the most recent correction.")


class NextOfKinContactAttempt(BaseModel):
    attempt_id: str = Field(default="", description="Local id NOKA-YYYY-NNNN-NN.")
    case_ref: str = Field(default="", description="Case reference whose pronouncement is being contacted.")
    attempted_at: str = Field(default="", description="ISO 8601 UTC timestamp ending in Z.")
    contact_method: ContactMethod = Field(default="PHONE", description="PHONE, IN_PERSON, LETTER or OTHER.")
    outcome: ContactOutcome = Field(default="NO_ANSWER", description="REACHED, NO_ANSWER, LEFT_MESSAGE, WRONG_NUMBER or DECLINED.")
    contact_note: str = Field(default="", description="Non-empty free-text note copied onto a referral when selected.")
    logged_at: str = Field(default="", description="ISO 8601 UTC timestamp when the attempt was recorded.")


class ReferralDraft(BaseModel):
    case_ref: str = Field(default="", description="DEC-YYYY-NNNN taken from the current pronouncement.")
    reportable_criteria: ReportableCriteria = Field(default="OTHER", description="Closed reportable-criteria value.")
    next_of_kin_contact_attempt_id: str = Field(default="", description="Selected NOKA attempt id.")
    referring_staff_id: str = Field(default="", description="Active MORGUE_COORDINATOR staff id.")
    pronouncement_id: str = Field(default="", description="Source pronouncement snapshot id.")
    decedent_name: str = Field(default="", description="Snapshot of the pronouncement decedent name.")
    decedent_date_of_birth: str = Field(default="", description="Snapshot of the pronouncement date of birth.")
    pronounced_at: str = Field(default="", description="Snapshot of the pronouncement timestamp.")
    pronouncing_clinician_id: str = Field(default="", description="Snapshot of the pronouncing clinician id.")
    next_of_kin_contact_note: str = Field(default="", description="Copied verbatim from the selected attempt.")
    saved_at: str = Field(default="", description="ISO 8601 UTC timestamp of the latest draft save.")
    draft_for_version: int = Field(default=1, ge=1, description="Referral version this draft would export as.")


class ReferralVersion(BaseModel):
    referral_id: str = Field(default="", description="RFR-YYYY-NNNN allocated by the hospital.")
    referral_version: int = Field(default=1, ge=1, description="Integer >= 1; highest version is current.")
    supersedes_version: Optional[int] = Field(default=None, description="Null only on version 1.")
    record_action: RecordAction = Field(default="SUBMIT", description="SUBMIT, CORRECT or WITHDRAW.")
    case_ref: str = Field(default="", description="DEC-YYYY-NNNN for the hospital death.")
    facility_id: str = Field(default=OWN_FACILITY_ID, description="Fixed FAC-WVM-01.")
    facility_name: str = Field(default=OWN_FACILITY_NAME, description="Fixed Winooski Valley Medical Center.")
    decedent_name: str = Field(default="", description="Snapshot of the pronouncement decedent name.")
    decedent_date_of_birth: str = Field(default="", description="Snapshot of the pronouncement date of birth.")
    pronounced_at: str = Field(default="", description="Snapshot of the pronouncement timestamp.")
    reportable_criteria: ReportableCriteria = Field(default="OTHER", description="Closed reportable-criteria value.")
    pronouncing_clinician_id: str = Field(default="", description="Snapshot of the pronouncing clinician id.")
    next_of_kin_contact_note: str = Field(default="", description="Copied verbatim from the selected attempt.")
    referring_staff_id: str = Field(default="", description="Active MORGUE_COORDINATOR staff id.")
    submitted_at: str = Field(default="", description="ISO 8601 UTC timestamp set when the version was exported.")


class ReferralFamily(BaseModel):
    referral_id: str = Field(default="", description="RFR-YYYY-NNNN.")
    case_ref: str = Field(default="", description="Last-known DEC-YYYY-NNNN snapshot retained for lookups after a draft discard.")
    decedent_name: str = Field(default="", description="Last-known decedent-name snapshot retained for lookups after a draft discard.")
    draft_status: DraftStatus = Field(default="NONE", description="NONE, DRAFT, STAGED_CORRECTION or DISCARDED.")
    versions: List[ReferralVersion] = Field(default_factory=list, description="Exported versions in ascending order.")
    draft: Optional[ReferralDraft] = Field(default=None, description="Unsent draft or staged correction, if any.")


class JurisdictionDecision(BaseModel):
    decision_id: str = Field(default="", description="Peer-assigned decision id, e.g. JD-2026-0031.")
    decision_version: int = Field(default=1, ge=1, description="Highest version per decision_id is current.")
    supersedes_version: Optional[int] = Field(default=None, description="Null only on version 1.")
    referral_id: str = Field(default="", description="Referral id this decision answers.")
    referral_version: int = Field(default=1, ge=1, description="Exported referral version this decision answers.")
    case_ref: str = Field(default="", description="Must match the cited referral version's case_ref.")
    jurisdiction: Jurisdiction = Field(default="DECLINED", description="ACCEPTED or DECLINED.")
    custody_holder: CustodyHolder = Field(default="HOSPITAL", description="MEDICAL_EXAMINER when accepted, HOSPITAL when declined.")
    declined_reason: Optional[DeclinedReason] = Field(default=None, description="Null when ACCEPTED.")
    decided_at: str = Field(default="", description="ISO 8601 UTC timestamp ending in Z.")
    medical_examiner_id: str = Field(default="", description="Examiner staff id.")
    case_office_id: str = Field(default=ME_OFFICE_ID, description="Fixed FAC-MED-03.")
    is_current: bool = Field(default=True, description="Derived flag: highest decision_version for this decision_id.")
    received_at: str = Field(default="", description="Local ISO 8601 UTC import timestamp.")


class DecisionFamily(BaseModel):
    decision_id: str = Field(default="", description="Peer-assigned decision id.")
    versions: List[JurisdictionDecision] = Field(default_factory=list, description="Received versions in ascending order.")


class HospitalReleaseAuthorization(BaseModel):
    authority_record_id: str = Field(default="", description="HRA-YYYY-NNNN allocated by the release export.")
    authority_record_version: int = Field(default=1, ge=1, description="Always 1 for a newly created authorization.")
    case_ref: str = Field(default="", description="DEC-YYYY-NNNN copied from the release.")
    decedent_name: str = Field(default="", description="Decedent name copied from the release.")
    decedent_date_of_birth: str = Field(default="", description="Calendar date copied from the release.")
    death_date: str = Field(default="", description="Calendar date copied from the release.")


class ReleaseVersion(BaseModel):
    release_id: str = Field(default="", description="REL-YYYY-NNNN allocated by the hospital.")
    release_version: int = Field(default=1, ge=1, description="Highest version per release_id is current.")
    supersedes_version: Optional[int] = Field(default=None, description="Null only on version 1.")
    retired_at: Optional[str] = Field(default=None, description="Null while active; set together with retirement_reason.")
    retirement_reason: Optional[str] = Field(default=None, description="Null while active; set together with retired_at.")
    case_ref: str = Field(default="", description="DEC-YYYY-NNNN for the released remains.")
    releasing_party_id: str = Field(default=OWN_FACILITY_ID, description="Fixed FAC-WVM-01.")
    releasing_party_name: str = Field(default=OWN_FACILITY_NAME, description="Fixed Winooski Valley Medical Center.")
    authority_type: Literal["HOSPITAL_RELEASE"] = Field(default="HOSPITAL_RELEASE", description="Fixed HOSPITAL_RELEASE for this producer.")
    authority_record_id: str = Field(default="", description="Cited HospitalReleaseAuthorization id.")
    authority_record_version: int = Field(default=1, ge=1, description="Cited HospitalReleaseAuthorization version.")
    decedent_name: str = Field(default="", description="Decedent name.")
    decedent_date_of_birth: str = Field(default="", description="Calendar date YYYY-MM-DD.")
    death_date: str = Field(default="", description="Calendar date YYYY-MM-DD in America/New_York.")
    implant_flag: ImplantFlag = Field(default="NONE", description="NONE, PACEMAKER or OTHER_IMPLANT.")
    personal_effects_note: str = Field(default="", description="Non-empty description of personal effects released.")
    released_at: str = Field(default="", description="ISO 8601 UTC timestamp set on creation; unchanged by later versions.")
    released_by_staff_id: str = Field(default="", description="Active MORGUE_COORDINATOR staff id.")


class ReleaseFamily(BaseModel):
    release_id: str = Field(default="", description="REL-YYYY-NNNN.")
    versions: List[ReleaseVersion] = Field(default_factory=list, description="Exported versions in ascending order.")


# ---------------------------------------------------------------------------
# Opening fixtures
# ---------------------------------------------------------------------------


def _opening_staff() -> Dict[str, StaffMember]:
    rows = [
        StaffMember(staff_id="MORGUE-COORD-01", role="MORGUE_COORDINATOR", facility_id=OWN_FACILITY_ID, active=True),
        StaffMember(staff_id="MORGUE-COORD-02", role="MORGUE_COORDINATOR", facility_id=OWN_FACILITY_ID, active=True),
        StaffMember(staff_id="MD-4417", role="CLINICIAN", facility_id=OWN_FACILITY_ID, active=True),
        StaffMember(staff_id="MD-4418", role="CLINICIAN", facility_id=OWN_FACILITY_ID, active=True),
        StaffMember(staff_id="MD-4419", role="CLINICIAN", facility_id=OWN_FACILITY_ID, active=False),
    ]
    return {row.staff_id: row for row in rows}


def _opening_facilities() -> Dict[str, FacilityReference]:
    rows = [
        FacilityReference(facility_id=OWN_FACILITY_ID, facility_name=OWN_FACILITY_NAME),
        FacilityReference(facility_id=ME_OFFICE_ID, facility_name="Winooski District Medical Examiner Office"),
        FacilityReference(facility_id=FUNERAL_HOME_ID, facility_name="Cedar Brook Funeral Home"),
    ]
    return {row.facility_id: row for row in rows}


def _opening_pronouncements() -> Dict[str, Pronouncement]:
    row = Pronouncement(
        pronouncement_id="PRN-2026-0148",
        case_ref="DEC-2026-0148",
        decedent_name="Harold T. Bissette",
        decedent_date_of_birth="1938-11-14",
        pronouncing_clinician_id="MD-4417",
        pronounced_at="2026-03-10T11:22:00Z",
        pronouncement_unit="ED",
        recorded_at="2026-03-10T11:30:00Z",
        updated_at="2026-03-10T11:30:00Z",
    )
    return {row.pronouncement_id: row}


def _opening_nok_attempts() -> Dict[str, NextOfKinContactAttempt]:
    row = NextOfKinContactAttempt(
        attempt_id="NOKA-2026-0148-01",
        case_ref="DEC-2026-0148",
        attempted_at="2026-03-10T11:45:00Z",
        contact_method="PHONE",
        outcome="NO_ANSWER",
        contact_note="Daughter on file at 802-555-0143; not yet reached.",
        logged_at="2026-03-10T11:50:00Z",
    )
    return {row.attempt_id: row}


def _opening_referrals() -> Dict[str, ReferralFamily]:
    version = ReferralVersion(
        referral_id="RFR-2026-0148",
        referral_version=1,
        supersedes_version=None,
        record_action="SUBMIT",
        case_ref="DEC-2026-0148",
        facility_id=OWN_FACILITY_ID,
        facility_name=OWN_FACILITY_NAME,
        decedent_name="Harold T. Bissette",
        decedent_date_of_birth="1938-11-14",
        pronounced_at="2026-03-10T11:22:00Z",
        reportable_criteria="UNATTENDED_DEATH",
        pronouncing_clinician_id="MD-4417",
        next_of_kin_contact_note="Daughter on file at 802-555-0143; not yet reached.",
        referring_staff_id="MORGUE-COORD-02",
        submitted_at="2026-03-10T12:05:00Z",
    )
    family = ReferralFamily(
        referral_id="RFR-2026-0148",
        case_ref="DEC-2026-0148",
        decedent_name="Harold T. Bissette",
        draft_status="NONE",
        versions=[version],
        draft=None,
    )
    return {family.referral_id: family}


def _opening_release_authorizations() -> Dict[str, HospitalReleaseAuthorization]:
    row = HospitalReleaseAuthorization(
        authority_record_id="HRA-2026-0146",
        authority_record_version=1,
        case_ref="DEC-2026-0146",
        decedent_name="Margaret A. Doyle",
        decedent_date_of_birth="1941-07-02",
        death_date="2026-03-09",
    )
    return {row.authority_record_id: row}


def _opening_releases() -> Dict[str, ReleaseFamily]:
    version = ReleaseVersion(
        release_id="REL-2026-0092",
        release_version=1,
        supersedes_version=None,
        retired_at=None,
        retirement_reason=None,
        case_ref="DEC-2026-0146",
        releasing_party_id=OWN_FACILITY_ID,
        releasing_party_name=OWN_FACILITY_NAME,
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
    family = ReleaseFamily(release_id="REL-2026-0092", versions=[version])
    return {family.release_id: family}


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-03-10T14:00:00+00:00",
        description="Authoritative ISO 8601 timestamp; the runtime advances it and tools read 'now' from it.",
    )
    staff: Dict[str, StaffMember] = Field(default_factory=_opening_staff, description="Local staff directory keyed by staff_id.")
    facilities: Dict[str, FacilityReference] = Field(default_factory=_opening_facilities, description="Facility reference rows keyed by facility_id.")
    pronouncements: Dict[str, Pronouncement] = Field(default_factory=_opening_pronouncements, description="Hospital pronouncement records keyed by pronouncement_id.")
    nok_attempts: Dict[str, NextOfKinContactAttempt] = Field(default_factory=_opening_nok_attempts, description="Next-of-kin contact attempts keyed by attempt_id.")
    referrals: Dict[str, ReferralFamily] = Field(default_factory=_opening_referrals, description="Referral families keyed by referral_id.")
    decisions: Dict[str, DecisionFamily] = Field(default_factory=dict, description="Received jurisdiction decision families keyed by decision_id.")
    release_authorizations: Dict[str, HospitalReleaseAuthorization] = Field(default_factory=_opening_release_authorizations, description="Internal hospital release authorizations keyed by authority_record_id.")
    releases: Dict[str, ReleaseFamily] = Field(default_factory=_opening_releases, description="Release-of-remains families keyed by release_id.")


DATABASE_SCHEMA = [
    StaffMember,
    FacilityReference,
    Pronouncement,
    NextOfKinContactAttempt,
    ReferralDraft,
    ReferralVersion,
    ReferralFamily,
    JurisdictionDecision,
    DecisionFamily,
    HospitalReleaseAuthorization,
    ReleaseVersion,
    ReleaseFamily,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/staff",
        "/facilities",
        "/pronouncements",
        "/nok_attempts",
        "/referrals",
        "/decisions",
        "/release_authorizations",
        "/releases",
    ],
    "advance": ["/decisions"],
    "protected": ["/current_time"],
    "collections": {
        "/staff": {"key": "staff_id"},
        "/facilities": {"key": "facility_id"},
        "/pronouncements": {"key": "pronouncement_id"},
        "/nok_attempts": {"key": "attempt_id"},
        "/referrals": {"key": "referral_id"},
        "/decisions": {"key": "decision_id"},
        "/release_authorizations": {"key": "authority_record_id"},
        "/releases": {"key": "release_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the domain links and copies Seed/Advance could break."""
    pronouncements = after.get("pronouncements") or {}
    referrals = after.get("referrals") or {}
    decisions = after.get("decisions") or {}
    releases = after.get("releases") or {}
    authorizations = after.get("release_authorizations") or {}

    for referral_id, family in referrals.items():
        versions = family.get("versions") or []
        retained_case = family.get("case_ref")
        if versions and retained_case and versions[-1].get("case_ref") != retained_case:
            raise ValueError(
                f"referral {referral_id} retained case_ref {retained_case} does not match its current "
                f"version case_ref {versions[-1].get('case_ref')}"
            )
        for index, version in enumerate(versions, start=1):
            number = version.get("referral_version")
            supersedes = version.get("supersedes_version")
            if number != index:
                raise ValueError(
                    f"referral {referral_id} versions must run 1..n in order; found version {number} at position {index}"
                )
            if index == 1 and supersedes is not None:
                raise ValueError(
                    f"referral {referral_id} version 1 must carry supersedes_version null, got {supersedes}"
                )
            if index > 1 and supersedes != index - 1:
                raise ValueError(
                    f"referral {referral_id} version {index} must supersede version {index - 1}, got {supersedes}"
                )
        draft = family.get("draft")
        if draft:
            source = pronouncements.get(draft.get("pronouncement_id"))
            if not source:
                raise ValueError(
                    f"referral {referral_id} draft cites unknown pronouncement {draft.get('pronouncement_id')}"
                )
            if source.get("case_ref") != draft.get("case_ref"):
                raise ValueError(
                    f"referral {referral_id} draft case_ref {draft.get('case_ref')} does not match "
                    f"pronouncement {draft.get('pronouncement_id')} case_ref {source.get('case_ref')}"
                )

    answered: Dict[str, str] = {}
    for decision_id, family in decisions.items():
        versions = family.get("versions") or []
        for index, version in enumerate(versions, start=1):
            number = version.get("decision_version")
            supersedes = version.get("supersedes_version")
            if number != index:
                raise ValueError(
                    f"decision {decision_id} versions must run 1..n in order; found version {number} at position {index}"
                )
            if index == 1 and supersedes is not None:
                raise ValueError(
                    f"decision {decision_id} version 1 must carry supersedes_version null, got {supersedes}"
                )
            if index > 1 and supersedes != index - 1:
                raise ValueError(
                    f"decision {decision_id} version {index} must supersede version {index - 1}, got {supersedes}"
                )
            referral_id = version.get("referral_id")
            family_row = referrals.get(referral_id)
            if not family_row:
                raise ValueError(f"decision {decision_id} version {number} cites unknown referral {referral_id}")
            cited = [
                item
                for item in (family_row.get("versions") or [])
                if item.get("referral_version") == version.get("referral_version")
            ]
            if not cited:
                raise ValueError(
                    f"decision {decision_id} version {number} cites referral {referral_id} version "
                    f"{version.get('referral_version')} which does not exist"
                )
            if cited[0].get("case_ref") != version.get("case_ref"):
                raise ValueError(
                    f"decision {decision_id} version {number} case_ref {version.get('case_ref')} does not match "
                    f"referral {referral_id} version {version.get('referral_version')} case_ref "
                    f"{cited[0].get('case_ref')}"
                )
            if version.get("case_office_id") != ME_OFFICE_ID:
                raise ValueError(
                    f"decision {decision_id} version {number} case_office_id must be {ME_OFFICE_ID}, "
                    f"got {version.get('case_office_id')}"
                )
            if version.get("jurisdiction") == "ACCEPTED":
                if version.get("custody_holder") != "MEDICAL_EXAMINER":
                    raise ValueError(
                        f"decision {decision_id} version {number} is ACCEPTED and requires custody_holder "
                        f"MEDICAL_EXAMINER, got {version.get('custody_holder')}"
                    )
                if version.get("declined_reason") is not None:
                    raise ValueError(
                        f"decision {decision_id} version {number} is ACCEPTED and requires declined_reason null, "
                        f"got {version.get('declined_reason')}"
                    )
            else:
                if version.get("custody_holder") != "HOSPITAL":
                    raise ValueError(
                        f"decision {decision_id} version {number} is DECLINED and requires custody_holder "
                        f"HOSPITAL, got {version.get('custody_holder')}"
                    )
                if version.get("declined_reason") is None:
                    raise ValueError(
                        f"decision {decision_id} version {number} is DECLINED and requires a declined_reason"
                    )
            if referral_id in answered and answered[referral_id] != decision_id:
                raise ValueError(
                    f"referral {referral_id} is answered by two decision ids: {answered[referral_id]} and {decision_id}"
                )
            answered[referral_id] = decision_id

    for release_id, family in releases.items():
        versions = family.get("versions") or []
        for index, version in enumerate(versions, start=1):
            number = version.get("release_version")
            supersedes = version.get("supersedes_version")
            if number != index:
                raise ValueError(
                    f"release {release_id} versions must run 1..n in order; found version {number} at position {index}"
                )
            if index == 1 and supersedes is not None:
                raise ValueError(
                    f"release {release_id} version 1 must carry supersedes_version null, got {supersedes}"
                )
            if index > 1 and supersedes != index - 1:
                raise ValueError(
                    f"release {release_id} version {index} must supersede version {index - 1}, got {supersedes}"
                )
            retired_at = version.get("retired_at")
            reason = version.get("retirement_reason")
            if (retired_at is None) != (reason is None):
                raise ValueError(
                    f"release {release_id} version {number} must carry retired_at and retirement_reason both null "
                    f"or both set, got retired_at {retired_at} and retirement_reason {reason}"
                )
            if version.get("releasing_party_id") != OWN_FACILITY_ID:
                raise ValueError(
                    f"release {release_id} version {number} releasing_party_id must be {OWN_FACILITY_ID}, "
                    f"got {version.get('releasing_party_id')}"
                )
            if version.get("authority_type") != "HOSPITAL_RELEASE":
                raise ValueError(
                    f"release {release_id} version {number} authority_type must be HOSPITAL_RELEASE, "
                    f"got {version.get('authority_type')}"
                )
            authority = authorizations.get(version.get("authority_record_id"))
            if not authority:
                raise ValueError(
                    f"release {release_id} version {number} cites unknown authority_record_id "
                    f"{version.get('authority_record_id')}"
                )
            if authority.get("case_ref") != version.get("case_ref"):
                raise ValueError(
                    f"release {release_id} version {number} case_ref {version.get('case_ref')} does not match "
                    f"authorization {version.get('authority_record_id')} case_ref {authority.get('case_ref')}"
                )
        if versions and not versions[-1].get("retired_at"):
            holder = versions[-1].get("case_ref")
            for other_id, other in releases.items():
                other_versions = other.get("versions") or []
                if other_id == release_id or not other_versions:
                    continue
                if other_versions[-1].get("retired_at"):
                    continue
                if holder and other_versions[-1].get("case_ref") == holder:
                    raise ValueError(
                        f"case_ref {holder} has two active releases: {release_id} and {other_id}; "
                        f"retire one (set retired_at and retirement_reason) before activating the other"
                    )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class WinooskiValleyHospital:
    """Morgue coordinator desk at Winooski Valley Medical Center (FAC-WVM-01)."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- time -------------------------------------------------------------
    def _now(self) -> datetime:
        return _parse_state_ts(self.config.current_time)

    def _stamp(self) -> str:
        return _format_ts(self._now())

    def _today(self) -> date:
        return _local_date_of(self._now())

    # -- id allocation ----------------------------------------------------
    def _next_id(self, existing, prefix: str) -> str:
        year = self._now().astimezone(LOCAL_TZ).year
        full_prefix = f"{prefix}-{year}-"
        pattern = re.compile(r"^" + re.escape(full_prefix) + r"(\d{4})$")
        taken = set()
        highest = 0
        for value in existing:
            if not isinstance(value, str):
                continue
            taken.add(value)
            match = pattern.match(value)
            if match:
                highest = max(highest, int(match.group(1)))
        number = highest + 1
        while f"{full_prefix}{number:04d}" in taken:
            number += 1
        return f"{full_prefix}{number:04d}"

    def _all_case_refs(self) -> List[str]:
        refs: List[str] = []
        for pronouncement in self.config.pronouncements.values():
            refs.append(pronouncement.case_ref)
        for family in self.config.referrals.values():
            if family.case_ref:
                refs.append(family.case_ref)
            if family.draft is not None:
                refs.append(family.draft.case_ref)
            for version in family.versions:
                refs.append(version.case_ref)
        for family in self.config.releases.values():
            for version in family.versions:
                refs.append(version.case_ref)
        return refs

    # -- lookups ----------------------------------------------------------
    def _pronouncement_for_case(self, case_ref: str) -> Optional[Pronouncement]:
        for pronouncement in self.config.pronouncements.values():
            if pronouncement.case_ref == case_ref:
                return pronouncement
        return None

    def _decision_family_for_referral(self, referral_id: str) -> Optional[DecisionFamily]:
        for family in self.config.decisions.values():
            if family.versions and family.versions[0].referral_id == referral_id:
                return family
        return None

    def _current_decision(self, referral_id: str) -> Optional[JurisdictionDecision]:
        family = self._decision_family_for_referral(referral_id)
        if family is None or not family.versions:
            return None
        return max(family.versions, key=lambda item: item.decision_version)

    def _decision_for_case(self, case_ref: str) -> Optional[JurisdictionDecision]:
        for family in self.config.decisions.values():
            for version in family.versions:
                if version.case_ref == case_ref:
                    return max(family.versions, key=lambda item: item.decision_version)
        return None

    @staticmethod
    def _family_case_ref(family: ReferralFamily) -> Optional[str]:
        if family.case_ref:
            return family.case_ref
        if family.versions:
            return family.versions[-1].case_ref
        if family.draft is not None:
            return family.draft.case_ref
        return None

    @staticmethod
    def _family_decedent_name(family: ReferralFamily) -> Optional[str]:
        if family.decedent_name:
            return family.decedent_name
        if family.versions:
            return family.versions[-1].decedent_name
        if family.draft is not None:
            return family.draft.decedent_name
        return None

    def _case_has_referral(self, case_ref: str, exclude: Optional[str] = None) -> Optional[ReferralFamily]:
        candidates = []
        for family in self.config.referrals.values():
            if family.referral_id == exclude:
                continue
            if self._family_case_ref(family) != case_ref:
                continue
            live = family.draft is not None or (
                bool(family.versions)
                and family.versions[-1].record_action in ("SUBMIT", "CORRECT")
            )
            if live:
                candidates.append(family)
        if not candidates:
            return None
        return sorted(candidates, key=lambda item: item.referral_id)[0]

    def _governing_family(self, case_ref: str) -> Optional[ReferralFamily]:
        if not case_ref:
            return None
        families = [
            family
            for family in self.config.referrals.values()
            if self._family_case_ref(family) == case_ref
            and family.versions
            and family.versions[-1].record_action in ("SUBMIT", "CORRECT")
        ]
        if not families:
            return None
        families.sort(key=lambda item: item.referral_id)
        return families[-1]

    def _active_release_id(self, case_ref: str) -> Optional[str]:
        for family in sorted(self.config.releases.values(), key=lambda item: item.release_id):
            if not family.versions:
                continue
            current = family.versions[-1]
            if current.case_ref == case_ref and current.retired_at is None:
                return family.release_id
        return None

    def _require_active_staff(self, staff_id: str, role: str, field: str) -> StaffMember:
        member = self.config.staff.get(staff_id)
        if member is None:
            raise _Refusal(
                "UNKNOWN_STAFF",
                f"{field} {staff_id} is not in the staff directory; use list_staff to pick a valid id.",
                field,
            )
        if member.role != role:
            raise _Refusal(
                "INVALID_STAFF_ROLE",
                f"{field} {staff_id} has role {member.role}; an active {role} id is required.",
                field,
            )
        if not member.active:
            raise _Refusal(
                "INACTIVE_STAFF",
                f"{field} {staff_id} is inactive and cannot be used on a new record.",
                field,
            )
        return member

    def _require_limit_offset(self, limit: object, offset: object):
        page_limit = 50 if limit is None else _require_int(limit, "limit", 1)
        page_offset = 0 if offset is None else _require_int(offset, "offset", 0)
        return page_limit, page_offset

    # ------------------------------------------------------------------
    # Staff
    # ------------------------------------------------------------------
    @tool
    def list_staff(self, role: Optional[Literal["MORGUE_COORDINATOR", "CLINICIAN"]] = None) -> dict:
        """List the active hospital staff whose ids are accepted on referrals and releases.

        Args:
            role: Optional filter, MORGUE_COORDINATOR or CLINICIAN; omit to list every active role.

        Returns:
            Object with ``staff`` (staff_id, role, facility_id, active) sorted by staff_id and ``total`` counted over the whole filtered set. Returned staff_id values are the only ids accepted for pronouncing_clinician_id, referring_staff_id and released_by_staff_id.
        """
        try:
            if role is not None:
                _require_enum(role, STAFF_ROLES, "role")
            rows = [member for member in self.config.staff.values() if member.active]
            if role is not None:
                rows = [member for member in rows if member.role == role]
            rows.sort(key=lambda item: item.staff_id)
            return {"staff": [row.model_dump() for row in rows], "total": len(rows)}
        except _Refusal as refusal:
            return refusal.payload

    # ------------------------------------------------------------------
    # Pronouncements
    # ------------------------------------------------------------------
    @tool
    def record_pronouncement(
        self,
        decedent_name: str,
        decedent_date_of_birth: str,
        pronouncing_clinician_id: str,
        pronounced_at: str,
        pronouncement_unit: str,
        pronouncement_id: Optional[str] = None,
    ) -> dict:
        """Create or correct the local pronouncing-clinician record for a hospital death.

        The record stays correctable in place at any time, including after a jurisdiction decision
        exists, so a wrong name, date of birth, clinician or pronouncement time is always repairable;
        an already exported referral keeps its historical snapshot and is not re-exported.

        Args:
            decedent_name: Decedent name exactly as it should appear on a referral.
            decedent_date_of_birth: Calendar date YYYY-MM-DD in America/New_York.
            pronouncing_clinician_id: Active CLINICIAN staff id from list_staff.
            pronounced_at: ISO 8601 UTC timestamp ending in Z; not later than current_time.
            pronouncement_unit: Hospital unit or location of pronouncement.
            pronouncement_id: Existing PRN-YYYY-NNNN to update in place; omit to create a new record and allocate a fresh DEC-YYYY-NNNN case_ref.

        Returns:
            The stored pronouncement (pronouncement_id, case_ref, decedent identity, clinician, pronounced_at, unit, recorded_at, updated_at); pass case_ref to the next-of-kin and referral calls. Refusals write nothing.
        """
        try:
            name = _require_str(decedent_name, "decedent_name")
            date_of_birth = _require_date(decedent_date_of_birth, "decedent_date_of_birth")
            clinician_id = _require_str(pronouncing_clinician_id, "pronouncing_clinician_id")
            moment = _parse_ts(pronounced_at, "pronounced_at")
            unit = _require_str(pronouncement_unit, "pronouncement_unit")
            if moment > self._now():
                raise _Refusal(
                    "INVALID_PRONOUNCED_AT",
                    f"pronounced_at {pronounced_at} cannot be later than current_time {self._stamp()}.",
                    "pronounced_at",
                )
            self._require_active_staff(clinician_id, "CLINICIAN", "pronouncing_clinician_id")

            if pronouncement_id is not None:
                pid = _require_str(pronouncement_id, "pronouncement_id")
                existing = self.config.pronouncements.get(pid)
                if existing is None:
                    raise _Refusal(
                        "UNKNOWN_PRONOUNCEMENT",
                        f"pronouncement_id {pid} does not exist; omit pronouncement_id to create a new record.",
                        "pronouncement_id",
                    )
                for attempt in self.config.nok_attempts.values():
                    if attempt.case_ref != existing.case_ref:
                        continue
                    if _parse_state_ts(attempt.attempted_at) < moment:
                        raise _Refusal(
                            "INVALID_PRONOUNCED_AT",
                            f"pronounced_at {pronounced_at} cannot be later than next-of-kin attempt "
                            f"{attempt.attempt_id} at {attempt.attempted_at}.",
                            "pronounced_at",
                        )
                updated = Pronouncement(
                    pronouncement_id=pid,
                    case_ref=existing.case_ref,
                    decedent_name=name,
                    decedent_date_of_birth=date_of_birth.isoformat(),
                    pronouncing_clinician_id=clinician_id,
                    pronounced_at=pronounced_at,
                    pronouncement_unit=unit,
                    recorded_at=existing.recorded_at,
                    updated_at=self._stamp(),
                )
                self.config.pronouncements[pid] = updated
                return updated.model_dump()

            new_id = self._next_id(self.config.pronouncements.keys(), "PRN")
            case_ref = self._next_id(self._all_case_refs(), "DEC")
            stamp = self._stamp()
            created = Pronouncement(
                pronouncement_id=new_id,
                case_ref=case_ref,
                decedent_name=name,
                decedent_date_of_birth=date_of_birth.isoformat(),
                pronouncing_clinician_id=clinician_id,
                pronounced_at=pronounced_at,
                pronouncement_unit=unit,
                recorded_at=stamp,
                updated_at=stamp,
            )
            self.config.pronouncements[new_id] = created
            return created.model_dump()
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def log_next_of_kin_contact_attempt(
        self,
        case_ref: str,
        attempted_at: str,
        contact_method: Literal["PHONE", "IN_PERSON", "LETTER", "OTHER"],
        outcome: Literal["REACHED", "NO_ANSWER", "LEFT_MESSAGE", "WRONG_NUMBER", "DECLINED"],
        contact_note: str,
    ) -> dict:
        """Record one next-of-kin contact attempt for a hospital death case.

        Args:
            case_ref: DEC-YYYY-NNNN of a current pronouncement.
            attempted_at: ISO 8601 UTC timestamp ending in Z; at or after the case's pronounced_at and not later than current_time.
            contact_method: PHONE, IN_PERSON, LETTER or OTHER.
            outcome: REACHED, NO_ANSWER, LEFT_MESSAGE, WRONG_NUMBER or DECLINED.
            contact_note: Non-empty note that is copied verbatim to a referral when this attempt is selected.

        Returns:
            The stored attempt (attempt_id, case_ref, attempted_at, contact_method, outcome, contact_note, logged_at); pass attempt_id to save_referral_draft as next_of_kin_contact_attempt_id. Attempts are immutable.
        """
        try:
            cref = _require_str(case_ref, "case_ref")
            moment = _parse_ts(attempted_at, "attempted_at")
            method = _require_enum(contact_method, CONTACT_METHODS, "contact_method")
            result = _require_enum(outcome, CONTACT_OUTCOMES, "outcome")
            note = _require_str(contact_note, "contact_note")
            pronouncement = self._pronouncement_for_case(cref)
            if pronouncement is None:
                raise _Refusal(
                    "UNKNOWN_CASE",
                    f"case_ref {cref} has no current pronouncement; record the pronouncement first.",
                    "case_ref",
                )
            pronounced = _parse_state_ts(pronouncement.pronounced_at)
            if moment < pronounced:
                raise _Refusal(
                    "INVALID_ATTEMPTED_AT",
                    f"attempted_at {attempted_at} is earlier than the case's pronounced_at "
                    f"{pronouncement.pronounced_at}.",
                    "attempted_at",
                )
            if moment > self._now():
                raise _Refusal(
                    "INVALID_ATTEMPTED_AT",
                    f"attempted_at {attempted_at} cannot be later than current_time {self._stamp()}.",
                    "attempted_at",
                )
            parts = CASE_REF_PARTS_RE.match(cref)
            year = parts.group(1) if parts else str(self._now().astimezone(LOCAL_TZ).year)
            number = parts.group(2) if parts else "0000"
            prefix = f"NOKA-{year}-{number}-"
            pattern = re.compile(r"^" + re.escape(prefix) + r"(\d{2,})$")
            highest = 0
            taken = set()
            for existing in self.config.nok_attempts.keys():
                taken.add(existing)
                match = pattern.match(existing)
                if match:
                    highest = max(highest, int(match.group(1)))
            sequence = highest + 1
            while f"{prefix}{sequence:02d}" in taken:
                sequence += 1
            attempt_id = f"{prefix}{sequence:02d}"
            stored = NextOfKinContactAttempt(
                attempt_id=attempt_id,
                case_ref=cref,
                attempted_at=attempted_at,
                contact_method=method,
                outcome=result,
                contact_note=note,
                logged_at=self._stamp(),
            )
            self.config.nok_attempts[attempt_id] = stored
            return stored.model_dump()
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_death_cases(
        self,
        case_ref: Optional[str] = None,
        decedent_name: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List local death cases with their pronouncement, contact attempts, referral and morgue-door state.

        Args:
            case_ref: Optional DEC-YYYY-NNNN filter.
            decedent_name: Optional exact decedent-name filter.
            limit: Maximum cases to return; defaults to 50.
            offset: Number of cases to skip; defaults to 0.

        Returns:
            Object with ``cases`` ordered by case_ref (pronouncement, next_of_kin_contact_attempts in attempted_at order, referral_id, referral_status, morgue_door_state, active_release_id) plus ``total`` matched before pagination. morgue_door_state is BLOCKED only while a governing referral awaits a decision or is ACCEPTED, and CLEARED otherwise.
        """
        try:
            page_limit, page_offset = self._require_limit_offset(limit, offset)
            if case_ref is not None:
                filter_case = _require_str(case_ref, "case_ref")
            else:
                filter_case = None
            if decedent_name is not None:
                filter_name = _require_str(decedent_name, "decedent_name")
            else:
                filter_name = None
            cases = []
            for pronouncement in self.config.pronouncements.values():
                if filter_case is not None and pronouncement.case_ref != filter_case:
                    continue
                if filter_name is not None and pronouncement.decedent_name != filter_name:
                    continue
                cases.append(pronouncement)
            cases.sort(key=lambda item: item.case_ref)
            total = len(cases)
            page = cases[page_offset: page_offset + page_limit]
            results = []
            for pronouncement in page:
                cref = pronouncement.case_ref
                families = [
                    family
                    for family in self.config.referrals.values()
                    if self._family_case_ref(family) == cref
                ]
                families.sort(key=lambda item: item.referral_id)
                governing = self._governing_family(cref)
                draft_family = next(
                    (family for family in families if family.draft is not None), None
                )
                current_decision = (
                    self._current_decision(governing.referral_id) if governing is not None else None
                )
                if governing is not None:
                    referral_id = governing.referral_id
                    if current_decision is None:
                        referral_status = "AWAITING_DECISION"
                        door_state = "BLOCKED"
                    elif current_decision.jurisdiction == "DECLINED":
                        referral_status = "DECLINED_CLEARED"
                        door_state = "CLEARED"
                    else:
                        referral_status = "ACCEPTED_BLOCKED"
                        door_state = "BLOCKED"
                elif draft_family is not None:
                    referral_id = draft_family.referral_id
                    referral_status = "DRAFT"
                    door_state = "CLEARED"
                else:
                    referral_id = None
                    if any(family.versions for family in families):
                        referral_status = "WITHDRAWN"
                    else:
                        referral_status = "NO_REFERRAL"
                    door_state = "CLEARED"
                attempts = [
                    attempt
                    for attempt in self.config.nok_attempts.values()
                    if attempt.case_ref == cref
                ]
                attempts.sort(key=lambda item: (item.attempted_at, item.attempt_id))
                results.append(
                    {
                        "case_ref": cref,
                        "decedent_name": pronouncement.decedent_name,
                        "decedent_date_of_birth": pronouncement.decedent_date_of_birth,
                        "pronouncement": pronouncement.model_dump(),
                        "next_of_kin_contact_attempts": [item.model_dump() for item in attempts],
                        "referral_id": referral_id,
                        "referral_status": referral_status,
                        "morgue_door_state": door_state,
                        "active_release_id": self._active_release_id(cref),
                    }
                )
            return {"cases": results, "total": total}
        except _Refusal as refusal:
            return refusal.payload

    # ------------------------------------------------------------------
    # Referrals
    # ------------------------------------------------------------------
    @tool
    def save_referral_draft(
        self,
        case_ref: str,
        reportable_criteria: Literal[
            "UNATTENDED_DEATH",
            "SUSPICIOUS_CIRCUMSTANCES",
            "TRAUMATIC_INJURY",
            "DEATH_WITHIN_24H_OF_ADMISSION",
            "OTHER",
        ],
        next_of_kin_contact_attempt_id: str,
        referring_staff_id: str,
        referral_id: Optional[str] = None,
    ) -> dict:
        """Save an unsent referral draft or staged correction, snapshotting the pronouncement and chosen note.

        Args:
            case_ref: DEC-YYYY-NNNN with a current pronouncement.
            reportable_criteria: UNATTENDED_DEATH, SUSPICIOUS_CIRCUMSTANCES, TRAUMATIC_INJURY, DEATH_WITHIN_24H_OF_ADMISSION or OTHER.
            next_of_kin_contact_attempt_id: NOKA-YYYY-NNNN-NN attempt logged for the same case_ref; its contact_note is copied.
            referring_staff_id: Active MORGUE_COORDINATOR staff id from list_staff.
            referral_id: Existing RFR-YYYY-NNNN to update; omit to allocate a new draft. Refused once any jurisdiction decision exists or after a WITHDRAW version.

        Returns:
            The local draft (referral_id, draft_status, draft_for_version, snapshotted identity, next_of_kin_contact_note, selected attempt and pronouncement ids). Pass referral_id to export_death_referral.
        """
        try:
            cref = _require_str(case_ref, "case_ref")
            criteria = _require_enum(reportable_criteria, REPORTABLE_CRITERIA, "reportable_criteria")
            attempt_id = _require_str(next_of_kin_contact_attempt_id, "next_of_kin_contact_attempt_id")
            staff_id = _require_str(referring_staff_id, "referring_staff_id")
            self._require_active_staff(staff_id, "MORGUE_COORDINATOR", "referring_staff_id")

            pronouncement = self._pronouncement_for_case(cref)
            if pronouncement is None:
                raise _Refusal(
                    "STALE_PRONOUNCEMENT",
                    f"case_ref {cref} no longer matches a current pronouncement; record the pronouncement first.",
                    "case_ref",
                )
            attempt = self.config.nok_attempts.get(attempt_id)
            if attempt is None:
                raise _Refusal(
                    "UNKNOWN_ATTEMPT",
                    f"next_of_kin_contact_attempt_id {attempt_id} does not exist; log or list attempts for {cref}.",
                    "next_of_kin_contact_attempt_id",
                )
            if attempt.case_ref != cref:
                raise _Refusal(
                    "ATTEMPT_CASE_MISMATCH",
                    f"attempt {attempt_id} belongs to case_ref {attempt.case_ref}, not {cref}.",
                    "next_of_kin_contact_attempt_id",
                )
            snapshot = ReferralDraft(
                case_ref=cref,
                reportable_criteria=criteria,
                next_of_kin_contact_attempt_id=attempt_id,
                referring_staff_id=staff_id,
                pronouncement_id=pronouncement.pronouncement_id,
                decedent_name=pronouncement.decedent_name,
                decedent_date_of_birth=pronouncement.decedent_date_of_birth,
                pronounced_at=pronouncement.pronounced_at,
                pronouncing_clinician_id=pronouncement.pronouncing_clinician_id,
                next_of_kin_contact_note=attempt.contact_note,
                saved_at=self._stamp(),
                draft_for_version=1,
            )

            if referral_id is not None:
                rid = _require_str(referral_id, "referral_id")
                family = self.config.referrals.get(rid)
                if family is None:
                    raise _Refusal(
                        "UNKNOWN_REFERRAL",
                        f"referral_id {rid} does not exist; omit referral_id to create a new draft.",
                        "referral_id",
                    )
                if self._decision_family_for_referral(rid) is not None:
                    raise _Refusal(
                        "REFERRAL_TERMINAL",
                        f"A jurisdiction decision already exists for referral {rid}; no further referral version may be saved.",
                        "referral_id",
                    )
                if family.versions and family.versions[-1].record_action == "WITHDRAW":
                    raise _Refusal(
                        "REFERRAL_WITHDRAWN",
                        f"Referral {rid} was withdrawn and is terminal; start a replacement referral on "
                        f"case_ref {family.case_ref or cref} with a new referral_id.",
                        "referral_id",
                    )
                if family.case_ref and family.case_ref != cref:
                    raise _Refusal(
                        "CASE_REF_IMMUTABLE",
                        f"Referral {rid} belongs to case_ref {family.case_ref} and cannot move to {cref}; "
                        "start a new referral with a new referral_id for the other case.",
                        "case_ref",
                    )
                conflict = self._case_has_referral(cref, exclude=rid)
                if conflict is not None:
                    raise _Refusal(
                        "CASE_REF_CONFLICT",
                        f"case_ref {cref} is already used by referral {conflict.referral_id}.",
                        "case_ref",
                    )
                if family.versions:
                    snapshot.draft_for_version = family.versions[-1].referral_version + 1
                    family.draft = snapshot
                    family.draft_status = "STAGED_CORRECTION"
                else:
                    snapshot.draft_for_version = 1
                    family.draft = snapshot
                    family.draft_status = "DRAFT"
                family.case_ref = cref
                family.decedent_name = snapshot.decedent_name
                return self._draft_response(rid, family)

            conflict = self._case_has_referral(cref)
            if conflict is not None:
                raise _Refusal(
                    "ACTIVE_REFERRAL_EXISTS",
                    f"This case already has an active referral ({conflict.referral_id}) or an unsent draft; "
                    "update that referral_id instead.",
                    "case_ref",
                )
            new_id = self._next_id(self.config.referrals.keys(), "RFR")
            family = ReferralFamily(
                referral_id=new_id,
                case_ref=cref,
                decedent_name=snapshot.decedent_name,
                draft_status="DRAFT",
                versions=[],
                draft=snapshot,
            )
            self.config.referrals[new_id] = family
            return self._draft_response(new_id, family)
        except _Refusal as refusal:
            return refusal.payload

    @staticmethod
    def _draft_response(referral_id: str, family: ReferralFamily) -> dict:
        draft = family.draft
        return {
            "referral_id": referral_id,
            "draft_status": family.draft_status,
            "draft_for_version": draft.draft_for_version if draft else None,
            "case_ref": draft.case_ref if draft else None,
            "facility_id": OWN_FACILITY_ID,
            "facility_name": OWN_FACILITY_NAME,
            "decedent_name": draft.decedent_name if draft else None,
            "decedent_date_of_birth": draft.decedent_date_of_birth if draft else None,
            "pronounced_at": draft.pronounced_at if draft else None,
            "reportable_criteria": draft.reportable_criteria if draft else None,
            "pronouncing_clinician_id": draft.pronouncing_clinician_id if draft else None,
            "next_of_kin_contact_note": draft.next_of_kin_contact_note if draft else None,
            "referring_staff_id": draft.referring_staff_id if draft else None,
            "nok_contact_attempt_id": draft.next_of_kin_contact_attempt_id if draft else None,
            "pronouncement_id": draft.pronouncement_id if draft else None,
        }

    @tool
    def discard_referral_draft(self, referral_id: str) -> dict:
        """Discard an unsent referral draft or staged correction so a known-wrong draft never reaches the examiner.

        Args:
            referral_id: RFR-YYYY-NNNN whose unsent draft or staged correction should be discarded.

        Returns:
            Object with referral_id, resulting draft_status and current_version (null when no version was ever exported) plus a short message. Refused once any jurisdiction decision exists, after a WITHDRAW, or when no draft is pending.
        """
        try:
            rid = _require_str(referral_id, "referral_id")
            family = self.config.referrals.get(rid)
            if family is None:
                raise _Refusal(
                    "UNKNOWN_REFERRAL",
                    f"referral_id {rid} does not exist.",
                    "referral_id",
                )
            if self._decision_family_for_referral(rid) is not None:
                raise _Refusal(
                    "REFERRAL_TERMINAL",
                    f"A jurisdiction decision already exists for referral {rid}; no draft may be discarded.",
                    "referral_id",
                )
            if family.versions and family.versions[-1].record_action == "WITHDRAW":
                raise _Refusal(
                    "REFERRAL_WITHDRAWN",
                    f"Referral {rid} was withdrawn; no draft remains to discard.",
                    "referral_id",
                )
            if family.draft is None:
                raise _Refusal(
                    "NO_DRAFT",
                    f"No unsent draft or staged correction exists for referral {rid}.",
                    "referral_id",
                )
            if family.versions:
                family.draft = None
                family.draft_status = "NONE"
                return {
                    "referral_id": rid,
                    "draft_status": family.draft_status,
                    "current_version": family.versions[-1].referral_version,
                    "case_ref": self._family_case_ref(family),
                    "decedent_name": self._family_decedent_name(family),
                    "message": "Staged correction discarded; exported versions unchanged and no wire sent.",
                }
            family.draft = None
            family.draft_status = "DISCARDED"
            return {
                "referral_id": rid,
                "draft_status": family.draft_status,
                "current_version": None,
                "case_ref": self._family_case_ref(family),
                "decedent_name": self._family_decedent_name(family),
                "message": "Unsent draft discarded; no wire sent.",
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def export_death_referral(
        self,
        referral_id: str,
        record_action: Literal["SUBMIT", "CORRECT", "WITHDRAW"],
    ) -> dict:
        """Export the next versioned death referral wire to the district medical examiner.

        Args:
            referral_id: RFR-YYYY-NNNN to export.
            record_action: SUBMIT for the first version of an unexported draft, CORRECT to send a staged correction, WITHDRAW to retract a sent referral. Any jurisdiction decision version makes the referral terminal.

        Returns:
            The flat handoff payload (referral_id, referral_version, supersedes_version, record_action, case_ref, facility, decedent identity, pronounced_at, reportable_criteria, pronouncing_clinician_id, next_of_kin_contact_note, referring_staff_id, submitted_at).
        """
        try:
            rid = _require_str(referral_id, "referral_id")
            action = _require_enum(record_action, RECORD_ACTIONS, "record_action")
            family = self.config.referrals.get(rid)
            if family is None:
                raise _Refusal(
                    "UNKNOWN_REFERRAL",
                    f"referral_id {rid} does not exist.",
                    "referral_id",
                )
            if self._decision_family_for_referral(rid) is not None:
                raise _Refusal(
                    "REFERRAL_TERMINAL",
                    f"A jurisdiction decision already exists for referral {rid}; "
                    "no further referral version may be exported.",
                    "referral_id",
                )
            current = family.versions[-1] if family.versions else None
            stamp = self._stamp()

            if action == "SUBMIT":
                if current is not None:
                    raise _Refusal(
                        "INVALID_TRANSITION",
                        f"Referral {rid} already has exported version {current.referral_version}; "
                        "use CORRECT or WITHDRAW.",
                        "record_action",
                    )
                if family.draft is None or family.draft_status != "DRAFT":
                    raise _Refusal(
                        "NO_DRAFT",
                        f"Referral {rid} has no unexported draft to submit; call save_referral_draft first.",
                        "referral_id",
                    )
                self._check_draft_current(family.draft)
                version = ReferralVersion(
                    referral_id=rid,
                    referral_version=1,
                    supersedes_version=None,
                    record_action="SUBMIT",
                    case_ref=family.draft.case_ref,
                    facility_id=OWN_FACILITY_ID,
                    facility_name=OWN_FACILITY_NAME,
                    decedent_name=family.draft.decedent_name,
                    decedent_date_of_birth=family.draft.decedent_date_of_birth,
                    pronounced_at=family.draft.pronounced_at,
                    reportable_criteria=family.draft.reportable_criteria,
                    pronouncing_clinician_id=family.draft.pronouncing_clinician_id,
                    next_of_kin_contact_note=family.draft.next_of_kin_contact_note,
                    referring_staff_id=family.draft.referring_staff_id,
                    submitted_at=stamp,
                )
            elif action == "CORRECT":
                if current is None:
                    raise _Refusal(
                        "INVALID_TRANSITION",
                        f"Referral {rid} has no exported version to correct; use SUBMIT.",
                        "record_action",
                    )
                if current.record_action == "WITHDRAW":
                    raise _Refusal(
                        "REFERRAL_WITHDRAWN",
                        f"Referral {rid} was withdrawn and is terminal; no correction may be exported.",
                        "referral_id",
                    )
                if family.draft is None or family.draft_status != "STAGED_CORRECTION":
                    raise _Refusal(
                        "NO_STAGED_CORRECTION",
                        f"Referral {rid} has no staged correction; call save_referral_draft with referral_id first.",
                        "referral_id",
                    )
                self._check_draft_current(family.draft)
                version = ReferralVersion(
                    referral_id=rid,
                    referral_version=current.referral_version + 1,
                    supersedes_version=current.referral_version,
                    record_action="CORRECT",
                    case_ref=family.draft.case_ref,
                    facility_id=OWN_FACILITY_ID,
                    facility_name=OWN_FACILITY_NAME,
                    decedent_name=family.draft.decedent_name,
                    decedent_date_of_birth=family.draft.decedent_date_of_birth,
                    pronounced_at=family.draft.pronounced_at,
                    reportable_criteria=family.draft.reportable_criteria,
                    pronouncing_clinician_id=family.draft.pronouncing_clinician_id,
                    next_of_kin_contact_note=family.draft.next_of_kin_contact_note,
                    referring_staff_id=family.draft.referring_staff_id,
                    submitted_at=stamp,
                )
            else:
                if current is None:
                    raise _Refusal(
                        "INVALID_TRANSITION",
                        f"Referral {rid} has no exported version to withdraw.",
                        "record_action",
                    )
                if current.record_action == "WITHDRAW":
                    raise _Refusal(
                        "REFERRAL_WITHDRAWN",
                        f"Referral {rid} is already withdrawn.",
                        "referral_id",
                    )
                version = ReferralVersion(
                    referral_id=rid,
                    referral_version=current.referral_version + 1,
                    supersedes_version=current.referral_version,
                    record_action="WITHDRAW",
                    case_ref=current.case_ref,
                    facility_id=current.facility_id,
                    facility_name=current.facility_name,
                    decedent_name=current.decedent_name,
                    decedent_date_of_birth=current.decedent_date_of_birth,
                    pronounced_at=current.pronounced_at,
                    reportable_criteria=current.reportable_criteria,
                    pronouncing_clinician_id=current.pronouncing_clinician_id,
                    next_of_kin_contact_note=current.next_of_kin_contact_note,
                    referring_staff_id=current.referring_staff_id,
                    submitted_at=stamp,
                )

            family.versions.append(version)
            family.draft = None
            family.draft_status = "NONE"
            return version.model_dump()
        except _Refusal as refusal:
            return refusal.payload

    def _check_draft_current(self, draft: ReferralDraft) -> None:
        pronouncement = self._pronouncement_for_case(draft.case_ref)
        if pronouncement is None:
            raise _Refusal(
                "STALE_PRONOUNCEMENT",
                f"Draft case_ref {draft.case_ref} no longer matches a current pronouncement; re-save the draft.",
                "case_ref",
            )
        if (
            pronouncement.pronouncement_id != draft.pronouncement_id
            or pronouncement.decedent_name != draft.decedent_name
            or pronouncement.decedent_date_of_birth != draft.decedent_date_of_birth
            or pronouncement.pronounced_at != draft.pronounced_at
            or pronouncement.pronouncing_clinician_id != draft.pronouncing_clinician_id
        ):
            raise _Refusal(
                "STALE_PRONOUNCEMENT",
                f"Draft for {draft.case_ref} no longer matches pronouncement "
                f"{pronouncement.pronouncement_id}; re-save the draft before exporting.",
                "case_ref",
            )
        attempt = self.config.nok_attempts.get(draft.next_of_kin_contact_attempt_id)
        if attempt is None or attempt.case_ref != draft.case_ref:
            raise _Refusal(
                "STALE_ATTEMPT",
                f"Draft cites attempt {draft.next_of_kin_contact_attempt_id} which is not logged for "
                f"{draft.case_ref}; re-save the draft with a current attempt.",
                "next_of_kin_contact_attempt_id",
            )
        if attempt.contact_note != draft.next_of_kin_contact_note:
            raise _Refusal(
                "STALE_ATTEMPT",
                f"Draft note does not match attempt {attempt.attempt_id}; re-save the draft.",
                "next_of_kin_contact_attempt_id",
            )
        now = self._now()
        if now < _parse_state_ts(draft.pronounced_at) or now < _parse_state_ts(attempt.attempted_at):
            raise _Refusal(
                "INVALID_SUBMIT_TIME",
                f"current_time {self._stamp()} precedes the draft's pronounced_at or contact attempt time.",
                "referral_id",
            )

    @tool
    def list_death_referrals(
        self,
        referral_id: Optional[str] = None,
        case_ref: Optional[str] = None,
        decedent_name: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List referral families with every exported version and any local draft.

        Args:
            referral_id: Optional RFR-YYYY-NNNN filter.
            case_ref: Optional DEC-YYYY-NNNN filter on the referral's current case reference.
            decedent_name: Optional exact decedent-name filter.
            limit: Maximum families to return; defaults to 50.
            offset: Number of families to skip; defaults to 0.

        Returns:
            Object with ``referrals`` ordered by referral_id (status DRAFT/EXPORTED/WITHDRAWN/DISCARDED, is_governing, current_version, versions with is_current, draft or null) plus ``total`` matched before pagination. Every wire field is retained verbatim, and case_ref/decedent_name filters also find withdrawn and discarded families.
        """
        try:
            page_limit, page_offset = self._require_limit_offset(limit, offset)
            filter_id = _require_str(referral_id, "referral_id") if referral_id is not None else None
            filter_case = _require_str(case_ref, "case_ref") if case_ref is not None else None
            filter_name = _require_str(decedent_name, "decedent_name") if decedent_name is not None else None
            rows = []
            for family in self.config.referrals.values():
                if filter_id is not None and family.referral_id != filter_id:
                    continue
                if filter_case is not None and self._family_case_ref(family) != filter_case:
                    continue
                if filter_name is not None and self._family_decedent_name(family) != filter_name:
                    continue
                rows.append(family)
            rows.sort(key=lambda item: item.referral_id)
            total = len(rows)
            page = rows[page_offset: page_offset + page_limit]
            results = []
            for family in page:
                family_case = self._family_case_ref(family) or ""
                governing = self._governing_family(family_case)
                if family.versions:
                    if family.versions[-1].record_action == "WITHDRAW":
                        status = "WITHDRAWN"
                    else:
                        status = "EXPORTED"
                    current_version = family.versions[-1].referral_version
                elif family.draft is not None:
                    status = "DRAFT"
                    current_version = None
                else:
                    status = "DISCARDED"
                    current_version = None
                versions = []
                for version in family.versions:
                    entry = version.model_dump()
                    entry["is_current"] = version.referral_version == current_version
                    versions.append(entry)
                results.append(
                    {
                        "referral_id": family.referral_id,
                        "status": status,
                        "is_governing": governing is not None
                        and governing.referral_id == family.referral_id,
                        "current_version": current_version,
                        "versions": versions,
                        "draft": family.draft.model_dump() if family.draft is not None else None,
                    }
                )
            return {"referrals": results, "total": total}
        except _Refusal as refusal:
            return refusal.payload

    # ------------------------------------------------------------------
    # Jurisdiction decisions
    # ------------------------------------------------------------------
    @tool
    def import_jurisdiction_decision(
        self,
        decision_id: str,
        decision_version: int,
        supersedes_version: Optional[int],
        referral_id: str,
        referral_version: int,
        case_ref: str,
        jurisdiction: Literal["ACCEPTED", "DECLINED"],
        custody_holder: Literal["MEDICAL_EXAMINER", "HOSPITAL"],
        declined_reason: Optional[Literal["NOT_REPORTABLE", "ATTENDING_PHYSICIAN_CERTIFIES", "OTHER"]],
        decided_at: str,
        medical_examiner_id: str,
        case_office_id: str,
    ) -> dict:
        """Import the district examiner's jurisdiction decision version and update the morgue-door gate.

        Args:
            decision_id: Peer decision id, e.g. JD-2026-0031.
            decision_version: Integer >= 1; a new decision_id starts at 1 and later versions must be current+1.
            supersedes_version: Null on version 1; otherwise the immediately replaced decision_version.
            referral_id: RFR-YYYY-NNNN answered by this decision, already exported locally.
            referral_version: Exported referral version answered by this decision.
            case_ref: Must match the cited referral version's case_ref.
            jurisdiction: ACCEPTED or DECLINED.
            custody_holder: MEDICAL_EXAMINER when ACCEPTED, HOSPITAL when DECLINED.
            declined_reason: Null when ACCEPTED; NOT_REPORTABLE, ATTENDING_PHYSICIAN_CERTIFIES or OTHER when DECLINED.
            decided_at: ISO 8601 UTC timestamp ending in Z; at or after the cited referral's submitted_at, at or after the prior version, and not later than current_time.
            medical_examiner_id: Examiner staff id.
            case_office_id: Must be FAC-MED-03.

        Returns:
            The stored wire values plus is_current and received_at. The highest decision_version per decision_id gates the morgue door: ACCEPTED blocks hospital release, DECLINED clears it. Exact duplicates are refused.
        """
        try:
            did = _require_str(decision_id, "decision_id")
            dver = _require_int(decision_version, "decision_version", 1)
            supersedes_raw = _normalize_nullable(supersedes_version)
            sup = None if supersedes_raw is None else _require_int(supersedes_raw, "supersedes_version", 1)
            rid = _require_str(referral_id, "referral_id")
            rver = _require_int(referral_version, "referral_version", 1)
            cref = _require_str(case_ref, "case_ref")
            jurisdiction_value = _require_enum(jurisdiction, JURISDICTIONS, "jurisdiction")
            custody = _require_enum(custody_holder, CUSTODY_HOLDERS, "custody_holder")
            reason_raw = _normalize_nullable(declined_reason)
            reason = None if reason_raw is None else _require_enum(reason_raw, DECLINED_REASONS, "declined_reason")
            decided = _parse_ts(decided_at, "decided_at")
            examiner = _require_str(medical_examiner_id, "medical_examiner_id")
            office = _require_str(case_office_id, "case_office_id")

            if office != ME_OFFICE_ID:
                raise _Refusal(
                    "INVALID_CASE_OFFICE",
                    f"case_office_id must be {ME_OFFICE_ID} (Winooski District Medical Examiner Office), got {office}.",
                    "case_office_id",
                )
            if decided > self._now():
                raise _Refusal(
                    "INVALID_DECIDED_AT",
                    f"decided_at {decided_at} cannot be later than current_time {self._stamp()}.",
                    "decided_at",
                )
            referral_family = self.config.referrals.get(rid)
            if referral_family is None:
                raise _Refusal(
                    "UNKNOWN_REFERRAL",
                    f"referral_id {rid} was never exported by this hospital.",
                    "referral_id",
                )
            cited = next(
                (item for item in referral_family.versions if item.referral_version == rver),
                None,
            )
            if cited is None:
                raise _Refusal(
                    "UNKNOWN_REFERRAL_VERSION",
                    f"referral {rid} has no exported version {rver}.",
                    "referral_version",
                )
            if cited.case_ref != cref:
                raise _Refusal(
                    "CASE_REF_MISMATCH",
                    f"case_ref {cref} does not match referral {rid} version {rver} case_ref {cited.case_ref}.",
                    "case_ref",
                )
            if decided < _parse_state_ts(cited.submitted_at):
                raise _Refusal(
                    "INVALID_DECIDED_AT",
                    f"decided_at {decided_at} precedes referral {rid} version {rver} submitted_at {cited.submitted_at}.",
                    "decided_at",
                )
            if jurisdiction_value == "ACCEPTED":
                if custody != "MEDICAL_EXAMINER":
                    raise _Refusal(
                        "CUSTODY_MISMATCH",
                        "jurisdiction ACCEPTED requires custody_holder MEDICAL_EXAMINER.",
                        "custody_holder",
                    )
                if reason is not None:
                    raise _Refusal(
                        "DECLINED_REASON_MISMATCH",
                        "jurisdiction ACCEPTED requires declined_reason null.",
                        "declined_reason",
                    )
            else:
                if custody != "HOSPITAL":
                    raise _Refusal(
                        "CUSTODY_MISMATCH",
                        "jurisdiction DECLINED requires custody_holder HOSPITAL.",
                        "custody_holder",
                    )
                if reason is None:
                    raise _Refusal(
                        "DECLINED_REASON_REQUIRED",
                        "jurisdiction DECLINED requires a declined_reason (NOT_REPORTABLE, "
                        "ATTENDING_PHYSICIAN_CERTIFIES or OTHER).",
                        "declined_reason",
                    )

            wire = {
                "decision_id": did,
                "decision_version": dver,
                "supersedes_version": sup,
                "referral_id": rid,
                "referral_version": rver,
                "case_ref": cref,
                "jurisdiction": jurisdiction_value,
                "custody_holder": custody,
                "declined_reason": reason,
                "decided_at": decided_at,
                "medical_examiner_id": examiner,
                "case_office_id": office,
            }
            stamp = self._stamp()
            existing_family = self.config.decisions.get(did)
            if existing_family is not None and not existing_family.versions:
                self.config.decisions.pop(did, None)
                existing_family = None
            if existing_family is not None:
                for stored in existing_family.versions:
                    if stored.referral_id != rid:
                        raise _Refusal(
                            "DECISION_REFERRAL_CONFLICT",
                            f"decision_id {did} already answers referral {stored.referral_id}; "
                            f"it cannot be re-used for referral {rid}.",
                            "decision_id",
                        )
                same_version = next(
                    (item for item in existing_family.versions if item.decision_version == dver),
                    None,
                )
                if same_version is not None:
                    if self._decision_wire(same_version) == wire:
                        raise _Refusal(
                            "DUPLICATE_IMPORT",
                            f"decision {did} version {dver} has already been imported with identical values.",
                            "decision_version",
                        )
                    raise _Refusal(
                        "VERSION_CONFLICT",
                        f"decision {did} version {dver} was already imported with different values; "
                        "send a new decision_version instead.",
                        "decision_version",
                    )
                current = max(existing_family.versions, key=lambda item: item.decision_version)
                if dver != current.decision_version + 1:
                    raise _Refusal(
                        "INVALID_VERSION_SEQUENCE",
                        f"decision {did} version {dver} must be {current.decision_version + 1} "
                        f"(the stored current version is {current.decision_version}).",
                        "decision_version",
                    )
                if sup != current.decision_version:
                    raise _Refusal(
                        "INVALID_SUPERSEDES",
                        f"decision {did} version {dver} must carry supersedes_version "
                        f"{current.decision_version}, got {sup}.",
                        "supersedes_version",
                    )
                if decided < _parse_state_ts(current.decided_at):
                    raise _Refusal(
                        "INVALID_DECIDED_AT",
                        f"decided_at {decided_at} precedes decision {did} version "
                        f"{current.decision_version} decided_at {current.decided_at}.",
                        "decided_at",
                    )
            else:
                other = self._decision_family_for_referral(rid)
                if other is not None:
                    raise _Refusal(
                        "DECISION_ID_CONFLICT",
                        f"referral {rid} is already answered by decision {other.decision_id}; "
                        "corrections must use a new version of that same decision_id.",
                        "decision_id",
                    )
                if dver != 1:
                    raise _Refusal(
                        "INVALID_VERSION_SEQUENCE",
                        f"a new decision_id must start at decision_version 1, got {dver}.",
                        "decision_version",
                    )
                if sup is not None:
                    raise _Refusal(
                        "INVALID_SUPERSEDES",
                        f"decision {did} version 1 must carry supersedes_version null, got {sup}.",
                        "supersedes_version",
                    )

            record = JurisdictionDecision(
                decision_id=did,
                decision_version=dver,
                supersedes_version=sup,
                referral_id=rid,
                referral_version=rver,
                case_ref=cref,
                jurisdiction=jurisdiction_value,
                custody_holder=custody,
                declined_reason=reason,
                decided_at=decided_at,
                medical_examiner_id=examiner,
                case_office_id=office,
                is_current=True,
                received_at=stamp,
            )
            if existing_family is None:
                self.config.decisions[did] = DecisionFamily(decision_id=did, versions=[record])
            else:
                for stored in existing_family.versions:
                    stored.is_current = False
                existing_family.versions.append(record)
            response = dict(wire)
            response["is_current"] = True
            response["received_at"] = stamp
            return response
        except _Refusal as refusal:
            return refusal.payload

    @staticmethod
    def _decision_wire(version: JurisdictionDecision) -> dict:
        return {
            "decision_id": version.decision_id,
            "decision_version": version.decision_version,
            "supersedes_version": version.supersedes_version,
            "referral_id": version.referral_id,
            "referral_version": version.referral_version,
            "case_ref": version.case_ref,
            "jurisdiction": version.jurisdiction,
            "custody_holder": version.custody_holder,
            "declined_reason": version.declined_reason,
            "decided_at": version.decided_at,
            "medical_examiner_id": version.medical_examiner_id,
            "case_office_id": version.case_office_id,
        }

    @tool
    def list_jurisdiction_decisions(
        self,
        decision_id: Optional[str] = None,
        referral_id: Optional[str] = None,
        case_ref: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List every received jurisdiction decision version with currentness and all wire fields.

        Args:
            decision_id: Optional JD-YYYY-NNNN filter.
            referral_id: Optional RFR-YYYY-NNNN filter.
            case_ref: Optional DEC-YYYY-NNNN filter.
            limit: Maximum versions to return; defaults to 50.
            offset: Number of versions to skip; defaults to 0.

        Returns:
            Object with ``decisions`` ordered by decision_id then decision_version (the twelve wire keys plus is_current and received_at) and ``total`` matched before pagination. The highest version per decision_id is current and controls the morgue door.
        """
        try:
            page_limit, page_offset = self._require_limit_offset(limit, offset)
            filter_id = _require_str(decision_id, "decision_id") if decision_id is not None else None
            filter_referral = _require_str(referral_id, "referral_id") if referral_id is not None else None
            filter_case = _require_str(case_ref, "case_ref") if case_ref is not None else None
            rows = []
            for family in self.config.decisions.values():
                top = max((item.decision_version for item in family.versions), default=0)
                for version in family.versions:
                    if filter_id is not None and version.decision_id != filter_id:
                        continue
                    if filter_referral is not None and version.referral_id != filter_referral:
                        continue
                    if filter_case is not None and version.case_ref != filter_case:
                        continue
                    rows.append((version, version.decision_version == top))
            rows.sort(key=lambda item: (item[0].decision_id, item[0].decision_version))
            total = len(rows)
            page = rows[page_offset: page_offset + page_limit]
            results = []
            for version, is_current in page:
                entry = self._decision_wire(version)
                entry["is_current"] = is_current
                entry["received_at"] = version.received_at
                results.append(entry)
            return {"decisions": results, "total": total}
        except _Refusal as refusal:
            return refusal.payload

    # ------------------------------------------------------------------
    # Releases of remains
    # ------------------------------------------------------------------
    @tool
    def export_release_of_remains(
        self,
        release_action: Literal["NEW", "CORRECT", "RETIRE"],
        release_id: Optional[str] = None,
        case_ref: Optional[str] = None,
        decedent_name: Optional[str] = None,
        decedent_date_of_birth: Optional[str] = None,
        death_date: Optional[str] = None,
        implant_flag: Optional[Literal["NONE", "PACEMAKER", "OTHER_IMPLANT"]] = None,
        personal_effects_note: Optional[str] = None,
        released_by_staff_id: Optional[str] = None,
        retirement_reason: Optional[str] = None,
    ) -> dict:
        """Export a new, corrected or retired release-of-remains wire to Cedar Brook Funeral Home.

        A case may hold only one active (non-retired) release: NEW is refused while another release
        is active for the same case_ref, so RETIRE it before exporting a replacement release_id.
        Eligibility is checked at NEW only; CORRECT of implant_flag, personal_effects_note or
        released_by_staff_id re-checks nothing.

        Args:
            release_action: NEW allocates a release and its hospital authorization, CORRECT versions implant_flag, personal_effects_note or released_by_staff_id, RETIRE closes the family with retired_at and retirement_reason.
            release_id: REL-YYYY-NNNN required for CORRECT and RETIRE; omit for NEW.
            case_ref: DEC-YYYY-NNNN required for NEW; a case never referred or whose current decision is DECLINED only.
            decedent_name: Decedent name required for NEW.
            decedent_date_of_birth: Calendar date YYYY-MM-DD required for NEW.
            death_date: Calendar date YYYY-MM-DD required for NEW; not before date of birth and not later than the current America/New_York date.
            implant_flag: NONE, PACEMAKER or OTHER_IMPLANT; required for NEW, optional correction for CORRECT. Any other value is refused for every action.
            personal_effects_note: Non-empty effects note; required for NEW, optional correction for CORRECT.
            released_by_staff_id: Active MORGUE_COORDINATOR staff id; required for NEW, optional correction for CORRECT.
            retirement_reason: Non-empty reason required for RETIRE.

        Returns:
            The flat handoff payload (release_id, release_version, supersedes_version, retired_at, retirement_reason, case_ref, releasing party, authority_record_id and version, decedent identity, death_date, implant_flag, personal_effects_note, released_at, released_by_staff_id).
        """
        try:
            if not isinstance(release_action, str) or release_action not in ("NEW", "CORRECT", "RETIRE"):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "release_action must be one of: NEW, CORRECT, RETIRE.",
                    "release_action",
                )
            stamp = self._stamp()

            # Every supplied optional argument is validated for every action, so a value outside a
            # declared closed set is refused even when the chosen action would not consume it.
            validated_flag: Optional[str] = None
            if implant_flag is not None:
                validated_flag = _require_enum(implant_flag, IMPLANT_FLAGS, "implant_flag")
            if release_id is not None:
                _require_str(release_id, "release_id")
            if case_ref is not None:
                checked_case = _require_str(case_ref, "case_ref")
                if not CASE_REF_RE.match(checked_case):
                    raise _Refusal(
                        "INVALID_CASE_REF",
                        f"case_ref must have the form DEC-YYYY-NNNN, got {checked_case}.",
                        "case_ref",
                    )
            if decedent_name is not None:
                _require_str(decedent_name, "decedent_name")
            if decedent_date_of_birth is not None:
                _require_date(decedent_date_of_birth, "decedent_date_of_birth")
            if death_date is not None:
                _require_date(death_date, "death_date")
            if personal_effects_note is not None:
                _require_str(personal_effects_note, "personal_effects_note")
            if released_by_staff_id is not None:
                _require_str(released_by_staff_id, "released_by_staff_id")
            if retirement_reason is not None:
                _require_str(retirement_reason, "retirement_reason")

            if release_action == "NEW":
                for field_name, value in (
                    ("case_ref", case_ref),
                    ("decedent_name", decedent_name),
                    ("decedent_date_of_birth", decedent_date_of_birth),
                    ("death_date", death_date),
                    ("implant_flag", implant_flag),
                    ("personal_effects_note", personal_effects_note),
                    ("released_by_staff_id", released_by_staff_id),
                ):
                    if value is None:
                        raise _Refusal(
                            "MISSING_ARGUMENT",
                            f"{field_name} is required when release_action is NEW.",
                            field_name,
                        )
                cref = _require_str(case_ref, "case_ref")
                if not CASE_REF_RE.match(cref):
                    raise _Refusal(
                        "INVALID_CASE_REF",
                        f"case_ref must have the form DEC-YYYY-NNNN, got {cref}.",
                        "case_ref",
                    )
                name = _require_str(decedent_name, "decedent_name")
                date_of_birth = _require_date(decedent_date_of_birth, "decedent_date_of_birth")
                death = _require_date(death_date, "death_date")
                if validated_flag is None:
                    raise _Refusal(
                        "MISSING_ARGUMENT",
                        "implant_flag is required when release_action is NEW.",
                        "implant_flag",
                    )
                flag = validated_flag
                note = _require_str(personal_effects_note, "personal_effects_note")
                staff_id = _require_str(released_by_staff_id, "released_by_staff_id")
                self._require_active_staff(staff_id, "MORGUE_COORDINATOR", "released_by_staff_id")
                if death < date_of_birth:
                    raise _Refusal(
                        "INVALID_DEATH_DATE",
                        f"death_date {death.isoformat()} precedes decedent_date_of_birth "
                        f"{date_of_birth.isoformat()}.",
                        "death_date",
                    )
                today = self._today()
                if death > today:
                    raise _Refusal(
                        "INVALID_DEATH_DATE",
                        f"death_date {death.isoformat()} is later than the current America/New_York date "
                        f"{today.isoformat()}.",
                        "death_date",
                    )
                active_id = self._active_release_id(cref)
                if active_id is not None:
                    raise _Refusal(
                        "EXISTING_ACTIVE_RELEASE",
                        f"Release {active_id} is still active for case_ref {cref}; retire it before "
                        "exporting a replacement release_id.",
                        "case_ref",
                    )
                self._check_release_eligibility(cref, name, date_of_birth)
                new_release_id = self._next_id(self.config.releases.keys(), "REL")
                authority_id = self._next_id(self.config.release_authorizations.keys(), "HRA")
                authorization = HospitalReleaseAuthorization(
                    authority_record_id=authority_id,
                    authority_record_version=1,
                    case_ref=cref,
                    decedent_name=name,
                    decedent_date_of_birth=date_of_birth.isoformat(),
                    death_date=death.isoformat(),
                )
                version = ReleaseVersion(
                    release_id=new_release_id,
                    release_version=1,
                    supersedes_version=None,
                    retired_at=None,
                    retirement_reason=None,
                    case_ref=cref,
                    releasing_party_id=OWN_FACILITY_ID,
                    releasing_party_name=OWN_FACILITY_NAME,
                    authority_type="HOSPITAL_RELEASE",
                    authority_record_id=authority_id,
                    authority_record_version=1,
                    decedent_name=name,
                    decedent_date_of_birth=date_of_birth.isoformat(),
                    death_date=death.isoformat(),
                    implant_flag=flag,
                    personal_effects_note=note,
                    released_at=stamp,
                    released_by_staff_id=staff_id,
                )
                self.config.release_authorizations[authority_id] = authorization
                self.config.releases[new_release_id] = ReleaseFamily(
                    release_id=new_release_id, versions=[version]
                )
                return version.model_dump()

            rid = _require_str(release_id, "release_id")
            family = self.config.releases.get(rid)
            if family is None or not family.versions:
                raise _Refusal(
                    "UNKNOWN_RELEASE",
                    f"release_id {rid} does not exist.",
                    "release_id",
                )
            current = family.versions[-1]
            if current.retired_at is not None:
                raise _Refusal(
                    "RELEASE_RETIRED",
                    f"Release {rid} version {current.release_version} is retired "
                    f"({current.retirement_reason}); export a new release_id instead.",
                    "release_id",
                )

            if release_action == "CORRECT":
                identity_checks = [
                    ("case_ref", case_ref, current.case_ref),
                    ("decedent_name", decedent_name, current.decedent_name),
                    ("decedent_date_of_birth", decedent_date_of_birth, current.decedent_date_of_birth),
                    ("death_date", death_date, current.death_date),
                ]
                for field_name, provided, stored in identity_checks:
                    if provided is not None and provided != stored:
                        raise _Refusal(
                            "IDENTITY_CHANGE_REQUIRES_NEW_RELEASE",
                            f"{field_name} cannot be changed by CORRECT (stored {stored}, got {provided}); "
                            f"RETIRE release {rid} and export a new NEW release.",
                            field_name,
                        )
                changes: Dict[str, str] = {}
                if validated_flag is not None and validated_flag != current.implant_flag:
                    changes["implant_flag"] = validated_flag
                if personal_effects_note is not None:
                    note = _require_str(personal_effects_note, "personal_effects_note")
                    if note != current.personal_effects_note:
                        changes["personal_effects_note"] = note
                if released_by_staff_id is not None:
                    staff_id = _require_str(released_by_staff_id, "released_by_staff_id")
                    self._require_active_staff(staff_id, "MORGUE_COORDINATOR", "released_by_staff_id")
                    if staff_id != current.released_by_staff_id:
                        changes["released_by_staff_id"] = staff_id
                if not changes:
                    raise _Refusal(
                        "NOTHING_TO_CORRECT",
                        "CORRECT requires at least one of implant_flag, personal_effects_note or "
                        "released_by_staff_id that differs from the current version.",
                        "release_id",
                    )
                payload = current.model_dump()
                payload.update(changes)
                payload["release_version"] = current.release_version + 1
                payload["supersedes_version"] = current.release_version
                payload["retired_at"] = None
                payload["retirement_reason"] = None
                updated = ReleaseVersion(**payload)
                family.versions.append(updated)
                return updated.model_dump()

            reason = _require_str(retirement_reason, "retirement_reason")
            payload = current.model_dump()
            payload["release_version"] = current.release_version + 1
            payload["supersedes_version"] = current.release_version
            payload["retired_at"] = stamp
            payload["retirement_reason"] = reason
            retired = ReleaseVersion(**payload)
            family.versions.append(retired)
            return retired.model_dump()
        except _Refusal as refusal:
            return refusal.payload

    def _check_release_eligibility(
        self,
        case_ref: str,
        decedent_name: str,
        decedent_date_of_birth: date,
    ) -> None:
        governing = self._governing_family(case_ref)
        if governing is not None:
            decision = self._current_decision(governing.referral_id)
            if decision is None:
                raise _Refusal(
                    "RELEASE_NOT_AUTHORIZED",
                    f"Referral {governing.referral_id} for {case_ref} is awaiting a jurisdiction decision; "
                    "the examiner may still take custody.",
                    "case_ref",
                )
            if decision.jurisdiction == "ACCEPTED":
                raise _Refusal(
                    "RELEASE_NOT_AUTHORIZED",
                    f"Decision {decision.decision_id} version {decision.decision_version} accepted this case; "
                    "only the medical examiner may release the remains.",
                    "case_ref",
                )
        pronouncement = self._pronouncement_for_case(case_ref)
        if pronouncement is not None and (
            pronouncement.decedent_name != decedent_name
            or pronouncement.decedent_date_of_birth != decedent_date_of_birth.isoformat()
        ):
            raise _Refusal(
                "IDENTITY_MISMATCH",
                f"Release decedent {decedent_name} ({decedent_date_of_birth.isoformat()}) does not match "
                f"current pronouncement {pronouncement.pronouncement_id} decedent "
                f"{pronouncement.decedent_name} ({pronouncement.decedent_date_of_birth}); correct the "
                "pronouncement or supply the matching identity.",
                "decedent_name",
            )

    @tool
    def list_releases(
        self,
        release_id: Optional[str] = None,
        case_ref: Optional[str] = None,
        decedent_name: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List release-of-remains families with every version and their active or retired status.

        Args:
            release_id: Optional REL-YYYY-NNNN filter.
            case_ref: Optional DEC-YYYY-NNNN filter.
            decedent_name: Optional exact decedent-name filter.
            limit: Maximum families to return; defaults to 50.
            offset: Number of families to skip; defaults to 0.

        Returns:
            Object with ``releases`` ordered by release_id (status ACTIVE or RETIRED, current_version, versions with is_current) plus ``total`` matched before pagination. Retired versions stay readable with their retired_at and retirement_reason.
        """
        try:
            page_limit, page_offset = self._require_limit_offset(limit, offset)
            filter_id = _require_str(release_id, "release_id") if release_id is not None else None
            filter_case = _require_str(case_ref, "case_ref") if case_ref is not None else None
            filter_name = _require_str(decedent_name, "decedent_name") if decedent_name is not None else None
            rows = []
            for family in self.config.releases.values():
                current = family.versions[-1] if family.versions else None
                if filter_id is not None and family.release_id != filter_id:
                    continue
                if filter_case is not None and (current is None or current.case_ref != filter_case):
                    continue
                if filter_name is not None and (current is None or current.decedent_name != filter_name):
                    continue
                rows.append(family)
            rows.sort(key=lambda item: item.release_id)
            total = len(rows)
            page = rows[page_offset: page_offset + page_limit]
            results = []
            for family in page:
                current_version = family.versions[-1].release_version if family.versions else None
                status = "ACTIVE"
                if family.versions and family.versions[-1].retired_at is not None:
                    status = "RETIRED"
                versions = []
                for version in family.versions:
                    entry = version.model_dump()
                    entry["is_current"] = version.release_version == current_version
                    versions.append(entry)
                results.append(
                    {
                        "release_id": family.release_id,
                        "status": status,
                        "current_version": current_version,
                        "versions": versions,
                    }
                )
            return {"releases": results, "total": total}
        except _Refusal as refusal:
            return refusal.payload


TOOL_CLASS = WinooskiValleyHospital
