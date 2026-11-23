"""Green Mountain Crematory (FAC-CRM-02) operator console.

Crematory-side member of the Winooski Valley decedent-care chain: imports Cedar Brook
Funeral Home's versioned cremation authorizations, admits remains against the paper
permit and metal-tag identity check, gates and records retort runs, and exports
versioned completions to the funeral home plus cremation-record filings to the county
registrar.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

LOCAL_TZ = ZoneInfo("America/New_York")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

RecordAction = Literal["SUBMIT", "CORRECT", "WITHDRAW"]
ImplantFlag = Literal["NONE", "PACEMAKER", "OTHER_IMPLANT"]
ContainerType = Literal["COMBUSTIBLE_CONTAINER", "ALTERNATE_CONTAINER"]
AgentRelationship = Literal["SPOUSE", "CHILD", "PARENT", "SIBLING", "OTHER"]
RetortCode = Literal["CR-01", "CR-02"]
IdVerificationMethod = Literal["TWO_PERSON_ID_CHECK", "WITNESSED_METAL_TAG"]
CremainsDisposition = Literal["RELEASED_TO_FUNERAL_HOME", "HELD_AT_CREMETORY"]
AdmissionStatus = Literal["OPEN", "COMPLETED", "VOIDED"]
VerificationStatus = Literal["ACTIVE", "SUPERSEDED", "VOIDED"]

_RECORD_ACTIONS = ("SUBMIT", "CORRECT", "WITHDRAW")
_IMPLANT_FLAGS = ("NONE", "PACEMAKER", "OTHER_IMPLANT")
_CONTAINER_TYPES = ("COMBUSTIBLE_CONTAINER", "ALTERNATE_CONTAINER")
_AGENT_RELATIONSHIPS = ("SPOUSE", "CHILD", "PARENT", "SIBLING", "OTHER")
_RETORT_IDS = ("CR-01", "CR-02")
_ID_METHODS = ("TWO_PERSON_ID_CHECK", "WITNESSED_METAL_TAG")
_DISPOSITIONS = ("RELEASED_TO_FUNERAL_HOME", "HELD_AT_CREMETORY")
_ADMISSION_STATUSES = ("OPEN", "COMPLETED", "VOIDED")


class _Refusal(Exception):
    """Controlled refusal carrying the native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> dict:
        error: Dict[str, str] = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"success": False, "error": error}


# --------------------------------------------------------------------------- #
# input validation / timestamp helpers
# --------------------------------------------------------------------------- #
def _req_str(value, field: str, allow_blank: bool = False) -> str:
    if not isinstance(value, str):
        raise _Refusal(
            "invalid_argument",
            f"{field} must be a string; received {type(value).__name__}.",
            field,
        )
    if not allow_blank and value.strip() == "":
        raise _Refusal("invalid_argument", f"{field} must be a non-empty string.", field)
    return value


def _req_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal(
            "invalid_argument",
            f"{field} must be an integer; received {type(value).__name__}.",
            field,
        )
    if minimum is not None and value < minimum:
        raise _Refusal(
            "invalid_argument",
            f"{field} must be an integer >= {minimum}; received {value}.",
            field,
        )
    return value


def _req_enum(value, allowed, field: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise _Refusal(
            "invalid_argument",
            f"{field} must be one of {', '.join(allowed)}; received {value!r}.",
            field,
        )
    return value


def _parse_ts(value, field: str) -> datetime:
    if not isinstance(value, str) or value.strip() == "":
        raise _Refusal(
            "invalid_timestamp",
            f"{field} must be an ISO 8601 UTC timestamp string ending in Z.",
            field,
        )
    text = value
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            "invalid_timestamp",
            f"{field} '{value}' is not an ISO 8601 timestamp.",
            field,
        )
    if parsed.tzinfo is None or parsed.utcoffset() != timedelta(0):
        raise _Refusal(
            "invalid_timestamp",
            f"{field} '{value}' must be a UTC timestamp ending in Z.",
            field,
        )
    return parsed.astimezone(timezone.utc)


def _fmt_ts(moment: datetime) -> str:
    utc = moment.astimezone(timezone.utc)
    if utc.microsecond:
        return utc.isoformat().replace("+00:00", "Z")
    return utc.strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_date(value, field: str) -> date:
    if not isinstance(value, str):
        raise _Refusal(
            "invalid_date",
            f"{field} must be a calendar date string in YYYY-MM-DD format.",
            field,
        )
    if not DATE_RE.match(value):
        raise _Refusal(
            "invalid_date",
            f"{field} '{value}' must be a calendar date in YYYY-MM-DD format.",
            field,
        )
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise _Refusal(
            "invalid_date",
            f"{field} '{value}' is not a real calendar date ({exc}).",
            field,
        )


def _normalize_date(value, field: str) -> str:
    return _parse_date(value, field).isoformat()


def _local_date(moment: datetime) -> date:
    return moment.astimezone(LOCAL_TZ).date()


# --------------------------------------------------------------------------- #
# entities
# --------------------------------------------------------------------------- #
class ReceivedCremationAuthorization(BaseModel):
    """One stored version of Cedar Brook's cremation-authorization wire."""

    authorization_id: str = Field(
        default="", description="Cedar Brook business id, e.g. CA-2026-0074; preserved verbatim."
    )
    authorization_version: int = Field(
        default=1, ge=1, description="Integer >= 1; the highest version for the id is current."
    )
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Version replaced by this version; null only on version 1."
    )
    record_action: RecordAction = Field(
        default="SUBMIT", description="SUBMIT, CORRECT or WITHDRAW."
    )
    case_ref: str = Field(default="", description="DEC-YYYY-NNNN case reference; preserved verbatim.")
    permit_id: str = Field(default="", description="Registrar permit id cited by the authorization.")
    permit_version: int = Field(default=1, ge=1, description="Integer >= 1; cited permit version.")
    permit_number: str = Field(
        default="", description="Paper permit number that must match the physical permit."
    )
    valid_through: str = Field(
        default="",
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="America/New_York calendar date YYYY-MM-DD; a run starting later is outside authority.",
    )
    decedent_name: str = Field(default="", description="Decedent name as received.")
    decedent_date_of_birth: str = Field(
        default="", pattern=r"^\d{4}-\d{2}-\d{2}$", description="Calendar date YYYY-MM-DD."
    )
    implant_flag: ImplantFlag = Field(
        default="NONE", description="NONE, PACEMAKER or OTHER_IMPLANT."
    )
    container_type: ContainerType = Field(
        default="COMBUSTIBLE_CONTAINER",
        description="COMBUSTIBLE_CONTAINER or ALTERNATE_CONTAINER.",
    )
    authorizing_agent_ref: str = Field(
        default="", description="Funeral-home authorizing-agent reference, e.g. NOK-2026-0146."
    )
    authorizing_agent_relationship: AgentRelationship = Field(
        default="OTHER", description="SPOUSE, CHILD, PARENT, SIBLING or OTHER."
    )
    requested_cremation_date: str = Field(
        default="",
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="America/New_York calendar date YYYY-MM-DD; stored, not a blocking schedule.",
    )
    authorized_by_staff_id: str = Field(default="", description="Cedar Brook staff id that authorized.")
    submitted_at: str = Field(default="", description="ISO 8601 UTC timestamp ending in Z.")


class RemainsAdmission(BaseModel):
    """Local custody and admission record for one delivered decedent."""

    admission_id: str = Field(default="", description="Local id ADM-YYYY-NNNN.")
    authorization_id: str = Field(default="", description="Received authorization relied on.")
    authorization_version: int = Field(
        default=1, ge=1, description="Authorization version relied on at receipt."
    )
    case_ref: str = Field(default="", description="Case reference copied from the authorization.")
    decedent_name: str = Field(default="", description="Decedent name copied from the authorization.")
    received_at: str = Field(default="", description="ISO 8601 UTC timestamp ending in Z.")
    delivered_by_name: str = Field(
        default="", description="Name and organization of the person delivering the remains."
    )
    received_by_staff_id: str = Field(default="", description="Crematory staff id taking custody.")
    paper_permit_number: str = Field(
        default="", description="Permit number observed on the physical paper permit."
    )
    permit_match_verified_at: str = Field(
        default="", description="ISO 8601 UTC timestamp ending in Z; equals received_at."
    )
    permit_match_verified_by_staff_id: str = Field(
        default="", description="Crematory staff id that verified the paper permit number."
    )
    observed_container_type: ContainerType = Field(
        default="COMBUSTIBLE_CONTAINER",
        description="Container type observed on the delivered cremation container.",
    )
    container_label_text: str = Field(
        default="", description="Exterior identification label text observed on the container."
    )
    death_date_on_permit: str = Field(
        default="",
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="America/New_York calendar date observed on the paper permit.",
    )
    holding_location: str = Field(default="", description="Local refrigeration/holding location label.")
    status: AdmissionStatus = Field(
        default="OPEN", description="OPEN, COMPLETED or VOIDED."
    )
    voided_at: Optional[str] = Field(
        default=None, description="ISO 8601 UTC timestamp; non-null only when status VOIDED."
    )
    void_reason: Optional[str] = Field(
        default=None, description="Reason the admission was voided; non-null only when VOIDED."
    )
    implant_cleared_at: Optional[str] = Field(
        default=None, description="ISO 8601 UTC timestamp of implant clearance or null."
    )
    implant_cleared_by_staff_id: Optional[str] = Field(
        default=None, description="Crematory staff id documenting implant clearance or null."
    )
    implant_clearance_note: Optional[str] = Field(
        default=None, description="Removal/clearance note or null."
    )


class IdentityVerification(BaseModel):
    """Versioned local evidence of the metal-tag identity check."""

    verification_id: str = Field(default="", description="Local id IDV-YYYY-NNNN.")
    admission_id: str = Field(default="", description="RemainsAdmission this verification belongs to.")
    verification_version: int = Field(
        default=1, ge=1, description="Integer >= 1; highest version is current for the admission."
    )
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Previous verification version or null on version 1."
    )
    status: VerificationStatus = Field(
        default="ACTIVE", description="ACTIVE, SUPERSEDED or VOIDED."
    )
    id_verification_method: IdVerificationMethod = Field(
        default="TWO_PERSON_ID_CHECK", description="TWO_PERSON_ID_CHECK or WITNESSED_METAL_TAG."
    )
    primary_verifier_staff_id: str = Field(default="", description="First crematory staff verifier.")
    second_verifier_staff_id: str = Field(
        default="", description="Second verifier or witness; must differ from the primary."
    )
    metal_tag_number: str = Field(
        default="",
        description=(
            "Metal tag number; globally unique across ACTIVE and SUPERSEDED verifications "
            "(a VOIDED verification releases its tag)."
        ),
    )
    verified_at: str = Field(default="", description="ISO 8601 UTC timestamp ending in Z.")


class CremationCompletion(BaseModel):
    """One stored version of the exported cremation-completion wire."""

    cremation_id: str = Field(default="", description="Crematory business id CRM-YYYY-NNNN.")
    cremation_version: int = Field(
        default=1, ge=1, description="Integer >= 1; highest version is current."
    )
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Previous cremation_version or null on version 1."
    )
    retired_at: Optional[str] = Field(
        default=None, description="ISO 8601 UTC timestamp; non-null only on a retirement version."
    )
    retirement_reason: Optional[str] = Field(
        default=None, description="Non-empty reason; non-null only with retired_at."
    )
    authorization_id: str = Field(default="", description="Received authorization id cited by the run.")
    authorization_version: int = Field(
        default=1, ge=1, description="Authorization version cited by the run."
    )
    case_ref: str = Field(default="", description="Case reference copied from the admission.")
    permit_id: str = Field(default="", description="Permit id copied from the authorization.")
    permit_version: int = Field(default=1, ge=1, description="Permit version copied from the authorization.")
    retort_id: RetortCode = Field(default="CR-01", description="CR-01 or CR-02.")
    id_verification_method: IdVerificationMethod = Field(
        default="TWO_PERSON_ID_CHECK", description="Method from the active identity verification."
    )
    metal_tag_number: str = Field(default="", description="Metal tag from the active identity verification.")
    started_at: str = Field(default="", description="ISO 8601 UTC timestamp ending in Z; run start.")
    completed_at: str = Field(default="", description="ISO 8601 UTC timestamp ending in Z; run completion.")
    cremains_weight_grams: int = Field(
        default=1, ge=0, description="Integer grams, greater than zero."
    )
    cremains_container_id: str = Field(default="", description="Cremains container identifier.")
    seal_number: str = Field(default="", description="Seal number applied to the container.")
    cremains_disposition: CremainsDisposition = Field(
        default="RELEASED_TO_FUNERAL_HOME",
        description="RELEASED_TO_FUNERAL_HOME or HELD_AT_CREMETORY.",
    )
    crematory_operator_id: str = Field(default="", description="Staff id that operated the retort.")
    admission_id: str = Field(
        default="", description="Local link to RemainsAdmission; never emitted on the completion wire."
    )


class CremationRecordFiling(BaseModel):
    """One stored version of the exported cremation-record filing wire."""

    filing_id: str = Field(default="", description="Crematory business id CF-YYYY-NNNN.")
    filing_version: int = Field(
        default=1, ge=1, description="Integer >= 1; highest version is current."
    )
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Previous filing_version or null on version 1."
    )
    cremation_id: str = Field(default="", description="Cited completion id.")
    cremation_version: int = Field(default=1, ge=1, description="Cited completion version.")
    permit_id: str = Field(default="", description="Permit id copied from the cited completion.")
    permit_version: int = Field(default=1, ge=1, description="Permit version copied from the cited completion.")
    case_ref: str = Field(default="", description="Case reference; unchanged across revisions of one filing_id.")
    cremated_at: str = Field(
        default="", description="ISO 8601 UTC timestamp ending in Z; the cited completion's completed_at."
    )
    retort_id: RetortCode = Field(default="CR-01", description="CR-01 or CR-02, from the cited completion.")
    cremains_weight_grams: int = Field(
        default=1, ge=0, description="Integer grams; from the cited completion."
    )
    filed_by_staff_id: str = Field(default="", description="Crematory staff id that filed the record.")
    filed_at: str = Field(default="", description="ISO 8601 UTC timestamp ending in Z; filing time.")


class Retort(BaseModel):
    """Read-only local reference for one available retort."""

    retort_id: RetortCode = Field(default="CR-01", description="CR-01 or CR-02.")
    display_name: str = Field(default="", description="Human-readable retort label.")


class CrematoryStaff(BaseModel):
    """Read-only local reference for one crematory staff member."""

    staff_id: str = Field(default="", description="Staff id such as CRM-OP-04.")
    display_name: str = Field(default="", description="Human-readable name.")
    active: bool = Field(default=True, description="True when the staff id may be used in new records.")


class FacilityReference(BaseModel):
    """Read-only shared facility reference."""

    facility_id: str = Field(default="", description="FAC-CRM-02 or FAC-FH-014.")
    facility_name: str = Field(default="", description="Green Mountain Crematory or Cedar Brook Funeral Home.")


def _default_facilities() -> Dict[str, FacilityReference]:
    return {
        "FAC-CRM-02": FacilityReference(
            facility_id="FAC-CRM-02", facility_name="Green Mountain Crematory"
        ),
        "FAC-FH-014": FacilityReference(
            facility_id="FAC-FH-014", facility_name="Cedar Brook Funeral Home"
        ),
    }


def _default_retorts() -> Dict[str, Retort]:
    return {
        "CR-01": Retort(retort_id="CR-01", display_name="Retort CR-01"),
        "CR-02": Retort(retort_id="CR-02", display_name="Retort CR-02"),
    }


def _default_staff() -> Dict[str, CrematoryStaff]:
    return {
        "CRM-OP-04": CrematoryStaff(
            staff_id="CRM-OP-04", display_name="Avery Stone", active=True
        ),
        "CRM-VER-02": CrematoryStaff(
            staff_id="CRM-VER-02", display_name="Jordan Pike", active=True
        ),
        "CRM-VER-03": CrematoryStaff(
            staff_id="CRM-VER-03", display_name="Riley Chen", active=True
        ),
        "CRM-FIL-01": CrematoryStaff(
            staff_id="CRM-FIL-01", display_name="Morgan Lee", active=True
        ),
    }


class MainModel(BaseModel):
    """Complete Green Mountain Crematory state."""

    current_time: str = Field(
        default="2026-03-10T14:00:00Z",
        description="Runtime-owned ISO 8601 UTC clock; tools read 'now' from here.",
    )
    facilities: Dict[str, FacilityReference] = Field(
        default_factory=_default_facilities, description="Shared facility references held verbatim."
    )
    retorts: Dict[str, Retort] = Field(
        default_factory=_default_retorts, description="Retorts available at this crematory."
    )
    staff: Dict[str, CrematoryStaff] = Field(
        default_factory=_default_staff, description="Crematory staff who receive, verify, clear, operate and file."
    )
    cremation_authorizations: Dict[str, List[ReceivedCremationAuthorization]] = Field(
        default_factory=dict,
        description="Received authorization families keyed by authorization_id, versions ascending.",
    )
    admissions: Dict[str, RemainsAdmission] = Field(
        default_factory=dict, description="Local remains admissions keyed by admission_id."
    )
    identity_verifications: Dict[str, IdentityVerification] = Field(
        default_factory=dict, description="Identity verification evidence keyed by verification_id."
    )
    cremations: Dict[str, List[CremationCompletion]] = Field(
        default_factory=dict,
        description="Exported completion families keyed by cremation_id, versions ascending.",
    )
    filings: Dict[str, List[CremationRecordFiling]] = Field(
        default_factory=dict,
        description="Exported filing families keyed by filing_id, versions ascending.",
    )
    admission_seq: int = Field(default=0, ge=0, description="Counter for ADM-YYYY-NNNN ids.")
    verification_seq: int = Field(default=0, ge=0, description="Counter for IDV-YYYY-NNNN ids.")
    cremation_seq: int = Field(default=0, ge=0, description="Counter for CRM-YYYY-NNNN ids.")
    filing_seq: int = Field(default=0, ge=0, description="Counter for CF-YYYY-NNNN ids.")


AUTHORING_POLICY = {
    "seed": [
        "/facilities",
        "/retorts",
        "/staff",
        "/cremation_authorizations",
        "/admissions",
        "/identity_verifications",
    ],
    "advance": [
        "/cremation_authorizations",
        "/cremations",
        "/filings",
    ],
    "protected": [
        "/cremation_authorizations/*/*/authorization_id",
        "/admissions/*/admission_id",
        "/identity_verifications/*/verification_id",
        "/cremations/*/*/cremation_id",
        "/filings/*/*/filing_id",
    ],
    "collections": {
        "/admissions": {"key": "admission_id", "counter": "/admission_seq"},
        "/identity_verifications": {"key": "verification_id", "counter": "/verification_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject Seed/Advance edits that break version chains or record links."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"mode must be 'seed' or 'advance'; received {mode!r}")
    try:
        state = MainModel(**after)
    except Exception as exc:  # noqa: BLE001 - surface any schema failure as a policy error
        raise ValueError(f"state does not load as the GreenMountainCrematory schema: {exc}") from exc

    for auth_id, versions in state.cremation_authorizations.items():
        if not versions:
            raise ValueError(
                f"/cremation_authorizations/{auth_id} must hold at least one authorization version"
            )
        expected = 1
        for entry in sorted(versions, key=lambda v: v.authorization_version):
            if entry.authorization_id != auth_id:
                raise ValueError(
                    f"/cremation_authorizations/{auth_id}: row authorization_id "
                    f"{entry.authorization_id!r} must equal the collection key {auth_id!r}"
                )
            if entry.authorization_version != expected:
                raise ValueError(
                    f"/cremation_authorizations/{auth_id}: versions must run contiguously from 1; "
                    f"version {entry.authorization_version} was found where {expected} is required"
                )
            if expected == 1:
                if entry.supersedes_version is not None or entry.record_action != "SUBMIT":
                    raise ValueError(
                        f"/cremation_authorizations/{auth_id} version 1 must carry "
                        "supersedes_version null and record_action SUBMIT"
                    )
            else:
                if entry.supersedes_version != expected - 1:
                    raise ValueError(
                        f"/cremation_authorizations/{auth_id} version {expected}: supersedes_version "
                        f"must be {expected - 1}; received {entry.supersedes_version}"
                    )
                if entry.record_action not in ("CORRECT", "WITHDRAW"):
                    raise ValueError(
                        f"/cremation_authorizations/{auth_id} version {expected}: record_action must be "
                        f"CORRECT or WITHDRAW; received {entry.record_action!r}"
                    )
            expected += 1

    for adm_id, admission in state.admissions.items():
        if admission.admission_id != adm_id:
            raise ValueError(
                f"/admissions/{adm_id}: row admission_id {admission.admission_id!r} must equal the key"
            )
        versions = state.cremation_authorizations.get(admission.authorization_id)
        if not versions:
            raise ValueError(
                f"/admissions/{adm_id}/authorization_id: {admission.authorization_id!r} is not a stored "
                "authorization id; store the authorization family first"
            )
        known_versions = {v.authorization_version for v in versions}
        if admission.authorization_version not in known_versions:
            raise ValueError(
                f"/admissions/{adm_id}/authorization_version: {admission.authorization_version} is not a "
                f"stored version of {admission.authorization_id}; accepted versions are "
                f"{sorted(known_versions)}"
            )
        if admission.status == "VOIDED" and (
            admission.voided_at is None or admission.void_reason is None
        ):
            raise ValueError(
                f"/admissions/{adm_id}: status VOIDED requires both voided_at and void_reason"
            )
        if admission.status != "VOIDED" and (
            admission.voided_at is not None or admission.void_reason is not None
        ):
            raise ValueError(
                f"/admissions/{adm_id}: voided_at and void_reason must be null unless status is VOIDED"
            )

    tags: Dict[str, str] = {}
    for vid, verification in state.identity_verifications.items():
        if verification.verification_id != vid:
            raise ValueError(
                f"/identity_verifications/{vid}: row verification_id "
                f"{verification.verification_id!r} must equal the key"
            )
        if verification.admission_id not in state.admissions:
            raise ValueError(
                f"/identity_verifications/{vid}/admission_id: {verification.admission_id!r} is not a "
                "stored admission id"
            )
        if verification.status == "VOIDED":
            continue
        if verification.metal_tag_number in tags:
            raise ValueError(
                f"/identity_verifications/{vid}/metal_tag_number: {verification.metal_tag_number!r} is "
                f"already used by {tags[verification.metal_tag_number]}; tag numbers must be unique "
                "across ACTIVE and SUPERSEDED verifications (a VOIDED verification releases its tag)"
            )
        tags[verification.metal_tag_number] = vid

    for cid, versions in state.cremations.items():
        if not versions:
            raise ValueError(f"/cremations/{cid} must hold at least one completion version")
        expected = 1
        for row in sorted(versions, key=lambda c: c.cremation_version):
            if row.cremation_id != cid:
                raise ValueError(
                    f"/cremations/{cid}: row cremation_id {row.cremation_id!r} must equal the key"
                )
            if row.cremation_version != expected:
                raise ValueError(
                    f"/cremations/{cid}: versions must run contiguously from 1; version "
                    f"{row.cremation_version} was found where {expected} is required"
                )
            if expected == 1 and row.supersedes_version is not None:
                raise ValueError(f"/cremations/{cid} version 1 must carry supersedes_version null")
            if expected > 1 and row.supersedes_version != expected - 1:
                raise ValueError(
                    f"/cremations/{cid} version {expected}: supersedes_version must be {expected - 1}; "
                    f"received {row.supersedes_version}"
                )
            if (row.retired_at is None) != (row.retirement_reason is None):
                raise ValueError(
                    f"/cremations/{cid} version {expected}: retired_at and retirement_reason must be "
                    "both null or both non-null"
                )
            if row.admission_id not in state.admissions:
                raise ValueError(
                    f"/cremations/{cid} version {expected}/admission_id: {row.admission_id!r} is not a "
                    "stored admission id"
                )
            auth_versions = state.cremation_authorizations.get(row.authorization_id)
            if not auth_versions:
                raise ValueError(
                    f"/cremations/{cid} version {expected}/authorization_id: {row.authorization_id!r} is "
                    "not a stored authorization id"
                )
            if row.authorization_version not in {v.authorization_version for v in auth_versions}:
                raise ValueError(
                    f"/cremations/{cid} version {expected}/authorization_version: "
                    f"{row.authorization_version} is not a stored version of {row.authorization_id}"
                )
            expected += 1

    for fid, versions in state.filings.items():
        if not versions:
            raise ValueError(f"/filings/{fid} must hold at least one filing version")
        expected = 1
        for row in sorted(versions, key=lambda f: f.filing_version):
            if row.filing_id != fid:
                raise ValueError(f"/filings/{fid}: row filing_id {row.filing_id!r} must equal the key")
            if row.filing_version != expected:
                raise ValueError(
                    f"/filings/{fid}: versions must run contiguously from 1; version {row.filing_version} "
                    f"was found where {expected} is required"
                )
            if expected == 1 and row.supersedes_version is not None:
                raise ValueError(f"/filings/{fid} version 1 must carry supersedes_version null")
            if expected > 1 and row.supersedes_version != expected - 1:
                raise ValueError(
                    f"/filings/{fid} version {expected}: supersedes_version must be {expected - 1}; "
                    f"received {row.supersedes_version}"
                )
            cited = state.cremations.get(row.cremation_id)
            if not cited:
                raise ValueError(
                    f"/filings/{fid} version {expected}/cremation_id: {row.cremation_id!r} is not a stored "
                    "cremation id"
                )
            if row.cremation_version not in {c.cremation_version for c in cited}:
                raise ValueError(
                    f"/filings/{fid} version {expected}/cremation_version: {row.cremation_version} is not a "
                    f"stored version of {row.cremation_id}"
                )
            expected += 1


def _completion_wire(completion: CremationCompletion) -> dict:
    data = completion.model_dump()
    data.pop("admission_id", None)
    return data


class GreenMountainCrematory:
    """Crematory operator console for Green Mountain Crematory (FAC-CRM-02)."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ #
    # internal helpers
    # ------------------------------------------------------------------ #
    def _now(self) -> datetime:
        return _parse_ts(self.config.current_time, "current_time")

    def _now_str(self) -> str:
        return _fmt_ts(self._now())

    def _require_staff(self, staff_id, field: str) -> str:
        value = _req_str(staff_id, field)
        record = self.config.staff.get(value)
        if record is None:
            raise _Refusal(
                "unknown_staff_id",
                f"{field} {value!r} is not a known crematory staff id; use list_reference_data "
                f"to see accepted ids.",
                field,
            )
        if not record.active:
            raise _Refusal(
                "inactive_staff_id",
                f"{field} {value!r} is not an active staff member; use an active id from "
                f"list_reference_data.",
                field,
            )
        return value

    def _require_retort(self, retort_id, field: str) -> str:
        value = _req_enum(retort_id, _RETORT_IDS, field)
        if value not in self.config.retorts:
            raise _Refusal(
                "unknown_retort_id",
                f"{field} {value!r} is not a retort at this crematory; store the retort reference first.",
                field,
            )
        return value

    def _authorization_versions(self, authorization_id: str) -> List[ReceivedCremationAuthorization]:
        return list(self.config.cremation_authorizations.get(authorization_id, []))

    def _current_authorization(
        self, authorization_id: str
    ) -> Optional[ReceivedCremationAuthorization]:
        versions = self._authorization_versions(authorization_id)
        if not versions:
            return None
        return max(versions, key=lambda v: v.authorization_version)

    def _completion_versions(self, cremation_id: str) -> List[CremationCompletion]:
        return list(self.config.cremations.get(cremation_id, []))

    def _current_completion(self, cremation_id: str) -> Optional[CremationCompletion]:
        versions = self._completion_versions(cremation_id)
        if not versions:
            return None
        return max(versions, key=lambda c: c.cremation_version)

    def _filing_versions(self, filing_id: str) -> List[CremationRecordFiling]:
        return list(self.config.filings.get(filing_id, []))

    def _current_filing(self, filing_id: str) -> Optional[CremationRecordFiling]:
        versions = self._filing_versions(filing_id)
        if not versions:
            return None
        return max(versions, key=lambda f: f.filing_version)

    def _active_verification(self, admission_id: str) -> Optional[IdentityVerification]:
        rows = [
            v
            for v in self.config.identity_verifications.values()
            if v.admission_id == admission_id and v.status == "ACTIVE"
        ]
        if not rows:
            return None
        return max(rows, key=lambda v: v.verification_version)

    def _verifications_for(self, admission_id: str) -> List[IdentityVerification]:
        rows = [
            v for v in self.config.identity_verifications.values() if v.admission_id == admission_id
        ]
        return sorted(rows, key=lambda v: v.verification_version)

    def _live_completion_for(self, admission_id: str) -> Optional[CremationCompletion]:
        for versions in self.config.cremations.values():
            if not versions:
                continue
            current = max(versions, key=lambda c: c.cremation_version)
            if current.admission_id == admission_id and current.retired_at is None:
                return current
        return None

    def _overlapping_completion(
        self, retort_id: str, start: datetime, end: datetime
    ) -> Optional[CremationCompletion]:
        for versions in self.config.cremations.values():
            if not versions:
                continue
            current = max(versions, key=lambda c: c.cremation_version)
            if current.retired_at is not None or current.retort_id != retort_id:
                continue
            other_start = _parse_ts(current.started_at, "started_at")
            other_end = _parse_ts(current.completed_at, "completed_at")
            if start < other_end and other_start < end:
                return current
        return None

    def _sync_admission_status(self, admission: RemainsAdmission) -> None:
        if admission.status == "VOIDED":
            return
        admission.status = (
            "COMPLETED" if self._live_completion_for(admission.admission_id) is not None else "OPEN"
        )

    def _next_admission_id(self) -> str:
        year = self._now().year
        seq = self.config.admission_seq
        while True:
            seq += 1
            candidate = f"ADM-{year}-{seq:04d}"
            if candidate not in self.config.admissions:
                self.config.admission_seq = seq
                return candidate

    def _next_verification_id(self) -> str:
        year = self._now().year
        seq = self.config.verification_seq
        while True:
            seq += 1
            candidate = f"IDV-{year}-{seq:04d}"
            if candidate not in self.config.identity_verifications:
                self.config.verification_seq = seq
                return candidate

    def _next_cremation_id(self) -> str:
        year = self._now().year
        seq = self.config.cremation_seq
        while True:
            seq += 1
            candidate = f"CRM-{year}-{seq:04d}"
            if candidate not in self.config.cremations:
                self.config.cremation_seq = seq
                return candidate

    def _next_filing_id(self) -> str:
        year = self._now().year
        seq = self.config.filing_seq
        while True:
            seq += 1
            candidate = f"CF-{year}-{seq:04d}"
            if candidate not in self.config.filings:
                self.config.filing_seq = seq
                return candidate

    def _staleness(self, filing: CremationRecordFiling) -> tuple:
        versions = self._completion_versions(filing.cremation_id)
        if not versions:
            return True, (
                f"cited cremation {filing.cremation_id} is no longer stored by this crematory"
            )
        current = max(versions, key=lambda c: c.cremation_version)
        if current.retired_at is not None:
            return True, (
                f"cited cremation {filing.cremation_id} version {filing.cremation_version} was retired "
                f"at {current.retired_at}; re-file against a current active completion"
            )
        if current.cremation_version != filing.cremation_version:
            return True, (
                f"cremation {filing.cremation_id} now has current version {current.cremation_version}; "
                f"this filing cites version {filing.cremation_version}"
            )
        return False, None

    def _load_completion_for_admission(
        self, admission: RemainsAdmission, cremation_id: str
    ) -> CremationCompletion:
        current = self._current_completion(cremation_id)
        if current is None:
            raise _Refusal(
                "unknown_cremation_id",
                f"No cremation {cremation_id} has been exported; omit cremation_id to export a new one.",
                "cremation_id",
            )
        if current.admission_id != admission.admission_id:
            raise _Refusal(
                "cremation_admission_mismatch",
                f"Cremation {cremation_id} belongs to admission {current.admission_id}, not "
                f"{admission.admission_id}.",
                "cremation_id",
            )
        if current.retired_at is not None:
            raise _Refusal(
                "cremation_already_retired",
                f"Cremation {cremation_id} version {current.cremation_version} was retired at "
                f"{current.retired_at}; export a new cremation_id for these remains.",
                "cremation_id",
            )
        return current

    def _retire_completion(
        self, admission: RemainsAdmission, cremation_id: str, reason: str, now: datetime
    ) -> CremationCompletion:
        current = self._load_completion_for_admission(admission, cremation_id)
        return CremationCompletion(
            cremation_id=current.cremation_id,
            cremation_version=current.cremation_version + 1,
            supersedes_version=current.cremation_version,
            retired_at=_fmt_ts(now),
            retirement_reason=reason,
            authorization_id=current.authorization_id,
            authorization_version=current.authorization_version,
            case_ref=current.case_ref,
            permit_id=current.permit_id,
            permit_version=current.permit_version,
            retort_id=current.retort_id,
            id_verification_method=current.id_verification_method,
            metal_tag_number=current.metal_tag_number,
            started_at=current.started_at,
            completed_at=current.completed_at,
            cremains_weight_grams=current.cremains_weight_grams,
            cremains_container_id=current.cremains_container_id,
            seal_number=current.seal_number,
            cremains_disposition=current.cremains_disposition,
            crematory_operator_id=current.crematory_operator_id,
            admission_id=current.admission_id,
        )

    def _correct_completion(
        self,
        admission: RemainsAdmission,
        cremation_id: str,
        retort_id,
        started_at,
        completed_at,
        cremains_weight_grams,
        cremains_container_id,
        seal_number,
        cremains_disposition,
        crematory_operator_id,
    ) -> CremationCompletion:
        current = self._load_completion_for_admission(admission, cremation_id)
        missing = [
            name
            for name, value in (
                ("retort_id", retort_id),
                ("started_at", started_at),
                ("completed_at", completed_at),
                ("cremains_weight_grams", cremains_weight_grams),
                ("cremains_container_id", cremains_container_id),
                ("seal_number", seal_number),
                ("cremains_disposition", cremains_disposition),
                ("crematory_operator_id", crematory_operator_id),
            )
            if value is None
        ]
        if missing:
            raise _Refusal(
                "missing_run_fields",
                f"Correcting cremation {cremation_id} requires {', '.join(missing)}; a correction keeps "
                "retort_id, started_at and completed_at unchanged and re-states the other run values.",
                missing[0],
            )
        retort = self._require_retort(retort_id, "retort_id")
        start = _fmt_ts(_parse_ts(started_at, "started_at"))
        end = _fmt_ts(_parse_ts(completed_at, "completed_at"))
        if (
            retort != current.retort_id
            or start != current.started_at
            or end != current.completed_at
        ):
            raise _Refusal(
                "immutable_run_fields",
                f"Cremation {cremation_id} version {current.cremation_version} records retort "
                f"{current.retort_id}, started_at {current.started_at} and completed_at "
                f"{current.completed_at}; those values are immutable. Retire this cremation and export a "
                "new cremation_id to change them.",
                "started_at",
            )
        weight = _req_int(cremains_weight_grams, "cremains_weight_grams", minimum=1)
        container = _req_str(cremains_container_id, "cremains_container_id")
        seal = _req_str(seal_number, "seal_number")
        disposition = _req_enum(cremains_disposition, _DISPOSITIONS, "cremains_disposition")
        operator = self._require_staff(crematory_operator_id, "crematory_operator_id")
        if (
            weight == current.cremains_weight_grams
            and container == current.cremains_container_id
            and seal == current.seal_number
            and disposition == current.cremains_disposition
            and operator == current.crematory_operator_id
        ):
            raise _Refusal(
                "no_change",
                f"Cremation {cremation_id} version {current.cremation_version} already records those "
                "values; a correction version must change at least one of cremains_weight_grams, "
                "cremains_container_id, seal_number, cremains_disposition or crematory_operator_id.",
                "cremains_weight_grams",
            )
        return CremationCompletion(
            cremation_id=current.cremation_id,
            cremation_version=current.cremation_version + 1,
            supersedes_version=current.cremation_version,
            retired_at=None,
            retirement_reason=None,
            authorization_id=current.authorization_id,
            authorization_version=current.authorization_version,
            case_ref=current.case_ref,
            permit_id=current.permit_id,
            permit_version=current.permit_version,
            retort_id=current.retort_id,
            id_verification_method=current.id_verification_method,
            metal_tag_number=current.metal_tag_number,
            started_at=current.started_at,
            completed_at=current.completed_at,
            cremains_weight_grams=weight,
            cremains_container_id=container,
            seal_number=seal,
            cremains_disposition=disposition,
            crematory_operator_id=operator,
            admission_id=current.admission_id,
        )

    def _create_completion(
        self,
        admission: RemainsAdmission,
        retort_id,
        started_at,
        completed_at,
        cremains_weight_grams,
        cremains_container_id,
        seal_number,
        cremains_disposition,
        crematory_operator_id,
        now: datetime,
    ) -> CremationCompletion:
        if admission.status == "VOIDED":
            raise _Refusal(
                "admission_voided",
                f"Admission {admission.admission_id} is VOIDED; record a new admission before exporting a "
                "completion.",
                "admission_id",
            )
        missing = [
            name
            for name, value in (
                ("retort_id", retort_id),
                ("started_at", started_at),
                ("completed_at", completed_at),
                ("cremains_weight_grams", cremains_weight_grams),
                ("cremains_container_id", cremains_container_id),
                ("seal_number", seal_number),
                ("cremains_disposition", cremains_disposition),
                ("crematory_operator_id", crematory_operator_id),
            )
            if value is None
        ]
        if missing:
            raise _Refusal(
                "missing_run_fields",
                f"A new cremation for admission {admission.admission_id} requires {', '.join(missing)}.",
                missing[0],
            )
        live = self._live_completion_for(admission.admission_id)
        if live is not None:
            raise _Refusal(
                "completion_already_exported",
                f"Admission {admission.admission_id} already has active cremation {live.cremation_id} "
                f"version {live.cremation_version}; correct or retire that id instead of exporting a new one.",
                "admission_id",
            )
        authorization = self._current_authorization(admission.authorization_id)
        if authorization is None:
            raise _Refusal(
                "unknown_authorization_id",
                f"No cremation authorization {admission.authorization_id} is stored for admission "
                f"{admission.admission_id}.",
                "admission_id",
            )
        if admission.authorization_version != authorization.authorization_version:
            raise _Refusal(
                "authorization_version_stale",
                f"Admission {admission.admission_id} relies on authorization version "
                f"{admission.authorization_version} but {admission.authorization_id} now stands at version "
                f"{authorization.authorization_version}; re-admit the remains under the current version.",
                "admission_id",
            )
        if authorization.record_action not in ("SUBMIT", "CORRECT"):
            raise _Refusal(
                "authorization_withdrawn",
                f"Authorization {admission.authorization_id} version "
                f"{authorization.authorization_version} is {authorization.record_action}; no cremation may "
                "start without a SUBMIT or CORRECT authorization.",
                "admission_id",
            )
        if admission.paper_permit_number != authorization.permit_number:
            raise _Refusal(
                "paper_permit_mismatch",
                f"Admission {admission.admission_id} observed paper permit "
                f"{admission.paper_permit_number!r} but the current authorization cites "
                f"{authorization.permit_number!r}; void the admission and re-admit with a matching permit.",
                "admission_id",
            )
        if admission.observed_container_type != authorization.container_type:
            raise _Refusal(
                "container_type_mismatch",
                f"Admission {admission.admission_id} observed container "
                f"{admission.observed_container_type} but the current authorization states "
                f"{authorization.container_type}; void the admission and re-admit the authorized container.",
                "admission_id",
            )
        verification = self._active_verification(admission.admission_id)
        if verification is None:
            raise _Refusal(
                "identity_verification_missing",
                f"Admission {admission.admission_id} has no ACTIVE identity verification; record the "
                "two-person or witnessed metal-tag check first.",
                "admission_id",
            )
        retort = self._require_retort(retort_id, "retort_id")
        start = _parse_ts(started_at, "started_at")
        end = _parse_ts(completed_at, "completed_at")
        weight = _req_int(cremains_weight_grams, "cremains_weight_grams", minimum=1)
        container = _req_str(cremains_container_id, "cremains_container_id")
        seal = _req_str(seal_number, "seal_number")
        disposition = _req_enum(cremains_disposition, _DISPOSITIONS, "cremains_disposition")
        operator = self._require_staff(crematory_operator_id, "crematory_operator_id")
        received = _parse_ts(admission.received_at, "received_at")
        if start < received:
            raise _Refusal(
                "started_before_receipt",
                f"started_at {_fmt_ts(start)} precedes the admission received_at {admission.received_at}.",
                "started_at",
            )
        if end <= start:
            raise _Refusal(
                "invalid_run_interval",
                f"completed_at {_fmt_ts(end)} must be after started_at {_fmt_ts(start)}.",
                "completed_at",
            )
        if end > now:
            raise _Refusal(
                "completion_in_future",
                f"completed_at {_fmt_ts(end)} is after current_time {self.config.current_time}.",
                "completed_at",
            )
        valid_through = _parse_date(authorization.valid_through, "valid_through")
        start_local = _local_date(start)
        if start_local > valid_through:
            raise _Refusal(
                "outside_permit_validity",
                f"started_at {_fmt_ts(start)} falls on {start_local.isoformat()} in America/New_York, after "
                f"permit valid_through {authorization.valid_through} for {authorization.permit_number}.",
                "started_at",
            )
        death_date = _parse_date(admission.death_date_on_permit, "death_date_on_permit")
        earliest = death_date + timedelta(days=1)
        if start_local < earliest:
            raise _Refusal(
                "waiting_period_not_elapsed",
                f"started_at {_fmt_ts(start)} falls on {start_local.isoformat()} in America/New_York; the "
                f"24-hour floor after death_date_on_permit {death_date.isoformat()} allows a start on or "
                f"after {earliest.isoformat()}.",
                "started_at",
            )
        if authorization.implant_flag != "NONE":
            if admission.implant_cleared_at is None:
                raise _Refusal(
                    "implant_clearance_required",
                    f"Authorization {authorization.authorization_id} records implant_flag "
                    f"{authorization.implant_flag}; record the removal or clearance before the run starts.",
                    "admission_id",
                )
            cleared = _parse_ts(admission.implant_cleared_at, "implant_cleared_at")
            if cleared > start:
                raise _Refusal(
                    "implant_clearance_after_start",
                    f"implant_cleared_at {admission.implant_cleared_at} is after started_at "
                    f"{_fmt_ts(start)}; clearance must precede the run or be re-recorded earlier.",
                    "started_at",
                )
        overlap = self._overlapping_completion(retort, start, end)
        if overlap is not None:
            raise _Refusal(
                "retort_unavailable",
                f"Retort {retort} is reserved by cremation {overlap.cremation_id} for "
                f"[{overlap.started_at}, {overlap.completed_at}); choose another retort or interval.",
                "retort_id",
            )
        cremation_id = self._next_cremation_id()
        return CremationCompletion(
            cremation_id=cremation_id,
            cremation_version=1,
            supersedes_version=None,
            retired_at=None,
            retirement_reason=None,
            authorization_id=admission.authorization_id,
            authorization_version=admission.authorization_version,
            case_ref=admission.case_ref,
            permit_id=authorization.permit_id,
            permit_version=authorization.permit_version,
            retort_id=retort,
            id_verification_method=verification.id_verification_method,
            metal_tag_number=verification.metal_tag_number,
            started_at=_fmt_ts(start),
            completed_at=_fmt_ts(end),
            cremains_weight_grams=weight,
            cremains_container_id=container,
            seal_number=seal,
            cremains_disposition=disposition,
            crematory_operator_id=operator,
            admission_id=admission.admission_id,
        )

    # ------------------------------------------------------------------ #
    # inbound handoff: Cedar Brook cremation authorization
    # ------------------------------------------------------------------ #
    @tool
    def import_cremation_authorization(
        self,
        authorization_id: str,
        authorization_version: int,
        supersedes_version: Optional[int],
        record_action: Literal["SUBMIT", "CORRECT", "WITHDRAW"],
        case_ref: str,
        permit_id: str,
        permit_version: int,
        permit_number: str,
        valid_through: str,
        decedent_name: str,
        decedent_date_of_birth: str,
        implant_flag: Literal["NONE", "PACEMAKER", "OTHER_IMPLANT"],
        container_type: Literal["COMBUSTIBLE_CONTAINER", "ALTERNATE_CONTAINER"],
        authorizing_agent_ref: str,
        authorizing_agent_relationship: Literal["SPOUSE", "CHILD", "PARENT", "SIBLING", "OTHER"],
        requested_cremation_date: str,
        authorized_by_staff_id: str,
        submitted_at: str,
    ) -> dict:
        """Receive one version of Cedar Brook's cremation-authorization wire.

        Stores every field verbatim and makes the highest stored version current for the
        admission and completion gates. Version 1 must carry supersedes_version null and
        record_action SUBMIT; a later version must name the immediately previous stored
        version and be CORRECT or WITHDRAW. An identical duplicate, a gap, or a different
        payload at an already stored version is refused with no write.

        Args:
            authorization_id: Cedar Brook authorization id, e.g. CA-2026-0074; preserved verbatim.
            authorization_version: Integer >= 1; the version being delivered.
            supersedes_version: Version this one replaces; null only on version 1.
            record_action: SUBMIT, CORRECT or WITHDRAW.
            case_ref: DEC-YYYY-NNNN case reference; preserved verbatim.
            permit_id: Registrar permit id cited by the authorization.
            permit_version: Integer >= 1; cited permit version.
            permit_number: Paper permit number that must match the physical permit.
            valid_through: America/New_York calendar date YYYY-MM-DD bounding the run start.
            decedent_name: Decedent name as received.
            decedent_date_of_birth: Calendar date YYYY-MM-DD.
            implant_flag: NONE, PACEMAKER or OTHER_IMPLANT.
            container_type: COMBUSTIBLE_CONTAINER or ALTERNATE_CONTAINER.
            authorizing_agent_ref: Funeral-home authorizing-agent reference, e.g. NOK-2026-0146.
            authorizing_agent_relationship: SPOUSE, CHILD, PARENT, SIBLING or OTHER.
            requested_cremation_date: America/New_York calendar date YYYY-MM-DD; stored, not binding.
            authorized_by_staff_id: Cedar Brook staff id that authorized the cremation.
            submitted_at: ISO 8601 UTC timestamp ending in Z.

        Returns:
            Receipt with authorization_id, authorization_version, the resulting
            current_version, record_action and stored_at; a refusal envelope
            {"success": false, "error": {"code", "message", "field"}} when rejected.
        """
        try:
            auth_id = _req_str(authorization_id, "authorization_id")
            version = _req_int(authorization_version, "authorization_version", minimum=1)
            sup = (
                None
                if supersedes_version is None
                else _req_int(supersedes_version, "supersedes_version", minimum=1)
            )
            action = _req_enum(record_action, _RECORD_ACTIONS, "record_action")
            case = _req_str(case_ref, "case_ref")
            permit = _req_str(permit_id, "permit_id")
            pversion = _req_int(permit_version, "permit_version", minimum=1)
            pnumber = _req_str(permit_number, "permit_number")
            valid = _normalize_date(valid_through, "valid_through")
            decedent = _req_str(decedent_name, "decedent_name")
            dob = _normalize_date(decedent_date_of_birth, "decedent_date_of_birth")
            implant = _req_enum(implant_flag, _IMPLANT_FLAGS, "implant_flag")
            container = _req_enum(container_type, _CONTAINER_TYPES, "container_type")
            agent_ref = _req_str(authorizing_agent_ref, "authorizing_agent_ref")
            agent_rel = _req_enum(
                authorizing_agent_relationship, _AGENT_RELATIONSHIPS, "authorizing_agent_relationship"
            )
            requested = _normalize_date(requested_cremation_date, "requested_cremation_date")
            authorizer = _req_str(authorized_by_staff_id, "authorized_by_staff_id")
            submitted = _fmt_ts(_parse_ts(submitted_at, "submitted_at"))

            candidate = ReceivedCremationAuthorization(
                authorization_id=auth_id,
                authorization_version=version,
                supersedes_version=sup,
                record_action=action,
                case_ref=case,
                permit_id=permit,
                permit_version=pversion,
                permit_number=pnumber,
                valid_through=valid,
                decedent_name=decedent,
                decedent_date_of_birth=dob,
                implant_flag=implant,
                container_type=container,
                authorizing_agent_ref=agent_ref,
                authorizing_agent_relationship=agent_rel,
                requested_cremation_date=requested,
                authorized_by_staff_id=authorizer,
                submitted_at=submitted,
            )

            versions = self._authorization_versions(auth_id)
            current_version = max((v.authorization_version for v in versions), default=0)
            stored = [v for v in versions if v.authorization_version == version]
            if stored:
                existing = stored[0]
                if existing.model_dump() == candidate.model_dump():
                    raise _Refusal(
                        "duplicate_authorization_version",
                        f"Authorization {auth_id} version {version} is already stored with identical "
                        "content.",
                        "authorization_version",
                    )
                raise _Refusal(
                    "conflicting_authorization_version",
                    f"Authorization {auth_id} version {version} is already stored with different content; "
                    f"send version {current_version + 1} with supersedes_version {current_version} to "
                    "correct it.",
                    "authorization_version",
                )
            if versions:
                if version != current_version + 1:
                    raise _Refusal(
                        "invalid_authorization_version",
                        f"Authorization {auth_id} stands at version {current_version}; the next version must "
                        f"be {current_version + 1}, not {version}.",
                        "authorization_version",
                    )
                if sup != current_version:
                    raise _Refusal(
                        "invalid_supersedes_version",
                        f"Authorization {auth_id} version {version} must carry supersedes_version "
                        f"{current_version}; received {sup}.",
                        "supersedes_version",
                    )
                if action not in ("CORRECT", "WITHDRAW"):
                    raise _Refusal(
                        "invalid_record_action",
                        f"Authorization {auth_id} version {version} is a later version, so record_action "
                        "must be CORRECT or WITHDRAW; received "
                        f"{action}.",
                        "record_action",
                    )
            else:
                if version != 1:
                    raise _Refusal(
                        "missing_predecessor",
                        f"No version of authorization {auth_id} is stored; the first version received must "
                        f"be 1, not {version}.",
                        "authorization_version",
                    )
                if sup is not None:
                    raise _Refusal(
                        "invalid_supersedes_version",
                        f"Authorization {auth_id} version 1 must carry supersedes_version null; received "
                        f"{sup}.",
                        "supersedes_version",
                    )
                if action != "SUBMIT":
                    raise _Refusal(
                        "invalid_record_action",
                        f"Authorization {auth_id} version 1 must be record_action SUBMIT; received {action}.",
                        "record_action",
                    )

            self.config.cremation_authorizations[auth_id] = sorted(
                versions + [candidate], key=lambda v: v.authorization_version
            )
            current_version = max(
                v.authorization_version for v in self.config.cremation_authorizations[auth_id]
            )
        except _Refusal as refusal:
            return refusal.payload()
        return {
            "authorization_id": auth_id,
            "authorization_version": version,
            "current_version": current_version,
            "record_action": action,
            "stored_at": self._now_str(),
        }

    @tool
    def list_cremation_authorizations(
        self,
        case_ref: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List the current version of each received cremation authorization, newest first.

        Read-only discovery for the admission and gate workflows; every stored version is
        available from get_cremation_authorization.

        Args:
            case_ref: Optional exact DEC-YYYY-NNNN case reference filter.
            limit: Maximum rows to return; default 50, may be 0.
            offset: Rows to skip; default 0.

        Returns:
            Object with authorizations (current-version summaries), total matching rows,
            limit and offset so the caller can page with the same arguments.
        """
        try:
            limit_val = _req_int(limit, "limit", minimum=0)
            offset_val = _req_int(offset, "offset", minimum=0)
            case_filter = None if case_ref is None else _req_str(case_ref, "case_ref")
            rows: List[ReceivedCremationAuthorization] = []
            for versions in self.config.cremation_authorizations.values():
                if not versions:
                    continue
                current = max(versions, key=lambda v: v.authorization_version)
                if case_filter is not None and current.case_ref != case_filter:
                    continue
                rows.append(current)
            rows.sort(
                key=lambda v: (_parse_ts(v.submitted_at, "submitted_at"), v.authorization_id),
                reverse=True,
            )
            total = len(rows)
            page = rows[offset_val : offset_val + limit_val]
        except _Refusal as refusal:
            return refusal.payload()
        return {
            "authorizations": [
                {
                    "authorization_id": row.authorization_id,
                    "authorization_version": row.authorization_version,
                    "case_ref": row.case_ref,
                    "decedent_name": row.decedent_name,
                    "permit_id": row.permit_id,
                    "permit_version": row.permit_version,
                    "permit_number": row.permit_number,
                    "valid_through": row.valid_through,
                    "record_action": row.record_action,
                    "submitted_at": row.submitted_at,
                }
                for row in page
            ],
            "total": total,
            "limit": limit_val,
            "offset": offset_val,
        }

    @tool
    def get_cremation_authorization(self, authorization_id: str) -> dict:
        """Read one authorization id with every stored wire version and its current version.

        Args:
            authorization_id: Cedar Brook authorization id to read, e.g. CA-2026-0074.

        Returns:
            Object with authorization_id, current_version, and versions (ascending) each
            carrying all 18 wire keys verbatim; a refusal envelope when the id is unknown.
        """
        try:
            auth_id = _req_str(authorization_id, "authorization_id")
            versions = self._authorization_versions(auth_id)
            if not versions:
                raise _Refusal(
                    "unknown_authorization_id",
                    f"No cremation authorization {auth_id} has been imported; use "
                    "list_cremation_authorizations to discover stored ids.",
                    "authorization_id",
                )
            ordered = sorted(versions, key=lambda v: v.authorization_version)
        except _Refusal as refusal:
            return refusal.payload()
        return {
            "authorization_id": auth_id,
            "current_version": ordered[-1].authorization_version,
            "versions": [row.model_dump() for row in ordered],
        }

    # ------------------------------------------------------------------ #
    # local custody
    # ------------------------------------------------------------------ #
    @tool
    def record_remains_admission(
        self,
        authorization_id: str,
        paper_permit_number: str,
        permit_match_verified_by_staff_id: str,
        observed_container_type: Literal["COMBUSTIBLE_CONTAINER", "ALTERNATE_CONTAINER"],
        container_label_text: str,
        death_date_on_permit: str,
        delivered_by_name: str,
        received_by_staff_id: str,
        received_at: str,
        holding_location: str,
    ) -> dict:
        """Record physical receipt of remains against the current authorization and paper permit.

        The paper permit number must equal the current authorization's permit_number, the
        observed container must equal its container_type, and received_at must not precede
        the authorization submission or follow current_time.

        Args:
            authorization_id: Current authorization id from get_cremation_authorization.
            paper_permit_number: Number observed on the physical paper permit delivered with the remains.
            permit_match_verified_by_staff_id: Crematory staff id that compared the permit number.
            observed_container_type: COMBUSTIBLE_CONTAINER or ALTERNATE_CONTAINER.
            container_label_text: Exterior identification label text observed on the container.
            death_date_on_permit: America/New_York calendar date YYYY-MM-DD read off the paper permit.
            delivered_by_name: Name and organization of the person delivering the remains.
            received_by_staff_id: Crematory staff id taking custody.
            received_at: ISO 8601 UTC timestamp ending in Z, not after current_time.
            holding_location: Local refrigeration or holding location label.

        Returns:
            The full admission record including admission_id, status OPEN and the permit-match
            evidence; use admission_id for identity verification, gate and completion calls.
        """
        try:
            auth_id = _req_str(authorization_id, "authorization_id")
            paper = _req_str(paper_permit_number, "paper_permit_number")
            verifier = self._require_staff(
                permit_match_verified_by_staff_id, "permit_match_verified_by_staff_id"
            )
            observed = _req_enum(observed_container_type, _CONTAINER_TYPES, "observed_container_type")
            label = _req_str(container_label_text, "container_label_text")
            death_date = _parse_date(death_date_on_permit, "death_date_on_permit")
            delivered = _req_str(delivered_by_name, "delivered_by_name")
            receiver = self._require_staff(received_by_staff_id, "received_by_staff_id")
            received = _parse_ts(received_at, "received_at")
            holding = _req_str(holding_location, "holding_location")

            now = self._now()
            if received > now:
                raise _Refusal(
                    "received_at_in_future",
                    f"received_at {_fmt_ts(received)} is after current_time {self.config.current_time}.",
                    "received_at",
                )
            authorization = self._current_authorization(auth_id)
            if authorization is None:
                raise _Refusal(
                    "unknown_authorization_id",
                    f"No cremation authorization {auth_id} has been imported; import the wire first.",
                    "authorization_id",
                )
            if authorization.record_action not in ("SUBMIT", "CORRECT"):
                raise _Refusal(
                    "authorization_withdrawn",
                    f"Authorization {auth_id} version {authorization.authorization_version} is "
                    f"{authorization.record_action}; only SUBMIT or CORRECT can authorize receipt of remains.",
                    "authorization_id",
                )
            if paper != authorization.permit_number:
                raise _Refusal(
                    "paper_permit_mismatch",
                    f"paper_permit_number {paper!r} does not match permit_number "
                    f"{authorization.permit_number!r} cited by authorization {auth_id} version "
                    f"{authorization.authorization_version}.",
                    "paper_permit_number",
                )
            if observed != authorization.container_type:
                raise _Refusal(
                    "container_type_mismatch",
                    f"observed_container_type {observed} does not match container_type "
                    f"{authorization.container_type} cited by authorization {auth_id}.",
                    "observed_container_type",
                )
            submitted = _parse_ts(authorization.submitted_at, "submitted_at")
            if received < submitted:
                raise _Refusal(
                    "received_before_authorization",
                    f"received_at {_fmt_ts(received)} precedes the authorization submitted_at "
                    f"{authorization.submitted_at}.",
                    "received_at",
                )
            received_local = _local_date(received)
            if death_date > received_local:
                raise _Refusal(
                    "invalid_death_date",
                    f"death_date_on_permit {death_date.isoformat()} is after the America/New_York receipt "
                    f"date {received_local.isoformat()}.",
                    "death_date_on_permit",
                )
            for existing in self.config.admissions.values():
                if (
                    existing.authorization_id == auth_id
                    and existing.authorization_version == authorization.authorization_version
                    and existing.status == "OPEN"
                ):
                    raise _Refusal(
                        "admission_already_open",
                        f"Admission {existing.admission_id} is already OPEN for {auth_id} version "
                        f"{authorization.authorization_version}; void it first if the delivery was wrong.",
                        "authorization_id",
                    )

            admission_id = self._next_admission_id()
            admission = RemainsAdmission(
                admission_id=admission_id,
                authorization_id=auth_id,
                authorization_version=authorization.authorization_version,
                case_ref=authorization.case_ref,
                decedent_name=authorization.decedent_name,
                received_at=_fmt_ts(received),
                delivered_by_name=delivered,
                received_by_staff_id=receiver,
                paper_permit_number=paper,
                permit_match_verified_at=_fmt_ts(received),
                permit_match_verified_by_staff_id=verifier,
                observed_container_type=observed,
                container_label_text=label,
                death_date_on_permit=death_date.isoformat(),
                holding_location=holding,
                status="OPEN",
                voided_at=None,
                void_reason=None,
                implant_cleared_at=None,
                implant_cleared_by_staff_id=None,
                implant_clearance_note=None,
            )
            self.config.admissions[admission_id] = admission
        except _Refusal as refusal:
            return refusal.payload()
        return admission.model_dump()

    @tool
    def void_remains_admission(self, admission_id: str, reason: str) -> dict:
        """Void an OPEN admission when local custody must end without a usable run.

        Marks the admission VOIDED at current_time, records the reason and voids its ACTIVE
        identity verification, which releases the metal tag for later reuse. Use it when
        authority is withdrawn, the paper permit cannot be matched, or an earlier completion
        was retired and no usable authority remains, so the remains return to the funeral home.
        A retired completion version stays readable and does not block this local closure.

        Args:
            admission_id: Local admission id from record_remains_admission.
            reason: Non-empty reason the admission is voided.

        Returns:
            Object with admission_id, status VOIDED, voided_at and void_reason; a refusal
            envelope when the admission is unknown, not OPEN, or still holds an active
            (non-retired) completion.
        """
        try:
            adm_id = _req_str(admission_id, "admission_id")
            text = _req_str(reason, "reason")
            admission = self.config.admissions.get(adm_id)
            if admission is None:
                raise _Refusal(
                    "unknown_admission_id",
                    f"No admission {adm_id} is stored; use list_remains_admissions to discover ids.",
                    "admission_id",
                )
            if admission.status != "OPEN":
                raise _Refusal(
                    "admission_not_open",
                    f"Admission {adm_id} is {admission.status}; only an OPEN admission can be voided.",
                    "admission_id",
                )
            live = self._live_completion_for(adm_id)
            if live is not None:
                raise _Refusal(
                    "admission_has_active_completion",
                    f"Admission {adm_id} is linked to active cremation {live.cremation_id} version "
                    f"{live.cremation_version}; correct or retire that completion instead of voiding the "
                    "admission.",
                    "admission_id",
                )
            admission.status = "VOIDED"
            admission.voided_at = self._now_str()
            admission.void_reason = text
            for vid, verification in list(self.config.identity_verifications.items()):
                if verification.admission_id == adm_id and verification.status == "ACTIVE":
                    self.config.identity_verifications[vid] = verification.model_copy(
                        update={"status": "VOIDED"}
                    )
        except _Refusal as refusal:
            return refusal.payload()
        return {
            "admission_id": adm_id,
            "status": "VOIDED",
            "voided_at": admission.voided_at,
            "void_reason": admission.void_reason,
        }

    @tool
    def record_identity_verification(
        self,
        admission_id: str,
        id_verification_method: Literal["TWO_PERSON_ID_CHECK", "WITNESSED_METAL_TAG"],
        primary_verifier_staff_id: str,
        second_verifier_staff_id: str,
        metal_tag_number: str,
    ) -> dict:
        """Record the two-person or witnessed metal-tag identity check for an admission.

        A later call for the same admission supersedes the previous verification with the
        next verification_version. The metal tag number must be unique across every ACTIVE or
        SUPERSEDED verification; a VOIDED verification releases its tag, and the current ACTIVE
        tag is carried on the completion wire.

        Args:
            admission_id: Local admission id from record_remains_admission.
            id_verification_method: TWO_PERSON_ID_CHECK or WITNESSED_METAL_TAG.
            primary_verifier_staff_id: First active crematory staff verifier.
            second_verifier_staff_id: Second verifier or witness; must differ from the primary.
            metal_tag_number: Metal tag number that travels with the remains through the retort.

        Returns:
            The stored verification with verification_id, verification_version,
            supersedes_version, status ACTIVE, both staff ids, tag and verified_at.
        """
        try:
            adm_id = _req_str(admission_id, "admission_id")
            method = _req_enum(id_verification_method, _ID_METHODS, "id_verification_method")
            primary = self._require_staff(primary_verifier_staff_id, "primary_verifier_staff_id")
            second = self._require_staff(second_verifier_staff_id, "second_verifier_staff_id")
            tag = _req_str(metal_tag_number, "metal_tag_number")
            admission = self.config.admissions.get(adm_id)
            if admission is None:
                raise _Refusal(
                    "unknown_admission_id",
                    f"No admission {adm_id} is stored; record the remains admission first.",
                    "admission_id",
                )
            if admission.status == "VOIDED":
                raise _Refusal(
                    "admission_voided",
                    f"Admission {adm_id} is VOIDED; record a new admission before verifying identity.",
                    "admission_id",
                )
            live = self._live_completion_for(adm_id)
            if live is not None:
                raise _Refusal(
                    "completion_already_exported",
                    f"Admission {adm_id} already has active cremation {live.cremation_id}; identity is "
                    "fixed on the exported completion.",
                    "admission_id",
                )
            if primary == second:
                raise _Refusal(
                    "verifiers_must_differ",
                    f"primary_verifier_staff_id and second_verifier_staff_id are both {primary!r}; the "
                    "two-person check needs two different staff ids.",
                    "second_verifier_staff_id",
                )
            for vid, verification in self.config.identity_verifications.items():
                if verification.status == "VOIDED":
                    continue
                if verification.metal_tag_number == tag:
                    raise _Refusal(
                        "duplicate_metal_tag_number",
                        f"metal_tag_number {tag!r} is already recorded on verification {vid} for admission "
                        f"{verification.admission_id}; a tag is reusable only after its verification is "
                        "VOIDED by voiding that admission.",
                        "metal_tag_number",
                    )
            previous_rows = self._verifications_for(adm_id)
            previous = previous_rows[-1] if previous_rows else None
            version = previous.verification_version + 1 if previous is not None else 1
            supersedes = previous.verification_version if previous is not None else None
            for vid, verification in list(self.config.identity_verifications.items()):
                if verification.admission_id == adm_id and verification.status == "ACTIVE":
                    self.config.identity_verifications[vid] = verification.model_copy(
                        update={"status": "SUPERSEDED"}
                    )
            verification_id = self._next_verification_id()
            row = IdentityVerification(
                verification_id=verification_id,
                admission_id=adm_id,
                verification_version=version,
                supersedes_version=supersedes,
                status="ACTIVE",
                id_verification_method=method,
                primary_verifier_staff_id=primary,
                second_verifier_staff_id=second,
                metal_tag_number=tag,
                verified_at=self._now_str(),
            )
            self.config.identity_verifications[verification_id] = row
        except _Refusal as refusal:
            return refusal.payload()
        return row.model_dump()

    @tool
    def record_implant_clearance(
        self,
        admission_id: str,
        cleared_by_staff_id: str,
        cleared_at: str,
        clearance_note: str,
    ) -> dict:
        """Document removal or clearance of a pacemaker or other hazardous implant.

        Only admissible when the admission's current authorization records implant_flag
        PACEMAKER or OTHER_IMPLANT; a later call before completion replaces the clearance.

        Args:
            admission_id: Admission whose authorization carries a hazardous implant flag.
            cleared_by_staff_id: Active crematory staff id documenting the removal or clearance.
            cleared_at: ISO 8601 UTC timestamp ending in Z, no later than current_time and no
                earlier than the admission received_at.
            clearance_note: Non-empty description of the removal or clearance.

        Returns:
            Object with admission_id, implant_flag and the stored implant_cleared_at,
            implant_cleared_by_staff_id and implant_clearance_note.
        """
        try:
            adm_id = _req_str(admission_id, "admission_id")
            cleared_by = self._require_staff(cleared_by_staff_id, "cleared_by_staff_id")
            cleared = _parse_ts(cleared_at, "cleared_at")
            note = _req_str(clearance_note, "clearance_note")
            admission = self.config.admissions.get(adm_id)
            if admission is None:
                raise _Refusal(
                    "unknown_admission_id",
                    f"No admission {adm_id} is stored; record the remains admission first.",
                    "admission_id",
                )
            if admission.status == "VOIDED":
                raise _Refusal(
                    "admission_voided",
                    f"Admission {adm_id} is VOIDED; record a new admission before clearing an implant.",
                    "admission_id",
                )
            live = self._live_completion_for(adm_id)
            if live is not None:
                raise _Refusal(
                    "completion_already_exported",
                    f"Admission {adm_id} already has active cremation {live.cremation_id}; clearance must "
                    "precede the exported run.",
                    "admission_id",
                )
            authorization = self._current_authorization(admission.authorization_id)
            if authorization is None:
                raise _Refusal(
                    "unknown_authorization_id",
                    f"No cremation authorization {admission.authorization_id} is stored for admission "
                    f"{adm_id}.",
                    "admission_id",
                )
            if authorization.implant_flag == "NONE":
                raise _Refusal(
                    "implant_clearance_not_required",
                    f"Authorization {authorization.authorization_id} version "
                    f"{authorization.authorization_version} records implant_flag NONE; clearance applies "
                    "only to PACEMAKER or OTHER_IMPLANT.",
                    "admission_id",
                )
            now = self._now()
            if cleared > now:
                raise _Refusal(
                    "cleared_at_in_future",
                    f"cleared_at {_fmt_ts(cleared)} is after current_time {self.config.current_time}.",
                    "cleared_at",
                )
            received = _parse_ts(admission.received_at, "received_at")
            if cleared < received:
                raise _Refusal(
                    "cleared_before_receipt",
                    f"cleared_at {_fmt_ts(cleared)} precedes the admission received_at "
                    f"{admission.received_at}.",
                    "cleared_at",
                )
            admission.implant_cleared_at = _fmt_ts(cleared)
            admission.implant_cleared_by_staff_id = cleared_by
            admission.implant_clearance_note = note
        except _Refusal as refusal:
            return refusal.payload()
        return {
            "admission_id": adm_id,
            "implant_flag": authorization.implant_flag,
            "implant_cleared_at": admission.implant_cleared_at,
            "implant_cleared_by_staff_id": admission.implant_cleared_by_staff_id,
            "implant_clearance_note": admission.implant_clearance_note,
        }

    @tool
    def get_remains_admission(self, admission_id: str) -> dict:
        """Read one admission with its identity evidence and linked completion ids.

        Args:
            admission_id: Local admission id to read.

        Returns:
            Every admission field plus current_identity_verification (or null),
            identity_verifications (all versions ascending) and completion_ids; a refusal
            envelope when the admission id is unknown.
        """
        try:
            adm_id = _req_str(admission_id, "admission_id")
            admission = self.config.admissions.get(adm_id)
            if admission is None:
                raise _Refusal(
                    "unknown_admission_id",
                    f"No admission {adm_id} is stored; use list_remains_admissions to discover ids.",
                    "admission_id",
                )
            active = self._active_verification(adm_id)
            history = self._verifications_for(adm_id)
            completion_ids = sorted(
                cid
                for cid, versions in self.config.cremations.items()
                if any(row.admission_id == adm_id for row in versions)
            )
        except _Refusal as refusal:
            return refusal.payload()
        data = admission.model_dump()
        data["current_identity_verification"] = active.model_dump() if active is not None else None
        data["identity_verifications"] = [row.model_dump() for row in history]
        data["completion_ids"] = completion_ids
        return data

    @tool
    def list_remains_admissions(
        self,
        case_ref: Optional[str] = None,
        status: Optional[Literal["OPEN", "COMPLETED", "VOIDED"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List admissions newest first, optionally filtered by case reference or status.

        Args:
            case_ref: Optional exact DEC-YYYY-NNNN case reference filter.
            status: Optional OPEN, COMPLETED or VOIDED filter.
            limit: Maximum rows to return; default 50, may be 0.
            offset: Rows to skip; default 0.

        Returns:
            Object with admissions (summaries including current_metal_tag_number), total,
            limit and offset for paging.
        """
        try:
            limit_val = _req_int(limit, "limit", minimum=0)
            offset_val = _req_int(offset, "offset", minimum=0)
            case_filter = None if case_ref is None else _req_str(case_ref, "case_ref")
            status_filter = None if status is None else _req_enum(status, _ADMISSION_STATUSES, "status")
            rows = []
            for admission in self.config.admissions.values():
                if case_filter is not None and admission.case_ref != case_filter:
                    continue
                if status_filter is not None and admission.status != status_filter:
                    continue
                rows.append(admission)
            rows.sort(
                key=lambda a: (_parse_ts(a.received_at, "received_at"), a.admission_id),
                reverse=True,
            )
            total = len(rows)
            page = rows[offset_val : offset_val + limit_val]
        except _Refusal as refusal:
            return refusal.payload()
        admissions = []
        for admission in page:
            active = self._active_verification(admission.admission_id)
            admissions.append(
                {
                    "admission_id": admission.admission_id,
                    "case_ref": admission.case_ref,
                    "decedent_name": admission.decedent_name,
                    "authorization_id": admission.authorization_id,
                    "authorization_version": admission.authorization_version,
                    "status": admission.status,
                    "received_at": admission.received_at,
                    "paper_permit_number": admission.paper_permit_number,
                    "current_metal_tag_number": (
                        active.metal_tag_number if active is not None else None
                    ),
                }
            )
        return {
            "admissions": admissions,
            "total": total,
            "limit": limit_val,
            "offset": offset_val,
        }

    # ------------------------------------------------------------------ #
    # cremation gate and completion (outbound completion wire)
    # ------------------------------------------------------------------ #
    @tool
    def preview_cremation_gate(
        self,
        admission_id: str,
        retort_id: Literal["CR-01", "CR-02"],
        started_at: str,
        completed_at: str,
    ) -> dict:
        """Check every cremation gate for a proposed retort interval without writing state.

        Reports whether the admission's authorization version is still current and usable,
        the paper permit and container matches, the metal-tag verification, implant
        clearance, the 24-hour floor measured from the permit's death date, permit validity
        on the America/New_York start date, and half-open retort availability.

        Args:
            admission_id: Local admission id to evaluate.
            retort_id: CR-01 or CR-02.
            started_at: Proposed ISO 8601 UTC run start ending in Z.
            completed_at: Proposed ISO 8601 UTC run completion ending in Z.

        Returns:
            Object with the individual gate booleans, eligible, and blocking_reasons (empty
            when eligible); a refusal envelope when the admission, retort or timestamps are
            invalid. Business blockers are reported as a successful ineligible result.
        """
        try:
            adm_id = _req_str(admission_id, "admission_id")
            retort = self._require_retort(retort_id, "retort_id")
            start = _parse_ts(started_at, "started_at")
            end = _parse_ts(completed_at, "completed_at")
            admission = self.config.admissions.get(adm_id)
            if admission is None:
                raise _Refusal(
                    "unknown_admission_id",
                    f"No admission {adm_id} is stored; use list_remains_admissions to discover ids.",
                    "admission_id",
                )
            authorization = self._current_authorization(admission.authorization_id)
            if authorization is None:
                raise _Refusal(
                    "unknown_authorization_id",
                    f"No cremation authorization {admission.authorization_id} is stored for admission "
                    f"{adm_id}.",
                    "admission_id",
                )
            blockers: List[str] = []
            authorization_action = authorization.record_action
            if authorization_action not in ("SUBMIT", "CORRECT"):
                blockers.append("authorization_withdrawn")
                authorization_current = False
            elif admission.authorization_version != authorization.authorization_version:
                blockers.append("authorization_version_stale")
                authorization_current = False
            else:
                authorization_current = True

            paper_match = admission.paper_permit_number == authorization.permit_number
            if not paper_match:
                blockers.append("paper_permit_mismatch")
            container_match = admission.observed_container_type == authorization.container_type
            if not container_match:
                blockers.append("container_type_mismatch")
            active = self._active_verification(adm_id)
            if active is None:
                blockers.append("identity_verification_missing")
            implant_required = authorization.implant_flag != "NONE"
            implant_recorded = False
            if implant_required:
                if admission.implant_cleared_at is None:
                    blockers.append("implant_clearance_required")
                else:
                    cleared = _parse_ts(admission.implant_cleared_at, "implant_cleared_at")
                    implant_recorded = cleared <= start
                    if not implant_recorded:
                        blockers.append("implant_clearance_after_start")
            valid_through = _parse_date(authorization.valid_through, "valid_through")
            death_date = _parse_date(admission.death_date_on_permit, "death_date_on_permit")
            start_local = _local_date(start)
            waiting_ok = start_local >= death_date + timedelta(days=1)
            if not waiting_ok:
                blockers.append("waiting_period_not_elapsed")
            within_validity = start_local <= valid_through
            if not within_validity:
                blockers.append("outside_permit_validity")
            interval_ok = end > start
            if not interval_ok:
                blockers.append("invalid_run_interval")
            overlap = self._overlapping_completion(retort, start, end) if interval_ok else None
            if overlap is not None:
                blockers.append("retort_unavailable")
            if admission.status == "VOIDED":
                blockers.append("admission_voided")
            if self._live_completion_for(adm_id) is not None:
                blockers.append("completion_already_exported")
        except _Refusal as refusal:
            return refusal.payload()
        return {
            "admission_id": adm_id,
            "authorization_id": admission.authorization_id,
            "authorization_version": admission.authorization_version,
            "authorization_current": authorization_current,
            "authorization_action": authorization_action,
            "paper_permit_match": paper_match,
            "container_match": container_match,
            "identity_verified": active is not None,
            "implant_clearance_required": implant_required,
            "implant_clearance_recorded": implant_recorded,
            "waiting_period_satisfied": waiting_ok,
            "within_permit_validity": within_validity,
            "retort_available": overlap is None,
            "eligible": not blockers,
            "blocking_reasons": blockers,
        }

    @tool
    def export_cremation_completion(
        self,
        admission_id: str,
        cremation_id: Optional[str] = None,
        retirement_reason: Optional[str] = None,
        retort_id: Optional[Literal["CR-01", "CR-02"]] = None,
        started_at: Optional[str] = None,
        completed_at: Optional[str] = None,
        cremains_weight_grams: Optional[int] = None,
        cremains_container_id: Optional[str] = None,
        seal_number: Optional[str] = None,
        cremains_disposition: Optional[Literal["RELEASED_TO_FUNERAL_HOME", "HELD_AT_CREMETORY"]] = None,
        crematory_operator_id: Optional[str] = None,
    ) -> dict:
        """Emit a new cremation completion, a correction version, or a retirement version.

        Omitting cremation_id creates a new cremation id and requires every run field; the
        admission must be open, its authorization version current with record_action SUBMIT
        or CORRECT, the paper permit and container matched, an ACTIVE metal-tag verification
        recorded, implants cleared before the start, the start on or before valid_through in
        America/New_York, the start on or after 00:00 local on the day after the permit's
        death date, and the retort interval free. Supplying cremation_id corrects weight,
        container, seal, disposition or operator while retort and run times stay unchanged.
        Supplying retirement_reason with cremation_id retires the completion and requires no
        run fields.

        Args:
            admission_id: Local admission from record_remains_admission.
            cremation_id: Omit to create a new id; supply to correct or retire that id.
            retirement_reason: Non-empty reason; when supplied the call writes a retirement version.
            retort_id: CR-01 or CR-02; required for a new run and for a correction.
            started_at: ISO 8601 UTC run start ending in Z; required for a new run and a correction.
            completed_at: ISO 8601 UTC run completion ending in Z; required for a new run and a correction.
            cremains_weight_grams: Integer grams greater than zero; required for a new run and a correction.
            cremains_container_id: Cremains container identifier; required for a new run and a correction.
            seal_number: Container seal number; required for a new run and a correction.
            cremains_disposition: RELEASED_TO_FUNERAL_HOME or HELD_AT_CREMETORY (required likewise).
            crematory_operator_id: Active crematory staff id that operated the retort (required likewise).

        Returns:
            Exactly the completion wire object (cremation_id, cremation_version,
            supersedes_version, retired_at, retirement_reason, authorization and permit
            citations, case_ref, retort, identity, run times, weight, container, seal,
            disposition, operator). Refusals write nothing.
        """
        try:
            adm_id = _req_str(admission_id, "admission_id")
            admission = self.config.admissions.get(adm_id)
            if admission is None:
                raise _Refusal(
                    "unknown_admission_id",
                    f"No admission {adm_id} is stored; use list_remains_admissions to discover ids.",
                    "admission_id",
                )
            now = self._now()
            cid = None if cremation_id is None else _req_str(cremation_id, "cremation_id")
            reason = None if retirement_reason is None else _req_str(retirement_reason, "retirement_reason")
            run_fields_supplied = any(
                value is not None
                for value in (
                    retort_id,
                    started_at,
                    completed_at,
                    cremains_weight_grams,
                    cremains_container_id,
                    seal_number,
                    cremains_disposition,
                    crematory_operator_id,
                )
            )
            if reason is not None:
                if cid is None:
                    raise _Refusal(
                        "missing_cremation_id",
                        "Retiring a completion requires the cremation_id to retire.",
                        "cremation_id",
                    )
                if run_fields_supplied:
                    raise _Refusal(
                        "unexpected_run_fields",
                        "A retirement version carries no run fields; supply only admission_id, "
                        "cremation_id and retirement_reason.",
                        "retirement_reason",
                    )
                new_row = self._retire_completion(admission, cid, reason, now)
            elif cid is not None:
                new_row = self._correct_completion(
                    admission,
                    cid,
                    retort_id,
                    started_at,
                    completed_at,
                    cremains_weight_grams,
                    cremains_container_id,
                    seal_number,
                    cremains_disposition,
                    crematory_operator_id,
                )
            else:
                new_row = self._create_completion(
                    admission,
                    retort_id,
                    started_at,
                    completed_at,
                    cremains_weight_grams,
                    cremains_container_id,
                    seal_number,
                    cremains_disposition,
                    crematory_operator_id,
                    now,
                )
            versions = self._completion_versions(new_row.cremation_id)
            self.config.cremations[new_row.cremation_id] = sorted(
                versions + [new_row], key=lambda c: c.cremation_version
            )
            self._sync_admission_status(admission)
        except _Refusal as refusal:
            return refusal.payload()
        return _completion_wire(new_row)

    @tool
    def get_cremation_completion(self, cremation_id: str) -> dict:
        """Read one cremation id with every completion version and its currentness.

        Args:
            cremation_id: Completion business id to read, e.g. CRM-2026-0061.

        Returns:
            Object with cremation_id, current_version, admission_id, active (current version
            not retired) and versions (ascending) each carrying every completion wire key.
        """
        try:
            cid = _req_str(cremation_id, "cremation_id")
            versions = self._completion_versions(cid)
            if not versions:
                raise _Refusal(
                    "unknown_cremation_id",
                    f"No cremation {cid} has been exported; use list_cremation_completions to discover ids.",
                    "cremation_id",
                )
            ordered = sorted(versions, key=lambda c: c.cremation_version)
        except _Refusal as refusal:
            return refusal.payload()
        current = ordered[-1]
        return {
            "cremation_id": cid,
            "current_version": current.cremation_version,
            "admission_id": current.admission_id,
            "active": current.retired_at is None,
            "versions": [_completion_wire(row) for row in ordered],
        }

    @tool
    def list_cremation_completions(
        self,
        case_ref: Optional[str] = None,
        active_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List the current version of each completion, newest run first.

        Args:
            case_ref: Optional exact DEC-YYYY-NNNN case reference filter.
            active_only: When true, return only current versions that are not retired.
            limit: Maximum rows to return; default 50, may be 0.
            offset: Rows to skip; default 0.

        Returns:
            Object with completions (current-version rows including admission_id and the
            retirement fields), total, limit and offset for paging.
        """
        try:
            limit_val = _req_int(limit, "limit", minimum=0)
            offset_val = _req_int(offset, "offset", minimum=0)
            case_filter = None if case_ref is None else _req_str(case_ref, "case_ref")
            if not isinstance(active_only, bool):
                raise _Refusal(
                    "invalid_argument",
                    f"active_only must be a boolean; received {type(active_only).__name__}.",
                    "active_only",
                )
            rows = []
            for versions in self.config.cremations.values():
                if not versions:
                    continue
                current = max(versions, key=lambda c: c.cremation_version)
                if case_filter is not None and current.case_ref != case_filter:
                    continue
                if active_only and current.retired_at is not None:
                    continue
                rows.append(current)
            rows.sort(
                key=lambda c: (_parse_ts(c.completed_at, "completed_at"), c.cremation_id),
                reverse=True,
            )
            total = len(rows)
            page = rows[offset_val : offset_val + limit_val]
        except _Refusal as refusal:
            return refusal.payload()
        return {
            "completions": [
                {
                    "cremation_id": row.cremation_id,
                    "cremation_version": row.cremation_version,
                    "case_ref": row.case_ref,
                    "authorization_id": row.authorization_id,
                    "authorization_version": row.authorization_version,
                    "permit_id": row.permit_id,
                    "permit_version": row.permit_version,
                    "retort_id": row.retort_id,
                    "started_at": row.started_at,
                    "completed_at": row.completed_at,
                    "cremains_weight_grams": row.cremains_weight_grams,
                    "retired_at": row.retired_at,
                    "retirement_reason": row.retirement_reason,
                    "admission_id": row.admission_id,
                }
                for row in page
            ],
            "total": total,
            "limit": limit_val,
            "offset": offset_val,
        }

    # ------------------------------------------------------------------ #
    # outbound filing wire to the county registrar
    # ------------------------------------------------------------------ #
    @tool
    def export_cremation_record(
        self,
        cremation_id: str,
        filed_by_staff_id: str,
        filing_id: Optional[str] = None,
    ) -> dict:
        """Emit a new cremation-record filing, or the next version of an existing filing.

        The cited completion must be the current non-retired version; permit id/version,
        case_ref, cremated_at, retort and weight are derived from it and filed_at is
        current_time, which must not precede the completion.

        Args:
            cremation_id: Current active completion id to cite, e.g. CRM-2026-0061.
            filed_by_staff_id: Active crematory staff id filing the record.
            filing_id: Omit to create a new filing id; supply to write the next filing_version
                of that filing, which may re-cite a corrected or reissued active completion.

        Returns:
            Exactly the filing wire object (filing_id, filing_version, supersedes_version,
            cited cremation id/version, permit id/version, case_ref, cremated_at, retort,
            weight, filed_by_staff_id, filed_at); refusals write nothing.
        """
        try:
            cid = _req_str(cremation_id, "cremation_id")
            filer = self._require_staff(filed_by_staff_id, "filed_by_staff_id")
            fid = None if filing_id is None else _req_str(filing_id, "filing_id")
            now = self._now()
            current = self._current_completion(cid)
            if current is None:
                raise _Refusal(
                    "unknown_cremation_id",
                    f"No cremation {cid} has been exported; export the completion first.",
                    "cremation_id",
                )
            if current.retired_at is not None:
                raise _Refusal(
                    "cremation_retired",
                    f"Cremation {cid} version {current.cremation_version} was retired at "
                    f"{current.retired_at} and cannot be cited by a new filing; cite the active "
                    "replacement cremation id.",
                    "cremation_id",
                )
            completed = _parse_ts(current.completed_at, "completed_at")
            if now < completed:
                raise _Refusal(
                    "filed_before_completion",
                    f"current_time {self.config.current_time} precedes the cited completion's completed_at "
                    f"{current.completed_at}.",
                    "cremation_id",
                )
            filed_at = _fmt_ts(now)
            if fid is None:
                fid = self._next_filing_id()
                row = CremationRecordFiling(
                    filing_id=fid,
                    filing_version=1,
                    supersedes_version=None,
                    cremation_id=cid,
                    cremation_version=current.cremation_version,
                    permit_id=current.permit_id,
                    permit_version=current.permit_version,
                    case_ref=current.case_ref,
                    cremated_at=current.completed_at,
                    retort_id=current.retort_id,
                    cremains_weight_grams=current.cremains_weight_grams,
                    filed_by_staff_id=filer,
                    filed_at=filed_at,
                )
                self.config.filings[fid] = [row]
            else:
                existing = self._current_filing(fid)
                if existing is None:
                    raise _Refusal(
                        "unknown_filing_id",
                        f"No filing {fid} is stored; omit filing_id to create a new filing.",
                        "filing_id",
                    )
                if existing.case_ref != current.case_ref:
                    raise _Refusal(
                        "case_ref_changed",
                        f"Filing {fid} books case {existing.case_ref} but cremation {cid} now cites "
                        f"{current.case_ref}; a filing revision must keep the same case_ref and cite a "
                        "completion for that case.",
                        "cremation_id",
                    )
                unchanged = (
                    existing.cremation_id == cid
                    and existing.cremation_version == current.cremation_version
                    and existing.permit_id == current.permit_id
                    and existing.permit_version == current.permit_version
                    and existing.cremated_at == current.completed_at
                    and existing.retort_id == current.retort_id
                    and existing.cremains_weight_grams == current.cremains_weight_grams
                )
                if unchanged:
                    raise _Refusal(
                        "no_change",
                        f"Filing {fid} version {existing.filing_version} already cites cremation {cid} "
                        f"version {current.cremation_version} with those values; a new filing_version must "
                        "re-cite a different current active completion version.",
                        "filing_id",
                    )
                versions = self._filing_versions(fid)
                row = CremationRecordFiling(
                    filing_id=fid,
                    filing_version=existing.filing_version + 1,
                    supersedes_version=existing.filing_version,
                    cremation_id=cid,
                    cremation_version=current.cremation_version,
                    permit_id=current.permit_id,
                    permit_version=current.permit_version,
                    case_ref=current.case_ref,
                    cremated_at=current.completed_at,
                    retort_id=current.retort_id,
                    cremains_weight_grams=current.cremains_weight_grams,
                    filed_by_staff_id=filer,
                    filed_at=filed_at,
                )
                self.config.filings[fid] = sorted(
                    versions + [row], key=lambda f: f.filing_version
                )
        except _Refusal as refusal:
            return refusal.payload()
        return row.model_dump()

    @tool
    def get_cremation_record(self, filing_id: str) -> dict:
        """Read one filing id with every filing version and a computed staleness flag.

        Args:
            filing_id: Filing business id to read, e.g. CF-2026-0033.

        Returns:
            Object with filing_id, current_version, stale (true when the current filing no
            longer cites the current non-retired completion version), stale_reason, and
            versions (ascending) carrying every filing wire key.
        """
        try:
            fid = _req_str(filing_id, "filing_id")
            versions = self._filing_versions(fid)
            if not versions:
                raise _Refusal(
                    "unknown_filing_id",
                    f"No filing {fid} is stored; use list_cremation_records to discover ids.",
                    "filing_id",
                )
            ordered = sorted(versions, key=lambda f: f.filing_version)
        except _Refusal as refusal:
            return refusal.payload()
        current = ordered[-1]
        stale, stale_reason = self._staleness(current)
        return {
            "filing_id": fid,
            "current_version": current.filing_version,
            "stale": stale,
            "stale_reason": stale_reason,
            "versions": [row.model_dump() for row in ordered],
        }

    @tool
    def list_cremation_records(
        self,
        case_ref: Optional[str] = None,
        permit_id: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List the current version of each cremation-record filing with its staleness.

        Args:
            case_ref: Optional exact DEC-YYYY-NNNN case reference filter.
            permit_id: Optional exact permit id filter.
            limit: Maximum rows to return; default 50, may be 0.
            offset: Rows to skip; default 0.

        Returns:
            Object with filings (current-version rows including a computed stale flag), total,
            limit and offset for paging.
        """
        try:
            limit_val = _req_int(limit, "limit", minimum=0)
            offset_val = _req_int(offset, "offset", minimum=0)
            case_filter = None if case_ref is None else _req_str(case_ref, "case_ref")
            permit_filter = None if permit_id is None else _req_str(permit_id, "permit_id")
            rows = []
            for versions in self.config.filings.values():
                if not versions:
                    continue
                current = max(versions, key=lambda f: f.filing_version)
                if case_filter is not None and current.case_ref != case_filter:
                    continue
                if permit_filter is not None and current.permit_id != permit_filter:
                    continue
                rows.append(current)
            rows.sort(
                key=lambda f: (_parse_ts(f.filed_at, "filed_at"), f.filing_id),
                reverse=True,
            )
            total = len(rows)
            page = rows[offset_val : offset_val + limit_val]
        except _Refusal as refusal:
            return refusal.payload()
        filings = []
        for row in page:
            stale, _reason = self._staleness(row)
            filings.append(
                {
                    "filing_id": row.filing_id,
                    "filing_version": row.filing_version,
                    "case_ref": row.case_ref,
                    "cremation_id": row.cremation_id,
                    "cremation_version": row.cremation_version,
                    "permit_id": row.permit_id,
                    "permit_version": row.permit_version,
                    "cremated_at": row.cremated_at,
                    "retort_id": row.retort_id,
                    "cremains_weight_grams": row.cremains_weight_grams,
                    "filed_at": row.filed_at,
                    "stale": stale,
                }
            )
        return {
            "filings": filings,
            "total": total,
            "limit": limit_val,
            "offset": offset_val,
        }

    @tool
    def list_reference_data(self) -> dict:
        """List the local facility, retort and staff references used by every operation.

        Returns:
            Object with facilities, retorts and staff arrays; every staff_id parameter and
            retort_id value in this console must come from these rows.
        """
        return {
            "facilities": [
                self.config.facilities[key].model_dump() for key in sorted(self.config.facilities)
            ],
            "retorts": [self.config.retorts[key].model_dump() for key in sorted(self.config.retorts)],
            "staff": [self.config.staff[key].model_dump() for key in sorted(self.config.staff)],
        }


DATABASE_SCHEMA = [
    ReceivedCremationAuthorization,
    RemainsAdmission,
    IdentityVerification,
    CremationCompletion,
    CremationRecordFiling,
    Retort,
    CrematoryStaff,
    FacilityReference,
    MainModel,
]

TOOL_CLASS = GreenMountainCrematory
