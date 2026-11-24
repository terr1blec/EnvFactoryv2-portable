"""Clarke County Building Department - permit-review workspace for Athens Solarize 2026.

One Pydantic v2 state module plus one tool class.  The department imports
versioned structural reviews and permit applications from its peers, runs a
read-only preflight against local site / scope / license references, and issues
its own versioned permit decisions to the contractor, the electrical inspection
agency and the utility.
"""

import hashlib
import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from math import isfinite
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - tzdata is normally available
    from zoneinfo import ZoneInfo

    _EASTERN = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    _EASTERN = timezone(timedelta(hours=-5))

JURISDICTION_ID = "GA-CC-ATH"
JURISDICTION_NAME = "Clarke County Building Department"
PROGRAM_ID = "ATH-SOLAR-2026"
RECIPIENTS = (
    "AthensSolarWorks",
    "PiedmontElectricalInspection",
    "NorthGeorgiaElectric",
)

REVIEW_STATUSES = ("ACCEPTED", "REINFORCEMENT_REQUIRED", "REJECTED", "WITHDRAWN")
FRAMING_RESULTS = ("ADEQUATE", "REINFORCEMENT_REQUIRED", "NOT_ASSESSABLE")
APPLICATION_STATUSES = ("SUBMITTED", "WITHDRAWN")
SCOPES = ("ROOFTOP_SOLAR_PV", "ROOFTOP_SOLAR_PV_WITH_STORAGE")
DECISION_STATUSES = (
    "APPROVED",
    "APPROVED_WITH_CONDITIONS",
    "DENIED",
    "WITHDRAWN",
    "EXPIRED",
)
APPROVAL_STATUSES = ("APPROVED", "APPROVED_WITH_CONDITIONS")

DenialCode = Literal[
    "STRUCTURAL_REVIEW_MISSING",
    "STRUCTURAL_REVIEW_NOT_CURRENT",
    "STRUCTURAL_REVIEW_NOT_ACCEPTED",
    "STRUCTURAL_REVIEW_EXPIRED",
    "ELECTRICAL_LICENSE_INACTIVE",
    "SITE_OR_SCOPE_NOT_ALLOWED",
    "APPLICATION_WITHDRAWN_OR_SUPERSEDED",
    "SIZE_EXCEEDS_APPLICATION",
    "INVALID_TIME_OR_EXPIRY",
    "SUBJECT_CHANGE_WITHOUT_WITHDRAWAL",
    "APPLICATION_INCOMPLETE",
]

DENIAL_CODES = (
    "STRUCTURAL_REVIEW_MISSING",
    "STRUCTURAL_REVIEW_NOT_CURRENT",
    "STRUCTURAL_REVIEW_NOT_ACCEPTED",
    "STRUCTURAL_REVIEW_EXPIRED",
    "ELECTRICAL_LICENSE_INACTIVE",
    "SITE_OR_SCOPE_NOT_ALLOWED",
    "APPLICATION_WITHDRAWN_OR_SUPERSEDED",
    "SIZE_EXCEEDS_APPLICATION",
    "INVALID_TIME_OR_EXPIRY",
    "SUBJECT_CHANGE_WITHOUT_WITHDRAWAL",
    "APPLICATION_INCOMPLETE",
)

WITHDRAWAL_CODES = (
    "APPLICATION_WITHDRAWN_OR_SUPERSEDED",
    "STRUCTURAL_REVIEW_NOT_CURRENT",
    "STRUCTURAL_REVIEW_NOT_ACCEPTED",
)


# ---------------------------------------------------------------------------
# small pure helpers
# ---------------------------------------------------------------------------
def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    """Return the native refusal envelope."""
    return {"success": False, "error": {"code": code, "message": message, "field": field}}


def _parse_ts(value):
    """Parse an ISO-8601 timestamp into an aware UTC datetime, or None."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def _parse_date(value):
    """Parse a strict YYYY-MM-DD calendar date, or None."""
    if not isinstance(value, str) or len(value) != 10 or value[4] != "-" or value[7] != "-":
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _local_date(moment: datetime) -> date:
    """Calendar date in America/New_York for an aware datetime."""
    return moment.astimezone(_EASTERN).date()


def _finite_number(value):
    """Return a finite float for a JSON number, else None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if not isfinite(number):
        return None
    return number


def _dec(value) -> Decimal:
    """Decimal view of a JSON number, avoiding binary-float drift in compares."""
    return Decimal(str(value))


def _nonempty_str(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _normalize_conditions(value):
    """Return (ok, value) for a string / array-of-strings / null conditions field."""
    if value is None:
        return True, None
    if isinstance(value, str):
        return True, value
    if isinstance(value, list):
        if all(isinstance(item, str) for item in value):
            return True, list(value)
        return False, None
    return False, None


def _conditions_empty(value) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, list):
        return len(value) == 0 or all(isinstance(i, str) and not i.strip() for i in value)
    return True


def _payload_hash(payload: dict) -> str:
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str)
    return "sha256:" + hashlib.sha256(blob.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# state models
# ---------------------------------------------------------------------------
class SiteReference(BaseModel):
    site_id: str = Field(description="Site key, e.g. SITE-ATH-118.")
    site_name: str = Field(description="Site name used on permit records.")
    site_address: str = Field(description="Street address of the permitted site.")
    jurisdiction_id: str = Field(description="Issuing permit authority, GA-CC-ATH.")
    jurisdiction_name: str = Field(description="Name of the issuing permit authority.")
    program_id: str = Field(description="Enrolled rooftop-solar program, ATH-SOLAR-2026.")
    timezone: str = Field(description="IANA time zone used for every calendar-date comparison.")
    building_type: Literal["COMMERCIAL_LOW_RISE", "RESIDENTIAL", "MIXED_USE"] = Field(
        description="Recorded building class of the site."
    )
    roof_material: Literal["STANDING_SEAM_METAL", "ASPHALT_SHINGLE", "TPO_MEMBRANE", "OTHER"] = Field(
        description="Recorded roof material of the site."
    )
    allowed_scopes: List[Literal["ROOFTOP_SOLAR_PV", "ROOFTOP_SOLAR_PV_WITH_STORAGE"]] = Field(
        default_factory=list,
        description="Permit scopes locally eligible at this site.",
    )
    structural_firm_id: str = Field(description="Structural review firm, PS-GA-0031.")
    inspection_agency_id: str = Field(description="Inspection agency recipient, PEI-GA-0142.")
    utility_id: str = Field(description="Utility recipient, NGE-ATH-01.")
    feeder_id: str = Field(description="Local distribution feeder reference, ATH-FDR-12.")


class LicenseCredential(BaseModel):
    license_id: str = Field(description="License key, e.g. GA-EC-11842.")
    holder: str = Field(description="License holder name.")
    license_type: Literal["ELECTRICAL_CONTRACTOR", "PROFESSIONAL_ENGINEER"] = Field(
        description="Credential class held by the holder."
    )
    status: Literal["ACTIVE", "INACTIVE"] = Field(description="Local credential status snapshot.")
    expires_on: str = Field(description="Local expiry date YYYY-MM-DD, valid through that date inclusive.")


class DenialReasonCode(BaseModel):
    code: DenialCode = Field(description="Local reason code recorded on a DENIED or WITHDRAWN permit version.")
    applies_to: List[Literal["DENIED", "WITHDRAWN"]] = Field(
        default_factory=list,
        description="Permit statuses this local reason code may accompany.",
    )
    description: str = Field(description="What evidence condition the code names.")


class StructuralReviewVersion(BaseModel):
    project_id: str = Field(description="Shared project key, e.g. SOL-2026-0042.")
    site_id: str = Field(description="Shared site key, e.g. SITE-ATH-118.")
    review_id: str = Field(description="Engineer's stable review identifier, preserved verbatim.")
    review_version: int = Field(ge=1, description="Version of this review_id, starting at 1.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately prior review_version of the same review_id; null only on version 1."
    )
    status: Literal["ACCEPTED", "REINFORCEMENT_REQUIRED", "REJECTED", "WITHDRAWN"] = Field(
        description="Review outcome; WITHDRAWN is a terminal tombstone version."
    )
    request_id: str = Field(description="Structural-review request identifier the engineer reviewed.")
    request_version: int = Field(ge=1, description="Version of that structural-review request.")
    roof_framing_result: Literal["ADEQUATE", "REINFORCEMENT_REQUIRED", "NOT_ASSESSABLE"] = Field(
        description="Engineer's roof framing result."
    )
    max_allowed_dead_load_psf: Optional[float] = Field(
        default=None, description="Engineer's published allowable dead load in psf; null when not assessed."
    )
    required_reinforcement: Optional[str] = Field(
        default=None, description="Engineer's reinforcement description; null when none."
    )
    conditions: Optional[Union[str, List[str]]] = Field(
        default=None, description="Engineer's conditions as a string or array of strings; null when none."
    )
    reviewed_at: str = Field(description="ISO-8601 UTC review event, preserved verbatim from the wire.")
    engineer_license: str = Field(description="Sealing professional-engineer license asserted on the review.")
    expires_on: Optional[str] = Field(
        default=None, description="Reliance expiry date YYYY-MM-DD; null when no date applies."
    )


class PermitApplicationVersion(BaseModel):
    project_id: str = Field(description="Shared project key, preserved from the wire.")
    application_id: str = Field(description="Contractor's stable application identifier, preserved verbatim.")
    application_version: int = Field(ge=1, description="Version of this application_id, starting at 1.")
    supersedes_version: Optional[int] = Field(
        default=None,
        description="Immediately prior application_version of the same application_id; null only on version 1.",
    )
    status: Literal["SUBMITTED", "WITHDRAWN"] = Field(
        description="Application status; WITHDRAWN is a terminal tombstone version."
    )
    site_id: str = Field(description="Shared site key, e.g. SITE-ATH-118.")
    scope: Literal["ROOFTOP_SOLAR_PV", "ROOFTOP_SOLAR_PV_WITH_STORAGE"] = Field(
        description="Permit scope applied for."
    )
    system_size_kw_dc: float = Field(description="Applied DC size in decimal kilowatts.")
    system_size_kw_ac: float = Field(description="Applied AC size in decimal kilowatts.")
    module_count: int = Field(description="Number of modules in the applied design.")
    inverter_model: str = Field(description="Inverter model of the applied design.")
    structural_review_id: str = Field(description="Exact structural review the applicant relies on.")
    structural_review_version: int = Field(ge=1, description="Exact structural review version relied on.")
    electrical_contractor_license: str = Field(description="Georgia electrical-contractor license asserted by the applicant.")
    submitted_at: str = Field(description="ISO-8601 UTC submission event, preserved verbatim from the wire.")
    contact_email: str = Field(description="Permit contact email asserted by the applicant.")
    notes: Optional[str] = Field(default=None, description="Applicant notes; null when none.")


class ReviewBasis(BaseModel):
    review_id: Optional[str] = Field(default=None, description="Structural review identifier used as evidence.")
    review_version: Optional[int] = Field(default=None, description="Exact structural review version used as evidence.")
    request_id: Optional[str] = Field(default=None, description="Structural-review request identifier recorded on that review.")
    request_version: Optional[int] = Field(default=None, description="Version of that structural-review request.")
    application_payload_hash: str = Field(default="", description="sha256 hash of the cited application version payload.")


class PermitDecisionVersion(BaseModel):
    project_id: str = Field(description="Shared project key, derived from the cited application version.")
    application_id: str = Field(description="Cited application identifier.")
    application_version: int = Field(ge=1, description="Exact cited application version.")
    permit_id: str = Field(description="Department permit identifier, stable across versions.")
    permit_version: int = Field(ge=1, description="Sequential version of this permit_id, starting at 1.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately prior permit_version of the same permit_id; null only on version 1."
    )
    status: Literal["APPROVED", "APPROVED_WITH_CONDITIONS", "DENIED", "WITHDRAWN", "EXPIRED"] = Field(
        description="Permit decision status."
    )
    site_id: str = Field(description="Shared site key, derived from the cited application version.")
    scope: Literal["ROOFTOP_SOLAR_PV", "ROOFTOP_SOLAR_PV_WITH_STORAGE"] = Field(
        description="Permit scope, derived from the cited application version."
    )
    approved_system_size_kw_dc: Optional[float] = Field(
        default=None, description="Approved DC size in kW; null for DENIED, WITHDRAWN and EXPIRED."
    )
    approved_system_size_kw_ac: Optional[float] = Field(
        default=None, description="Approved AC size in kW; null for DENIED, WITHDRAWN and EXPIRED."
    )
    conditions: Optional[Union[str, List[str]]] = Field(
        default=None, description="Approval conditions as a string or array of strings; null when none."
    )
    issued_at: str = Field(description="ISO-8601 UTC decision event, preserved verbatim from the caller.")
    expires_on: Optional[str] = Field(
        default=None, description="Permit expiry date YYYY-MM-DD, valid through that date inclusive; null when no date applies."
    )
    denial_reason_code: Optional[DenialCode] = Field(
        default=None, description="Local, non-wire reason code for DENIED and WITHDRAWN versions."
    )
    review_basis: ReviewBasis = Field(
        default_factory=ReviewBasis, description="Local exact evidence basis used for this version."
    )


class PermitTransmission(BaseModel):
    permit_id: str = Field(description="Permit identifier of the transmitted version.")
    permit_version: int = Field(ge=1, description="Exact permit version transmitted.")
    recipient: Literal[
        "AthensSolarWorks", "PiedmontElectricalInspection", "NorthGeorgiaElectric"
    ] = Field(description="Recipient of the permit-decision payload.")
    sent_at: str = Field(description="ISO-8601 UTC time of the most recent send for this row.")
    retransmission_count: int = Field(default=0, ge=0, description="Number of retransmits after the initial send.")
    send_result: Literal["DELIVERED", "FAILED"] = Field(
        default="DELIVERED", description="Sender-side outcome of the most recent send."
    )
    payload_hash: str = Field(description="Hash of the exact stored permit payload, proving an unchanged retransmit.")


def _default_sites() -> Dict[str, SiteReference]:
    site = SiteReference(
        site_id="SITE-ATH-118",
        site_name="Holly Hill Professional Center",
        site_address="118 Holly Hill Drive, Athens, GA 30605",
        jurisdiction_id=JURISDICTION_ID,
        jurisdiction_name=JURISDICTION_NAME,
        program_id=PROGRAM_ID,
        timezone="America/New_York",
        building_type="COMMERCIAL_LOW_RISE",
        roof_material="STANDING_SEAM_METAL",
        allowed_scopes=["ROOFTOP_SOLAR_PV", "ROOFTOP_SOLAR_PV_WITH_STORAGE"],
        structural_firm_id="PS-GA-0031",
        inspection_agency_id="PEI-GA-0142",
        utility_id="NGE-ATH-01",
        feeder_id="ATH-FDR-12",
    )
    return {site.site_id: site}


def _default_credentials() -> Dict[str, LicenseCredential]:
    rows = [
        LicenseCredential(
            license_id="GA-EC-11842",
            holder="AthensSolarWorks",
            license_type="ELECTRICAL_CONTRACTOR",
            status="ACTIVE",
            expires_on="2027-03-31",
        ),
        LicenseCredential(
            license_id="GA-PE-041827",
            holder="Piedmont Structural Engineering",
            license_type="PROFESSIONAL_ENGINEER",
            status="ACTIVE",
            expires_on="2027-01-31",
        ),
    ]
    return {row.license_id: row for row in rows}


def _default_denial_codes() -> Dict[str, DenialReasonCode]:
    rows = [
        ("STRUCTURAL_REVIEW_MISSING", ["DENIED"], "Application cites a review not received."),
        ("STRUCTURAL_REVIEW_NOT_CURRENT", ["DENIED", "WITHDRAWN"], "Cited review is superseded or tombstoned."),
        ("STRUCTURAL_REVIEW_NOT_ACCEPTED", ["DENIED", "WITHDRAWN"], "Review is not ACCEPTED and ADEQUATE."),
        ("STRUCTURAL_REVIEW_EXPIRED", ["DENIED"], "Reliance expiry of the cited review has passed."),
        ("ELECTRICAL_LICENSE_INACTIVE", ["DENIED"], "License unknown, inactive or expired at decision time."),
        ("SITE_OR_SCOPE_NOT_ALLOWED", ["DENIED"], "Site outside jurisdiction/program or scope not allowed."),
        ("APPLICATION_WITHDRAWN_OR_SUPERSEDED", ["DENIED", "WITHDRAWN"], "Application is not current or is WITHDRAWN."),
        ("SIZE_EXCEEDS_APPLICATION", ["DENIED"], "Approved size exceeds applied size or is non-positive."),
        ("INVALID_TIME_OR_EXPIRY", ["DENIED"], "Future event, bad ordering or bad approval expiry."),
        ("SUBJECT_CHANGE_WITHOUT_WITHDRAWAL", ["DENIED"], "Site/project changed without a terminal withdrawn predecessor."),
        ("APPLICATION_INCOMPLETE", ["DENIED"], "Application lacks a positive module count, inverter model or contact email."),
    ]
    return {
        code: DenialReasonCode(code=code, applies_to=applies_to, description=description)
        for code, applies_to, description in rows
    }


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-05-04T13:00:00+00:00",
        description="ISO-8601 UTC clock the department reads 'now' from; runtime-owned.",
    )
    sites: Dict[str, SiteReference] = Field(
        default_factory=_default_sites, description="Local site/program/authority reference rows keyed by site_id."
    )
    license_credentials: Dict[str, LicenseCredential] = Field(
        default_factory=_default_credentials, description="Local credential snapshot keyed by license_id."
    )
    denial_reason_codes: Dict[str, DenialReasonCode] = Field(
        default_factory=_default_denial_codes, description="Local closed set of denial/withdrawal reason codes keyed by code."
    )
    structural_reviews: Dict[str, StructuralReviewVersion] = Field(
        default_factory=dict, description="Received structural review versions keyed by '<review_id>#<review_version>'."
    )
    permit_applications: Dict[str, PermitApplicationVersion] = Field(
        default_factory=dict,
        description="Received permit application versions keyed by '<application_id>#<application_version>'.",
    )
    permit_decisions: Dict[str, PermitDecisionVersion] = Field(
        default_factory=dict,
        description="Issued permit decision versions keyed by '<permit_id>#<permit_version>'.",
    )
    permit_transmissions: Dict[str, PermitTransmission] = Field(
        default_factory=dict,
        description="Per-recipient delivery rows keyed by '<permit_id>#<permit_version>#<recipient>'.",
    )


AUTHORING_POLICY = {
    "seed": ["/sites", "/license_credentials", "/denial_reason_codes"],
    "advance": ["/structural_reviews", "/permit_applications"],
    "protected": [
        "/sites/*/site_id",
        "/sites/*/jurisdiction_id",
        "/sites/*/program_id",
        "/license_credentials/*/license_id",
        "/denial_reason_codes/*/code",
    ],
    "collections": {
        "/sites": {"key": "site_id"},
        "/license_credentials": {"key": "license_id"},
        "/denial_reason_codes": {"key": "code"},
    },
}


def _validate_version_chains(state: dict, collection: str, id_field: str, version_field: str) -> None:
    rows = state.get(collection) or {}
    groups: Dict[str, List[dict]] = {}
    for row in rows.values():
        groups.setdefault(row[id_field], []).append(row)
    for doc_id, versions in groups.items():
        versions.sort(key=lambda r: r[version_field])
        previous = None
        for row in versions:
            version = row[version_field]
            supersedes = row.get("supersedes_version")
            if version == 1:
                if supersedes is not None:
                    raise ValueError(
                        "%s/%s version 1: supersedes_version must be null, got %r."
                        % (collection, doc_id, supersedes)
                    )
            else:
                expected = version - 1
                if supersedes != expected:
                    raise ValueError(
                        "%s/%s version %s: supersedes_version must be %s, got %r."
                        % (collection, doc_id, version, expected, supersedes)
                    )
                if previous is None or previous[version_field] != expected:
                    raise ValueError(
                        "%s/%s version %s: predecessor version %s must exist."
                        % (collection, doc_id, version, expected)
                    )
                if (row["project_id"], row["site_id"]) != (
                    previous["project_id"],
                    previous["site_id"],
                ) and previous.get("status") != "WITHDRAWN":
                    raise ValueError(
                        "%s/%s version %s: project_id/site_id may change only when predecessor "
                        "version %s is WITHDRAWN; predecessor status is %r."
                        % (collection, doc_id, version, expected, previous.get("status"))
                    )
            previous = row


def _validate_decision_history(state: dict) -> None:
    decisions = state.get("permit_decisions") or {}
    applications = state.get("permit_applications") or {}
    groups: Dict[str, List[dict]] = {}
    for row in decisions.values():
        groups.setdefault(row["permit_id"], []).append(row)
    for permit_id, versions in groups.items():
        versions.sort(key=lambda r: r["permit_version"])
        for index, row in enumerate(versions):
            version = row["permit_version"]
            expected_supersedes = None if version == 1 else version - 1
            if row.get("supersedes_version") != expected_supersedes:
                raise ValueError(
                    "permit_decisions/%s version %s: supersedes_version must be %r."
                    % (permit_id, version, expected_supersedes)
                )
            if version != index + 1:
                raise ValueError(
                    "permit_decisions/%s: permit_version %s leaves a gap; accepted versions are 1..%s."
                    % (permit_id, version, index + 1)
                )
            app_key = "%s#%s" % (row["application_id"], row["application_version"])
            if app_key not in applications:
                raise ValueError(
                    "permit_decisions/%s version %s: cites application %s version %s which is not "
                    "stored; import that application version first."
                    % (permit_id, version, row["application_id"], row["application_version"])
                )
    transmissions = state.get("permit_transmissions") or {}
    for key, row in transmissions.items():
        decision_key = "%s#%s" % (row["permit_id"], row["permit_version"])
        if decision_key not in decisions:
            raise ValueError(
                "permit_transmissions/%s: decision %s version %s does not exist."
                % (key, row["permit_id"], row["permit_version"])
            )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authoring edits that would break the department's record invariants."""
    _validate_version_chains(after, "structural_reviews", "review_id", "review_version")
    _validate_version_chains(after, "permit_applications", "application_id", "application_version")
    _validate_decision_history(after)


def _review_wire(review: StructuralReviewVersion) -> dict:
    return review.model_dump()


def _application_wire(application: PermitApplicationVersion) -> dict:
    return application.model_dump()


def _decision_wire(decision: PermitDecisionVersion) -> dict:
    return {
        "project_id": decision.project_id,
        "application_id": decision.application_id,
        "application_version": decision.application_version,
        "permit_id": decision.permit_id,
        "permit_version": decision.permit_version,
        "supersedes_version": decision.supersedes_version,
        "status": decision.status,
        "site_id": decision.site_id,
        "scope": decision.scope,
        "approved_system_size_kw_dc": decision.approved_system_size_kw_dc,
        "approved_system_size_kw_ac": decision.approved_system_size_kw_ac,
        "conditions": decision.conditions,
        "issued_at": decision.issued_at,
        "expires_on": decision.expires_on,
    }


class ClarkeCountyBuilding:
    """Clarke County Building Department permit-review workspace."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------
    # internals
    # ------------------------------------------------------------------
    @staticmethod
    def _review_key(review_id: str, version: int) -> str:
        return "%s#%s" % (review_id, version)

    @staticmethod
    def _app_key(application_id: str, version: int) -> str:
        return "%s#%s" % (application_id, version)

    @staticmethod
    def _decision_key(permit_id: str, version: int) -> str:
        return "%s#%s" % (permit_id, version)

    @staticmethod
    def _transmission_key(permit_id: str, version: int, recipient: str) -> str:
        return "%s#%s#%s" % (permit_id, version, recipient)

    def _now_dt(self) -> datetime:
        parsed = _parse_ts(self.config.current_time)
        if parsed is None:
            return datetime(2026, 5, 4, 13, 0, tzinfo=timezone.utc)
        return parsed

    def _review_current(self, review: StructuralReviewVersion) -> bool:
        versions = [
            row.review_version
            for row in self.config.structural_reviews.values()
            if row.review_id == review.review_id
        ]
        if not versions:
            return False
        return review.review_version == max(versions) and review.status != "WITHDRAWN"

    def _application_current(self, application: PermitApplicationVersion) -> bool:
        versions = [
            row.application_version
            for row in self.config.permit_applications.values()
            if row.application_id == application.application_id
        ]
        if not versions:
            return False
        return application.application_version == max(versions) and application.status != "WITHDRAWN"

    def _permit_current(self, decision: PermitDecisionVersion) -> bool:
        versions = [
            row.permit_version
            for row in self.config.permit_decisions.values()
            if row.permit_id == decision.permit_id
        ]
        if not versions:
            return False
        return (
            decision.permit_version == max(versions)
            and decision.status not in ("WITHDRAWN", "EXPIRED")
        )

    def _permit_prior(self, permit_id: str):
        versions = [
            row for row in self.config.permit_decisions.values() if row.permit_id == permit_id
        ]
        if not versions:
            return None
        return max(versions, key=lambda row: row.permit_version)

    def _application_permit(self, application_id: str):
        rows = [
            row
            for row in self.config.permit_decisions.values()
            if row.application_id == application_id
        ]
        if not rows:
            return None, None
        by_permit: Dict[str, List[PermitDecisionVersion]] = {}
        for row in rows:
            by_permit.setdefault(row.permit_id, []).append(row)
        permit_id = sorted(
            by_permit,
            key=lambda pid: (max(r.permit_version for r in by_permit[pid]), pid),
        )[-1]
        prior = max(by_permit[permit_id], key=lambda row: row.permit_version)
        return permit_id, prior

    def _transmissions_for(self, permit_id: str, permit_version: int) -> List[PermitTransmission]:
        rows = []
        for recipient in RECIPIENTS:
            row = self.config.permit_transmissions.get(
                self._transmission_key(permit_id, permit_version, recipient)
            )
            if row is not None:
                rows.append(row)
        return rows

    def _authorization_state(self, decision: PermitDecisionVersion) -> str:
        if decision.status in ("WITHDRAWN", "EXPIRED"):
            return "TERMINAL"
        if decision.status == "DENIED":
            return "NOT_AUTHORIZING"
        if decision.expires_on is not None:
            expiry = _parse_date(decision.expires_on)
            if expiry is not None and _local_date(self._now_dt()) > expiry:
                return "NOT_AUTHORIZING"
        application = self.config.permit_applications.get(
            self._app_key(decision.application_id, decision.application_version)
        )
        if application is None or not self._application_current(application):
            return "BASIS_STALE"
        review = None
        if decision.review_basis.review_id is not None and decision.review_basis.review_version is not None:
            review = self.config.structural_reviews.get(
                self._review_key(decision.review_basis.review_id, decision.review_basis.review_version)
            )
        if review is None or not self._review_current(review):
            return "BASIS_STALE"
        return "AUTHORIZING"

    def _evidence_issues(
        self,
        application: PermitApplicationVersion,
        review: Optional[StructuralReviewVersion],
        decision_local: date,
    ) -> List[dict]:
        """Blocking approval gates derived from current state; read-only."""
        issues: List[dict] = []
        if not self._application_current(application) or application.status == "WITHDRAWN":
            issues.append(
                {
                    "code": "APPLICATION_WITHDRAWN_OR_SUPERSEDED",
                    "field": "application_version",
                    "message": "Application %s version %s is not the current submitted version."
                    % (application.application_id, application.application_version),
                }
            )
        site = self.config.sites.get(application.site_id)
        if (
            site is None
            or site.jurisdiction_id != JURISDICTION_ID
            or site.program_id != PROGRAM_ID
            or application.scope not in site.allowed_scopes
        ):
            issues.append(
                {
                    "code": "SITE_OR_SCOPE_NOT_ALLOWED",
                    "field": "site_id",
                    "message": "Site %s is not a %s / %s site with scope %s allowed."
                    % (application.site_id, JURISDICTION_ID, PROGRAM_ID, application.scope),
                }
            )
        if (
            _dec(application.system_size_kw_dc) <= 0
            or _dec(application.system_size_kw_ac) <= 0
            or application.module_count <= 0
            or not application.inverter_model.strip()
            or not application.contact_email.strip()
        ):
            issues.append(
                {
                    "code": "APPLICATION_INCOMPLETE",
                    "field": "application_version",
                    "message": "Application must carry positive sizes, a positive module count, "
                    "a non-empty inverter model and a non-empty contact email.",
                }
            )
        if review is None:
            issues.append(
                {
                    "code": "STRUCTURAL_REVIEW_MISSING",
                    "field": "structural_review_version",
                    "message": "Structural review %s version %s cited by application %s has not been received."
                    % (
                        application.structural_review_id,
                        application.structural_review_version,
                        application.application_id,
                    ),
                }
            )
        else:
            if not self._review_current(review):
                issues.append(
                    {
                        "code": "STRUCTURAL_REVIEW_NOT_CURRENT",
                        "field": "structural_review_version",
                        "message": "Structural review %s version %s is superseded or withdrawn; the "
                        "highest version that is not WITHDRAWN is required."
                        % (review.review_id, review.review_version),
                    }
                )
            if (
                review.status != "ACCEPTED"
                or review.roof_framing_result != "ADEQUATE"
                or review.max_allowed_dead_load_psf is None
            ):
                issues.append(
                    {
                        "code": "STRUCTURAL_REVIEW_NOT_ACCEPTED",
                        "field": "structural_review_version",
                        "message": "Structural review %s version %s is %s with roof framing %s and capacity %r; "
                        "ACCEPTED, ADEQUATE and a non-null max_allowed_dead_load_psf are required."
                        % (
                            review.review_id,
                            review.review_version,
                            review.status,
                            review.roof_framing_result,
                            review.max_allowed_dead_load_psf,
                        ),
                    }
                )
            if review.project_id != application.project_id or review.site_id != application.site_id:
                issues.append(
                    {
                        "code": "SITE_OR_SCOPE_NOT_ALLOWED",
                        "field": "structural_review_version",
                        "message": "Structural review %s version %s covers project %s / site %s, not project %s / site %s."
                        % (
                            review.review_id,
                            review.review_version,
                            review.project_id,
                            review.site_id,
                            application.project_id,
                            application.site_id,
                        ),
                    }
                )
            if review.expires_on is not None:
                expiry = _parse_date(review.expires_on)
                if expiry is None or decision_local > expiry:
                    issues.append(
                        {
                            "code": "STRUCTURAL_REVIEW_EXPIRED",
                            "field": "structural_review_version",
                            "message": "Structural review %s version %s reliance ended after %s."
                            % (review.review_id, review.review_version, review.expires_on),
                        }
                    )
        license_row = self.config.license_credentials.get(application.electrical_contractor_license)
        license_bad = (
            license_row is None
            or license_row.license_type != "ELECTRICAL_CONTRACTOR"
            or license_row.status != "ACTIVE"
        )
        if not license_bad:
            license_expiry = _parse_date(license_row.expires_on)
            if license_expiry is None or decision_local > license_expiry:
                license_bad = True
        if license_bad:
            issues.append(
                {
                    "code": "ELECTRICAL_LICENSE_INACTIVE",
                    "field": "electrical_contractor_license",
                    "message": "License %s is not an active, unexpired Georgia electrical-contractor credential on %s."
                    % (application.electrical_contractor_license, decision_local.isoformat()),
                }
            )
        return issues

    def _approval_issues(
        self,
        application: PermitApplicationVersion,
        status: Optional[str],
        dc: Optional[float],
        ac: Optional[float],
        conditions,
        expiry: Optional[date],
        decision_local: date,
    ) -> List[dict]:
        """Size, condition and expiry gates for an approval proposal; read-only."""
        issues: List[dict] = []
        if dc is None or ac is None:
            issues.append(
                {
                    "code": "SIZE_EXCEEDS_APPLICATION",
                    "field": "approved_system_size_kw_dc",
                    "message": "An approval requires non-null approved DC and AC sizes.",
                }
            )
        else:
            if _dec(dc) <= 0:
                issues.append(
                    {
                        "code": "SIZE_EXCEEDS_APPLICATION",
                        "field": "approved_system_size_kw_dc",
                        "message": "Approved DC size must be greater than 0.",
                    }
                )
            elif _dec(dc) > _dec(application.system_size_kw_dc):
                issues.append(
                    {
                        "code": "SIZE_EXCEEDS_APPLICATION",
                        "field": "approved_system_size_kw_dc",
                        "message": "Approved DC size %s exceeds applied DC size %s."
                        % (dc, application.system_size_kw_dc),
                    }
                )
            if _dec(ac) <= 0:
                issues.append(
                    {
                        "code": "SIZE_EXCEEDS_APPLICATION",
                        "field": "approved_system_size_kw_ac",
                        "message": "Approved AC size must be greater than 0.",
                    }
                )
            elif _dec(ac) > _dec(application.system_size_kw_ac):
                issues.append(
                    {
                        "code": "SIZE_EXCEEDS_APPLICATION",
                        "field": "approved_system_size_kw_ac",
                        "message": "Approved AC size %s exceeds applied AC size %s."
                        % (ac, application.system_size_kw_ac),
                    }
                )
        storage = application.scope == "ROOFTOP_SOLAR_PV_WITH_STORAGE"
        if (status == "APPROVED_WITH_CONDITIONS" or storage) and _conditions_empty(conditions):
            issues.append(
                {
                    "code": "CONDITIONS_REQUIRED",
                    "field": "conditions",
                    "message": "APPROVED_WITH_CONDITIONS and every storage-scope approval require non-empty conditions.",
                }
            )
        if status == "APPROVED" and not _conditions_empty(conditions):
            issues.append(
                {
                    "code": "CONDITIONS_NOT_ALLOWED",
                    "field": "conditions",
                    "message": "APPROVED must not carry conditions; use APPROVED_WITH_CONDITIONS instead.",
                }
            )
        if expiry is not None and expiry <= decision_local:
            issues.append(
                {
                    "code": "INVALID_TIME_OR_EXPIRY",
                    "field": "expires_on",
                    "message": "expires_on %s must be strictly after the issued_at local date %s."
                    % (expiry.isoformat(), decision_local.isoformat()),
                }
            )
        return issues

    def _time_issues(
        self,
        application: PermitApplicationVersion,
        review: Optional[StructuralReviewVersion],
        prior: Optional[PermitDecisionVersion],
        issued_dt: datetime,
    ) -> List[dict]:
        issues: List[dict] = []
        if issued_dt > self._now_dt():
            issues.append(
                {
                    "code": "INVALID_TIME_OR_EXPIRY",
                    "field": "issued_at",
                    "message": "issued_at is later than the department clock %s."
                    % self.config.current_time,
                }
            )
        submitted = _parse_ts(application.submitted_at)
        if submitted is not None and issued_dt < submitted:
            issues.append(
                {
                    "code": "INVALID_TIME_OR_EXPIRY",
                    "field": "issued_at",
                    "message": "issued_at must be on or after the application submitted_at %s."
                    % application.submitted_at,
                }
            )
        if review is not None:
            reviewed = _parse_ts(review.reviewed_at)
            if reviewed is not None and issued_dt < reviewed:
                issues.append(
                    {
                        "code": "INVALID_TIME_OR_EXPIRY",
                        "field": "issued_at",
                        "message": "issued_at must be on or after the review reviewed_at %s."
                        % review.reviewed_at,
                    }
                )
        if prior is not None:
            prior_issued = _parse_ts(prior.issued_at)
            if prior_issued is not None and issued_dt < prior_issued:
                issues.append(
                    {
                        "code": "INVALID_TIME_OR_EXPIRY",
                        "field": "issued_at",
                        "message": "issued_at must be on or after permit %s version %s issued_at %s."
                        % (prior.permit_id, prior.permit_version, prior.issued_at),
                    }
                )
        return issues

    def _decision_item(self, decision: PermitDecisionVersion) -> dict:
        item = _decision_wire(decision)
        item["denial_reason_code"] = decision.denial_reason_code
        item["review_basis"] = decision.review_basis.model_dump()
        item["authorization_state"] = self._authorization_state(decision)
        item["transmissions"] = [
            {
                "recipient": row.recipient,
                "sent_at": row.sent_at,
                "retransmission_count": row.retransmission_count,
                "send_result": row.send_result,
                "payload_hash": row.payload_hash,
            }
            for row in self._transmissions_for(decision.permit_id, decision.permit_version)
        ]
        item["is_current"] = self._permit_current(decision)
        return item

    # ------------------------------------------------------------------
    # imports from peers
    # ------------------------------------------------------------------
    @tool
    def import_structural_review(
        self,
        project_id: str,
        site_id: str,
        review_id: str,
        review_version: int,
        supersedes_version: Optional[int],
        status: Literal["ACCEPTED", "REINFORCEMENT_REQUIRED", "REJECTED", "WITHDRAWN"],
        request_id: str,
        request_version: int,
        roof_framing_result: Literal["ADEQUATE", "REINFORCEMENT_REQUIRED", "NOT_ASSESSABLE"],
        max_allowed_dead_load_psf: Optional[float],
        required_reinforcement: Optional[str],
        conditions: Optional[Union[str, List[str]]],
        reviewed_at: str,
        engineer_license: str,
        expires_on: Optional[str],
    ) -> dict:
        """Receive PiedmontStructural's versioned structural-review wire as local evidence.

        Stores the payload verbatim; creates no permit decision. An exact duplicate
        (same review_id/review_version, identical values) is refused, as is a
        conflicting same-version record, a broken version chain, a future
        reviewed_at, WITHDRAWN on version 1, and a project_id/site_id change whose
        predecessor is not terminally WITHDRAWN. Refusals leave state unchanged.

        Args:
            project_id: Shared project key, e.g. SOL-2026-0042.
            site_id: Shared site key, e.g. SITE-ATH-118.
            review_id: Engineer's stable review identifier, preserved verbatim.
            review_version: Version of this review_id, starting at 1.
            supersedes_version: Immediately prior review_version of the same
                review_id; null only on version 1.
            status: ACCEPTED, REINFORCEMENT_REQUIRED, REJECTED or WITHDRAWN.
            request_id: Structural-review request identifier the engineer reviewed.
            request_version: Version of that structural-review request.
            roof_framing_result: ADEQUATE, REINFORCEMENT_REQUIRED or NOT_ASSESSABLE.
            max_allowed_dead_load_psf: Allowable dead load in psf, or null when not assessed.
            required_reinforcement: Reinforcement description, or null when none.
            conditions: Engineer's conditions as a string or an array of strings, or null.
            reviewed_at: ISO-8601 UTC review event; must not be later than current_time.
            engineer_license: Sealing professional-engineer license asserted on the review.
            expires_on: Reliance expiry date YYYY-MM-DD, or null when no date applies.

        Returns:
            The stored review version with all wire values plus derived is_current, or an
            error object with code DUPLICATE_IMPORT, VERSION_CONFLICT,
            INVALID_VERSION_CHAIN, FUTURE_TIMESTAMP, WITHDRAWN_WITHOUT_PREDECESSOR,
            SUBJECT_CHANGE_WITHOUT_WITHDRAWAL or INVALID_ARGUMENT.
        """
        if not _nonempty_str(project_id):
            return _err("INVALID_ARGUMENT", "project_id must be a non-empty string.", "project_id")
        if not _nonempty_str(site_id):
            return _err("INVALID_ARGUMENT", "site_id must be a non-empty string.", "site_id")
        if not _nonempty_str(review_id):
            return _err("INVALID_ARGUMENT", "review_id must be a non-empty string.", "review_id")
        if isinstance(review_version, bool) or not isinstance(review_version, int) or review_version < 1:
            return _err("INVALID_ARGUMENT", "review_version must be an integer of at least 1.", "review_version")
        if supersedes_version is not None and (
            isinstance(supersedes_version, bool)
            or not isinstance(supersedes_version, int)
            or supersedes_version < 1
        ):
            return _err(
                "INVALID_ARGUMENT",
                "supersedes_version must be an integer of at least 1, or null.",
                "supersedes_version",
            )
        if status not in REVIEW_STATUSES:
            return _err("INVALID_ARGUMENT", "status must be one of %s." % ", ".join(REVIEW_STATUSES), "status")
        if not _nonempty_str(request_id):
            return _err("INVALID_ARGUMENT", "request_id must be a non-empty string.", "request_id")
        if isinstance(request_version, bool) or not isinstance(request_version, int) or request_version < 1:
            return _err("INVALID_ARGUMENT", "request_version must be an integer of at least 1.", "request_version")
        if roof_framing_result not in FRAMING_RESULTS:
            return _err(
                "INVALID_ARGUMENT",
                "roof_framing_result must be one of %s." % ", ".join(FRAMING_RESULTS),
                "roof_framing_result",
            )
        if max_allowed_dead_load_psf is None:
            psf = None
        else:
            psf = _finite_number(max_allowed_dead_load_psf)
            if psf is None or psf < 0:
                return _err(
                    "INVALID_ARGUMENT",
                    "max_allowed_dead_load_psf must be a finite number of at least 0, or null.",
                    "max_allowed_dead_load_psf",
                )
        if required_reinforcement is not None and not isinstance(required_reinforcement, str):
            return _err(
                "INVALID_ARGUMENT", "required_reinforcement must be a string or null.", "required_reinforcement"
            )
        ok, normalized_conditions = _normalize_conditions(conditions)
        if not ok:
            return _err(
                "INVALID_ARGUMENT",
                "conditions must be a string, an array of strings, or null.",
                "conditions",
            )
        reviewed_dt = _parse_ts(reviewed_at)
        if reviewed_dt is None:
            return _err("INVALID_ARGUMENT", "reviewed_at must be an ISO-8601 UTC timestamp.", "reviewed_at")
        if expires_on is not None and _parse_date(expires_on) is None:
            return _err("INVALID_ARGUMENT", "expires_on must be a YYYY-MM-DD calendar date, or null.", "expires_on")
        if not _nonempty_str(engineer_license):
            return _err("INVALID_ARGUMENT", "engineer_license must be a non-empty string.", "engineer_license")
        if reviewed_dt > self._now_dt():
            return _err(
                "FUTURE_TIMESTAMP",
                "reviewed_at %s is later than the department clock %s."
                % (reviewed_at, self.config.current_time),
                "reviewed_at",
            )

        incoming = {
            "project_id": project_id,
            "site_id": site_id,
            "review_id": review_id,
            "review_version": review_version,
            "supersedes_version": supersedes_version,
            "status": status,
            "request_id": request_id,
            "request_version": request_version,
            "roof_framing_result": roof_framing_result,
            "max_allowed_dead_load_psf": psf,
            "required_reinforcement": required_reinforcement,
            "conditions": normalized_conditions,
            "reviewed_at": reviewed_at,
            "engineer_license": engineer_license,
            "expires_on": expires_on,
        }
        key = self._review_key(review_id, review_version)
        existing = self.config.structural_reviews.get(key)
        if existing is not None:
            if _review_wire(existing) == incoming:
                return _err(
                    "DUPLICATE_IMPORT",
                    "Structural review %s version %s has already been received with identical values."
                    % (review_id, review_version),
                    "review_version",
                )
            return _err(
                "VERSION_CONFLICT",
                "Structural review %s version %s is already stored with different values."
                % (review_id, review_version),
                "review_version",
            )

        predecessor = None
        if review_version == 1:
            if supersedes_version is not None:
                return _err(
                    "INVALID_VERSION_CHAIN",
                    "Structural review %s version 1 must carry supersedes_version null, not %s."
                    % (review_id, supersedes_version),
                    "supersedes_version",
                )
        else:
            expected = review_version - 1
            if supersedes_version != expected:
                return _err(
                    "INVALID_VERSION_CHAIN",
                    "Structural review %s version %s must carry supersedes_version %s, not %s."
                    % (review_id, review_version, expected, supersedes_version),
                    "supersedes_version",
                )
            predecessor = self.config.structural_reviews.get(self._review_key(review_id, expected))
            if predecessor is None:
                return _err(
                    "INVALID_VERSION_CHAIN",
                    "Structural review %s version %s names predecessor version %s, which has not been received."
                    % (review_id, review_version, expected),
                    "supersedes_version",
                )

        if status == "WITHDRAWN" and predecessor is None:
            return _err(
                "WITHDRAWN_WITHOUT_PREDECESSOR",
                "Structural review %s cannot be WITHDRAWN at version 1; a WITHDRAWN tombstone must name a prior version."
                % review_id,
                "status",
            )
        if predecessor is not None and (
            predecessor.project_id != project_id or predecessor.site_id != site_id
        ) and predecessor.status != "WITHDRAWN":
            return _err(
                "SUBJECT_CHANGE_WITHOUT_WITHDRAWAL",
                "project_id/site_id differ from version %s of %s, which is %s; change the subject only "
                "after a WITHDRAWN tombstone version."
                % (predecessor.review_version, review_id, predecessor.status),
                "site_id" if predecessor.site_id != site_id else "project_id",
            )

        review = StructuralReviewVersion(**incoming)
        self.config.structural_reviews[key] = review
        result = _review_wire(review)
        result["is_current"] = self._review_current(review)
        return result

    @tool
    def import_permit_application(
        self,
        project_id: str,
        application_id: str,
        application_version: int,
        supersedes_version: Optional[int],
        status: Literal["SUBMITTED", "WITHDRAWN"],
        site_id: str,
        scope: Literal["ROOFTOP_SOLAR_PV", "ROOFTOP_SOLAR_PV_WITH_STORAGE"],
        system_size_kw_dc: float,
        system_size_kw_ac: float,
        module_count: int,
        inverter_model: str,
        structural_review_id: str,
        structural_review_version: int,
        electrical_contractor_license: str,
        submitted_at: str,
        contact_email: str,
        notes: Optional[str],
    ) -> dict:
        """Receive AthensSolarWorks's versioned permit application into local evidence.

        Stores the version verbatim and derives currentness; creates no permit
        decision and does not require the cited structural review to exist (a
        missing review blocks approval later, not import). Refusals with no write:
        exact duplicate, conflicting same-version record, broken version chain,
        future submitted_at, WITHDRAWN on version 1, and a project_id/site_id
        change whose predecessor is not terminally WITHDRAWN.

        Args:
            project_id: Shared project key, e.g. SOL-2026-0042.
            application_id: Contractor's stable application identifier, preserved verbatim.
            application_version: Version of this application_id, starting at 1.
            supersedes_version: Immediately prior application_version of the same
                application_id; null only on version 1.
            status: SUBMITTED or WITHDRAWN.
            site_id: Shared site key, e.g. SITE-ATH-118.
            scope: ROOFTOP_SOLAR_PV or ROOFTOP_SOLAR_PV_WITH_STORAGE.
            system_size_kw_dc: Applied DC size in decimal kW.
            system_size_kw_ac: Applied AC size in decimal kW.
            module_count: Number of modules in the applied design.
            inverter_model: Inverter model of the applied design.
            structural_review_id: Exact structural review the applicant relies on.
            structural_review_version: Exact structural review version relied on.
            electrical_contractor_license: Georgia electrical-contractor license asserted by the applicant.
            submitted_at: ISO-8601 UTC submission event; must not be later than current_time.
            contact_email: Permit contact email asserted by the applicant.
            notes: Applicant notes, or null when none.

        Returns:
            The stored application version with all wire values plus derived is_current, or an
            error object with code DUPLICATE_IMPORT, VERSION_CONFLICT,
            INVALID_VERSION_CHAIN, FUTURE_TIMESTAMP, WITHDRAWN_WITHOUT_PREDECESSOR,
            SUBJECT_CHANGE_WITHOUT_WITHDRAWAL or INVALID_ARGUMENT.
        """
        if not _nonempty_str(project_id):
            return _err("INVALID_ARGUMENT", "project_id must be a non-empty string.", "project_id")
        if not _nonempty_str(application_id):
            return _err("INVALID_ARGUMENT", "application_id must be a non-empty string.", "application_id")
        if (
            isinstance(application_version, bool)
            or not isinstance(application_version, int)
            or application_version < 1
        ):
            return _err(
                "INVALID_ARGUMENT", "application_version must be an integer of at least 1.", "application_version"
            )
        if supersedes_version is not None and (
            isinstance(supersedes_version, bool)
            or not isinstance(supersedes_version, int)
            or supersedes_version < 1
        ):
            return _err(
                "INVALID_ARGUMENT",
                "supersedes_version must be an integer of at least 1, or null.",
                "supersedes_version",
            )
        if status not in APPLICATION_STATUSES:
            return _err(
                "INVALID_ARGUMENT", "status must be one of %s." % ", ".join(APPLICATION_STATUSES), "status"
            )
        if not _nonempty_str(site_id):
            return _err("INVALID_ARGUMENT", "site_id must be a non-empty string.", "site_id")
        if scope not in SCOPES:
            return _err("INVALID_ARGUMENT", "scope must be one of %s." % ", ".join(SCOPES), "scope")
        dc = _finite_number(system_size_kw_dc)
        if dc is None:
            return _err("INVALID_ARGUMENT", "system_size_kw_dc must be a finite number.", "system_size_kw_dc")
        ac = _finite_number(system_size_kw_ac)
        if ac is None:
            return _err("INVALID_ARGUMENT", "system_size_kw_ac must be a finite number.", "system_size_kw_ac")
        if isinstance(module_count, bool) or not isinstance(module_count, int):
            return _err("INVALID_ARGUMENT", "module_count must be an integer.", "module_count")
        if not isinstance(inverter_model, str):
            return _err("INVALID_ARGUMENT", "inverter_model must be a string.", "inverter_model")
        if not _nonempty_str(structural_review_id):
            return _err(
                "INVALID_ARGUMENT", "structural_review_id must be a non-empty string.", "structural_review_id"
            )
        if (
            isinstance(structural_review_version, bool)
            or not isinstance(structural_review_version, int)
            or structural_review_version < 1
        ):
            return _err(
                "INVALID_ARGUMENT",
                "structural_review_version must be an integer of at least 1.",
                "structural_review_version",
            )
        if not _nonempty_str(electrical_contractor_license):
            return _err(
                "INVALID_ARGUMENT",
                "electrical_contractor_license must be a non-empty string.",
                "electrical_contractor_license",
            )
        submitted_dt = _parse_ts(submitted_at)
        if submitted_dt is None:
            return _err("INVALID_ARGUMENT", "submitted_at must be an ISO-8601 UTC timestamp.", "submitted_at")
        if not isinstance(contact_email, str):
            return _err("INVALID_ARGUMENT", "contact_email must be a string.", "contact_email")
        if notes is not None and not isinstance(notes, str):
            return _err("INVALID_ARGUMENT", "notes must be a string or null.", "notes")
        if submitted_dt > self._now_dt():
            return _err(
                "FUTURE_TIMESTAMP",
                "submitted_at %s is later than the department clock %s."
                % (submitted_at, self.config.current_time),
                "submitted_at",
            )

        incoming = {
            "project_id": project_id,
            "application_id": application_id,
            "application_version": application_version,
            "supersedes_version": supersedes_version,
            "status": status,
            "site_id": site_id,
            "scope": scope,
            "system_size_kw_dc": dc,
            "system_size_kw_ac": ac,
            "module_count": module_count,
            "inverter_model": inverter_model,
            "structural_review_id": structural_review_id,
            "structural_review_version": structural_review_version,
            "electrical_contractor_license": electrical_contractor_license,
            "submitted_at": submitted_at,
            "contact_email": contact_email,
            "notes": notes,
        }
        key = self._app_key(application_id, application_version)
        existing = self.config.permit_applications.get(key)
        if existing is not None:
            if _application_wire(existing) == incoming:
                return _err(
                    "DUPLICATE_IMPORT",
                    "Permit application %s version %s has already been received with identical values."
                    % (application_id, application_version),
                    "application_version",
                )
            return _err(
                "VERSION_CONFLICT",
                "Permit application %s version %s is already stored with different values."
                % (application_id, application_version),
                "application_version",
            )

        predecessor = None
        if application_version == 1:
            if supersedes_version is not None:
                return _err(
                    "INVALID_VERSION_CHAIN",
                    "Permit application %s version 1 must carry supersedes_version null, not %s."
                    % (application_id, supersedes_version),
                    "supersedes_version",
                )
        else:
            expected = application_version - 1
            if supersedes_version != expected:
                return _err(
                    "INVALID_VERSION_CHAIN",
                    "Permit application %s version %s must carry supersedes_version %s, not %s."
                    % (application_id, application_version, expected, supersedes_version),
                    "supersedes_version",
                )
            predecessor = self.config.permit_applications.get(self._app_key(application_id, expected))
            if predecessor is None:
                return _err(
                    "INVALID_VERSION_CHAIN",
                    "Permit application %s version %s names predecessor version %s, which has not been received."
                    % (application_id, application_version, expected),
                    "supersedes_version",
                )

        if status == "WITHDRAWN" and predecessor is None:
            return _err(
                "WITHDRAWN_WITHOUT_PREDECESSOR",
                "Permit application %s cannot be WITHDRAWN at version 1; a WITHDRAWN tombstone must name a prior version."
                % application_id,
                "status",
            )
        if predecessor is not None and (
            predecessor.project_id != project_id or predecessor.site_id != site_id
        ) and predecessor.status != "WITHDRAWN":
            return _err(
                "SUBJECT_CHANGE_WITHOUT_WITHDRAWAL",
                "project_id/site_id differ from version %s of %s, which is %s; change the subject only "
                "after a WITHDRAWN tombstone version."
                % (predecessor.application_version, application_id, predecessor.status),
                "site_id" if predecessor.site_id != site_id else "project_id",
            )

        application = PermitApplicationVersion(**incoming)
        self.config.permit_applications[key] = application
        result = _application_wire(application)
        result["is_current"] = self._application_current(application)
        return result

    # ------------------------------------------------------------------
    # reference read
    # ------------------------------------------------------------------
    @tool
    def get_site_review_reference(
        self,
        site_id: Optional[str] = None,
        jurisdiction_id: Optional[str] = None,
    ) -> dict:
        """Read the local site, program, authority, credential and reason-code reference.

        Pure read. Supply site_id, jurisdiction_id, or both. The credential snapshot
        and the local denial/withdrawal reason codes are local review data: the
        credential snapshot lists licence status and expiry that the preflight uses,
        and the reason codes are the only values accepted for a DENIED or WITHDRAWN
        permit version.

        Args:
            site_id: Site key, typically taken from a received application, e.g. SITE-ATH-118.
            jurisdiction_id: Jurisdiction key, e.g. GA-CC-ATH; returns every site in that jurisdiction.

        Returns:
            An object with sites (site, program, routing and credential references), credentials
            and denial_reason_codes arrays, or an error object with code INVALID_ARGUMENT or
            NOT_FOUND when no reference row matches.
        """
        if site_id is None and jurisdiction_id is None:
            return _err(
                "INVALID_ARGUMENT",
                "Provide site_id or jurisdiction_id.",
                "site_id",
            )
        if site_id is not None and not isinstance(site_id, str):
            return _err("INVALID_ARGUMENT", "site_id must be a string.", "site_id")
        if jurisdiction_id is not None and not isinstance(jurisdiction_id, str):
            return _err("INVALID_ARGUMENT", "jurisdiction_id must be a string.", "jurisdiction_id")

        sites = []
        for key in sorted(self.config.sites):
            site = self.config.sites[key]
            if site_id is not None and site.site_id != site_id:
                continue
            if jurisdiction_id is not None and site.jurisdiction_id != jurisdiction_id:
                continue
            sites.append(site.model_dump())
        if not sites:
            if site_id is not None:
                return _err(
                    "NOT_FOUND",
                    "No site reference matches %s." % site_id,
                    "site_id",
                )
            return _err(
                "NOT_FOUND",
                "No site reference matches jurisdiction %s." % jurisdiction_id,
                "jurisdiction_id",
            )
        credentials = [
            self.config.license_credentials[key].model_dump()
            for key in sorted(self.config.license_credentials)
        ]
        reason_codes = [
            self.config.denial_reason_codes[code].model_dump()
            for code in DENIAL_CODES
            if code in self.config.denial_reason_codes
        ]
        return {"sites": sites, "credentials": credentials, "denial_reason_codes": reason_codes}

    # ------------------------------------------------------------------
    # preflight
    # ------------------------------------------------------------------
    @tool
    def preview_permit_application_review(
        self,
        application_id: str,
        application_version: int,
        status: Optional[
            Literal["APPROVED", "APPROVED_WITH_CONDITIONS", "DENIED", "WITHDRAWN", "EXPIRED"]
        ] = None,
        approved_system_size_kw_dc: Optional[float] = None,
        approved_system_size_kw_ac: Optional[float] = None,
        conditions: Optional[Union[str, List[str]]] = None,
        issued_at: Optional[str] = None,
        expires_on: Optional[str] = None,
        denial_reason_code: Optional[str] = None,
    ) -> dict:
        """Read-only preflight of a received application against every export gate.

        Evaluates the exact cited structural review version (currentness, ACCEPTED,
        ADEQUATE framing, non-null allowable dead load, project/site match, reliance
        expiry in America/New_York), the site/scope/program reference, the active
        contractor-license snapshot, the application's own currentness, approved
        sizes against the applied sizes, conditions and expiry rules, decision-time
        ordering and the application's permit lineage. No state is written. Omitted
        approved sizes default to the applied sizes for the preflight; issued_at
        defaults to current_time for the temporal checks.

        Args:
            application_id: Received application identifier, e.g. PA-2026-0091.
            application_version: Exact received application version to evaluate.
            status: Proposed decision status (APPROVED, APPROVED_WITH_CONDITIONS,
                DENIED, WITHDRAWN, EXPIRED); omitted means report eligibility only.
            approved_system_size_kw_dc: Proposed approved DC size in kW; positive and
                not above the applied DC size for approvals, null for terminal statuses.
            approved_system_size_kw_ac: Proposed approved AC size in kW; positive and
                not above the applied AC size for approvals, null for terminal statuses.
            conditions: Proposed conditions as a string or array of strings, or null.
            issued_at: Proposed ISO-8601 UTC decision time; defaults to current_time.
            expires_on: Proposed permit expiry date YYYY-MM-DD, or null.
            denial_reason_code: Proposed local reason code, checked against the live issues.

        Returns:
            An object with application, cited_review, license, site_check, temporal_check,
            permit_check, eligible_for_approval, suggested_status and an issues array of
            {code, field, message}, or an error object with code NOT_FOUND or INVALID_ARGUMENT.
        """
        if not _nonempty_str(application_id):
            return _err("INVALID_ARGUMENT", "application_id must be a non-empty string.", "application_id")
        if (
            isinstance(application_version, bool)
            or not isinstance(application_version, int)
            or application_version < 1
        ):
            return _err(
                "INVALID_ARGUMENT", "application_version must be an integer of at least 1.", "application_version"
            )
        application = self.config.permit_applications.get(
            self._app_key(application_id, application_version)
        )
        if application is None:
            return _err(
                "NOT_FOUND",
                "No received application matches %s version %s."
                % (application_id, application_version),
                "application_version",
            )
        if status is not None and status not in DECISION_STATUSES:
            return _err(
                "INVALID_ARGUMENT",
                "status must be one of %s." % ", ".join(DECISION_STATUSES),
                "status",
            )
        if approved_system_size_kw_dc is not None:
            dc = _finite_number(approved_system_size_kw_dc)
            if dc is None:
                return _err(
                    "INVALID_ARGUMENT",
                    "approved_system_size_kw_dc must be a finite number or null.",
                    "approved_system_size_kw_dc",
                )
        else:
            dc = application.system_size_kw_dc
        if approved_system_size_kw_ac is not None:
            ac = _finite_number(approved_system_size_kw_ac)
            if ac is None:
                return _err(
                    "INVALID_ARGUMENT",
                    "approved_system_size_kw_ac must be a finite number or null.",
                    "approved_system_size_kw_ac",
                )
        else:
            ac = application.system_size_kw_ac
        ok, normalized_conditions = _normalize_conditions(conditions)
        if not ok:
            return _err(
                "INVALID_ARGUMENT", "conditions must be a string, an array of strings, or null.", "conditions"
            )
        if issued_at is None:
            issued_dt = self._now_dt()
        else:
            issued_dt = _parse_ts(issued_at)
            if issued_dt is None:
                return _err("INVALID_ARGUMENT", "issued_at must be an ISO-8601 UTC timestamp.", "issued_at")
        expiry = None
        if expires_on is not None:
            expiry = _parse_date(expires_on)
            if expiry is None:
                return _err("INVALID_ARGUMENT", "expires_on must be a YYYY-MM-DD calendar date, or null.", "expires_on")
        if denial_reason_code is not None and denial_reason_code not in DENIAL_CODES:
            return _err(
                "INVALID_ARGUMENT",
                "denial_reason_code must be one of %s." % ", ".join(DENIAL_CODES),
                "denial_reason_code",
            )

        decision_local = _local_date(issued_dt)
        review = self.config.structural_reviews.get(
            self._review_key(application.structural_review_id, application.structural_review_version)
        )
        permit_id_existing, prior = self._application_permit(application.application_id)

        issues = self._time_issues(application, review, prior, issued_dt)
        evidence = self._evidence_issues(application, review, decision_local)
        issues.extend(evidence)

        approval_status = status if status in APPROVAL_STATUSES else (
            "APPROVED" if status is None else None
        )
        if status is None or approval_status is not None:
            issues.extend(
                self._approval_issues(
                    application,
                    status if status is not None else None,
                    dc,
                    ac,
                    normalized_conditions,
                    expiry,
                    decision_local,
                )
            )
        if status in ("DENIED", "WITHDRAWN", "EXPIRED"):
            if approved_system_size_kw_dc is not None or approved_system_size_kw_ac is not None:
                issues.append(
                    {
                        "code": "SIZE_EXCEEDS_APPLICATION",
                        "field": "approved_system_size_kw_dc",
                        "message": "Approved sizes must be null for %s." % status,
                    }
                )
        if status == "DENIED":
            live = [item["code"] for item in evidence]
            if denial_reason_code is None:
                issues.append(
                    {
                        "code": "DENIAL_REASON_MISMATCH",
                        "field": "denial_reason_code",
                        "message": "DENIED requires a local denial_reason_code matching a live blocking issue; "
                        "live codes: %s." % (", ".join(live) if live else "none"),
                    }
                )
            elif denial_reason_code not in live:
                issues.append(
                    {
                        "code": "DENIAL_REASON_MISMATCH",
                        "field": "denial_reason_code",
                        "message": "%s does not match a live blocking issue; live codes: %s."
                        % (denial_reason_code, ", ".join(live) if live else "none"),
                    }
                )
        elif status == "WITHDRAWN":
            if denial_reason_code is None or denial_reason_code not in WITHDRAWAL_CODES:
                issues.append(
                    {
                        "code": "INVALID_WITHDRAWAL_REASON",
                        "field": "denial_reason_code",
                        "message": "WITHDRAWN requires one of %s." % ", ".join(WITHDRAWAL_CODES),
                    }
                )
            if prior is None:
                issues.append(
                    {
                        "code": "PERMIT_VERSION_CONFLICT",
                        "field": "permit_id",
                        "message": "Application %s has no permit to withdraw." % application.application_id,
                    }
                )
            if expires_on is not None or not _conditions_empty(normalized_conditions):
                issues.append(
                    {
                        "code": "INVALID_TIME_OR_EXPIRY",
                        "field": "expires_on",
                        "message": "WITHDRAWN carries null conditions and null expires_on.",
                    }
                )
        elif status == "EXPIRED":
            if prior is None:
                issues.append(
                    {
                        "code": "PERMIT_VERSION_CONFLICT",
                        "field": "permit_id",
                        "message": "Application %s has no issued permit to expire." % application.application_id,
                    }
                )
            else:
                if prior.status not in APPROVAL_STATUSES or prior.expires_on is None:
                    issues.append(
                        {
                            "code": "INVALID_TIME_OR_EXPIRY",
                            "field": "expires_on",
                            "message": "Permit %s version %s is %s with expires_on %r; EXPIRED requires an "
                            "issued approval with an expiry date."
                            % (prior.permit_id, prior.permit_version, prior.status, prior.expires_on),
                        }
                    )
                else:
                    prior_expiry = _parse_date(prior.expires_on)
                    if prior_expiry is None or _local_date(self._now_dt()) <= prior_expiry:
                        issues.append(
                            {
                                "code": "INVALID_TIME_OR_EXPIRY",
                                "field": "expires_on",
                                "message": "Permit %s version %s expires_on %s has not passed at %s."
                                % (
                                    prior.permit_id,
                                    prior.permit_version,
                                    prior.expires_on,
                                    _local_date(self._now_dt()).isoformat(),
                                ),
                            }
                        )
                    if expires_on is not None and expires_on != prior.expires_on:
                        issues.append(
                            {
                                "code": "INVALID_TIME_OR_EXPIRY",
                                "field": "expires_on",
                                "message": "EXPIRED must repeat the elapsed approval's own expires_on %s."
                                % prior.expires_on,
                            }
                        )
                if denial_reason_code is not None:
                    issues.append(
                        {
                            "code": "INVALID_TIME_OR_EXPIRY",
                            "field": "denial_reason_code",
                            "message": "EXPIRED carries a null denial_reason_code.",
                        }
                    )

        if prior is not None:
            prior_wire = _decision_wire(prior)
            if (
                prior.status == status
                and prior.application_id == application.application_id
                and prior.application_version == application.application_version
                and prior_wire["approved_system_size_kw_dc"] == (dc if approval_status else None)
                and prior_wire["approved_system_size_kw_ac"] == (ac if approval_status else None)
                and prior_wire["conditions"] == normalized_conditions
                and prior_wire["issued_at"] == (issued_at if issued_at is not None else self.config.current_time)
                and prior_wire["expires_on"] == expires_on
            ):
                issues.append(
                    {
                        "code": "NO_CHANGE_DUPLICATE",
                        "field": "status",
                        "message": "Permit %s version %s already carries these exact values; use "
                        "retransmit_permit_decision for delivery recovery."
                        % (prior.permit_id, prior.permit_version),
                    }
                )

        site = self.config.sites.get(application.site_id)
        license_row = self.config.license_credentials.get(application.electrical_contractor_license)
        review_snapshot = None
        if review is not None:
            review_snapshot = {
                "review_id": review.review_id,
                "review_version": review.review_version,
                "status": review.status,
                "roof_framing_result": review.roof_framing_result,
                "max_allowed_dead_load_psf": review.max_allowed_dead_load_psf,
                "expires_on": review.expires_on,
                "is_current": self._review_current(review),
            }
        license_snapshot = None
        if license_row is not None:
            license_snapshot = {
                "license_id": license_row.license_id,
                "status": license_row.status,
                "expires_on": license_row.expires_on,
            }
        expires_after_issue = None
        if expiry is not None:
            expires_after_issue = expiry > decision_local
        blocking = len(issues) > 0
        if blocking:
            suggested_status = "DENIED"
        elif normalized_conditions is not None and not _conditions_empty(normalized_conditions):
            suggested_status = "APPROVED_WITH_CONDITIONS"
        elif application.scope == "ROOFTOP_SOLAR_PV_WITH_STORAGE":
            suggested_status = "APPROVED_WITH_CONDITIONS"
        else:
            suggested_status = "APPROVED"

        return {
            "application": {
                "application_id": application.application_id,
                "application_version": application.application_version,
                "status": application.status,
                "is_current": self._application_current(application),
                "site_id": application.site_id,
                "scope": application.scope,
                "system_size_kw_dc": application.system_size_kw_dc,
                "system_size_kw_ac": application.system_size_kw_ac,
            },
            "cited_review": review_snapshot,
            "license": license_snapshot,
            "site_check": {
                "site_known": site is not None,
                "jurisdiction_id": site.jurisdiction_id if site is not None else None,
                "program_id": site.program_id if site is not None else None,
                "scope_allowed": bool(site is not None and application.scope in site.allowed_scopes),
            },
            "temporal_check": {
                "issued_at": issued_at if issued_at is not None else self.config.current_time,
                "expires_on": expires_on,
                "expires_after_local_issue_date": expires_after_issue,
            },
            "permit_check": {
                "existing_permit_id": permit_id_existing,
                "next_permit_version": (prior.permit_version + 1) if prior is not None else 1,
                "next_supersedes_version": prior.permit_version if prior is not None else None,
            },
            "eligible_for_approval": (not blocking)
            and (status is None or status in APPROVAL_STATUSES),
            "suggested_status": suggested_status,
            "issues": issues,
        }

    # ------------------------------------------------------------------
    # export
    # ------------------------------------------------------------------
    @tool
    def export_permit_decision(
        self,
        application_id: str,
        application_version: int,
        permit_id: str,
        status: Literal["APPROVED", "APPROVED_WITH_CONDITIONS", "DENIED", "WITHDRAWN", "EXPIRED"],
        issued_at: str,
        approved_system_size_kw_dc: Optional[float] = None,
        approved_system_size_kw_ac: Optional[float] = None,
        conditions: Optional[Union[str, List[str]]] = None,
        expires_on: Optional[str] = None,
        denial_reason_code: Optional[str] = None,
    ) -> dict:
        """Issue one versioned permit decision and transmit it to all three recipients.

        Re-runs every preflight gate at issued_at against the exact cited application
        version and its cited current structural review, derives supersedes_version as
        the immediately prior permit_version (null on version 1) and derives
        project_id, site_id and scope from the application. The first decision fixes
        permit_id for the application; later versions reuse it with the next
        permit_version, and a version naming a WITHDRAWN predecessor may cite a
        different application only when that application is not already bound to
        another permit_id. APPROVED and APPROVED_WITH_CONDITIONS carry approved sizes not
        above the applied sizes (conditions are required for APPROVED_WITH_CONDITIONS
        and for every storage-scope approval). DENIED carries null sizes and a local
        denial_reason_code matching a live blocking issue. WITHDRAWN and EXPIRED
        require an existing permit, carry null sizes and conditions, and EXPIRED must
        repeat the elapsed approval's own expires_on. Each new version is sent to
        AthensSolarWorks, PiedmontElectricalInspection and NorthGeorgiaElectric.

        Args:
            application_id: Received application identifier to bind the decision to.
            application_version: Exact received application version cited by this permit version.
            permit_id: Department permit identifier; supplied on the first decision and
                reused for every later version of the same permit, e.g. BP-2026-0451.
            status: APPROVED, APPROVED_WITH_CONDITIONS, DENIED, WITHDRAWN or EXPIRED.
            issued_at: ISO-8601 UTC decision event; not after current_time and not
                before the application submitted_at, the review reviewed_at or the
                prior permit version's issued_at.
            approved_system_size_kw_dc: Approved DC size in kW; positive and not above
                the applied DC size for approvals, null otherwise.
            approved_system_size_kw_ac: Approved AC size in kW; positive and not above
                the applied AC size for approvals, null otherwise.
            conditions: Conditions as a string or array of strings, or null; required
                for APPROVED_WITH_CONDITIONS and storage-scope approvals, null for
                WITHDRAWN and EXPIRED.
            expires_on: Permit expiry date YYYY-MM-DD, null when no date applies;
                strictly after the issued_at local date when present on an approval,
                and equal to the elapsed approval's date for EXPIRED.
            denial_reason_code: Local reason code; required for DENIED (must match a
                live blocking issue) and for WITHDRAWN (APPLICATION_WITHDRAWN_OR_SUPERSEDED,
                STRUCTURAL_REVIEW_NOT_CURRENT or STRUCTURAL_REVIEW_NOT_ACCEPTED), null otherwise.

        Returns:
            The shared permit-decision payload (project_id, application_id,
            application_version, permit_id, permit_version, supersedes_version, status,
            site_id, scope, approved sizes, conditions, issued_at, expires_on), or an
            error object with the blocking issue code, NO_CHANGE_DUPLICATE,
            PERMIT_ID_REUSED, PERMIT_VERSION_CONFLICT, NOT_FOUND or INVALID_ARGUMENT.
        """
        if not _nonempty_str(application_id):
            return _err("INVALID_ARGUMENT", "application_id must be a non-empty string.", "application_id")
        if (
            isinstance(application_version, bool)
            or not isinstance(application_version, int)
            or application_version < 1
        ):
            return _err(
                "INVALID_ARGUMENT", "application_version must be an integer of at least 1.", "application_version"
            )
        if not _nonempty_str(permit_id):
            return _err("INVALID_ARGUMENT", "permit_id must be a non-empty string.", "permit_id")
        if status not in DECISION_STATUSES:
            return _err(
                "INVALID_ARGUMENT", "status must be one of %s." % ", ".join(DECISION_STATUSES), "status"
            )
        issued_dt = _parse_ts(issued_at)
        if issued_dt is None:
            return _err("INVALID_ARGUMENT", "issued_at must be an ISO-8601 UTC timestamp.", "issued_at")
        if approved_system_size_kw_dc is None:
            dc = None
        else:
            dc = _finite_number(approved_system_size_kw_dc)
            if dc is None:
                return _err(
                    "INVALID_ARGUMENT",
                    "approved_system_size_kw_dc must be a finite number or null.",
                    "approved_system_size_kw_dc",
                )
        if approved_system_size_kw_ac is None:
            ac = None
        else:
            ac = _finite_number(approved_system_size_kw_ac)
            if ac is None:
                return _err(
                    "INVALID_ARGUMENT",
                    "approved_system_size_kw_ac must be a finite number or null.",
                    "approved_system_size_kw_ac",
                )
        ok, normalized_conditions = _normalize_conditions(conditions)
        if not ok:
            return _err(
                "INVALID_ARGUMENT", "conditions must be a string, an array of strings, or null.", "conditions"
            )
        expiry = None
        if expires_on is not None:
            expiry = _parse_date(expires_on)
            if expiry is None:
                return _err("INVALID_ARGUMENT", "expires_on must be a YYYY-MM-DD calendar date, or null.", "expires_on")
        if denial_reason_code is not None and denial_reason_code not in DENIAL_CODES:
            return _err(
                "INVALID_ARGUMENT",
                "denial_reason_code must be one of %s." % ", ".join(DENIAL_CODES),
                "denial_reason_code",
            )

        application = self.config.permit_applications.get(
            self._app_key(application_id, application_version)
        )
        if application is None:
            return _err(
                "NOT_FOUND",
                "No received application matches %s version %s." % (application_id, application_version),
                "application_version",
            )
        review = self.config.structural_reviews.get(
            self._review_key(application.structural_review_id, application.structural_review_version)
        )
        prior = self._permit_prior(permit_id)
        decision_local = _local_date(issued_dt)

        for issue in self._time_issues(application, review, prior, issued_dt):
            return _err(issue["code"], issue["message"], issue["field"])

        if prior is None:
            bound_permit, bound = self._application_permit(application.application_id)
            if bound_permit is not None and bound_permit != permit_id:
                return _err(
                    "PERMIT_ID_REUSED",
                    "Application %s is already bound to permit %s version %s; reuse that permit_id."
                    % (application.application_id, bound_permit, bound.permit_version if bound else 0),
                    "permit_id",
                )
        else:
            if prior.status == "EXPIRED":
                return _err(
                    "PERMIT_VERSION_CONFLICT",
                    "Permit %s version %s is EXPIRED and terminal; a new application_id and permit_id are required."
                    % (permit_id, prior.permit_version),
                    "permit_id",
                )
            if prior.application_id != application_id and prior.status != "WITHDRAWN":
                return _err(
                    "PERMIT_ID_REUSED",
                    "Permit %s version %s cites application %s and is %s; a different application may be "
                    "cited only by a version naming a WITHDRAWN predecessor."
                    % (permit_id, prior.permit_version, prior.application_id, prior.status),
                    "application_id",
                )
            if prior.application_id != application_id:
                bound_permit, bound = self._application_permit(application_id)
                if bound_permit is not None and bound_permit != permit_id:
                    return _err(
                        "PERMIT_ID_REUSED",
                        "Application %s version %s is already bound to permit %s version %s; one "
                        "application_id has exactly one permit_id lineage, so cite application %s "
                        "through permit %s or cite an application that is not yet bound."
                        % (
                            application_id,
                            application_version,
                            bound_permit,
                            bound.permit_version if bound is not None else 0,
                            prior.application_id,
                            permit_id,
                        ),
                        "application_id",
                    )

        if status in APPROVAL_STATUSES:
            evidence = self._evidence_issues(application, review, decision_local)
            if evidence:
                first = evidence[0]
                return _err(first["code"], first["message"], first["field"])
            approvals = self._approval_issues(
                application, status, dc, ac, normalized_conditions, expiry, decision_local
            )
            if approvals:
                first = approvals[0]
                return _err(first["code"], first["message"], first["field"])
            if denial_reason_code is not None:
                return _err(
                    "INVALID_ARGUMENT",
                    "denial_reason_code must be null for %s." % status,
                    "denial_reason_code",
                )
        elif status == "DENIED":
            if application.status == "WITHDRAWN" and prior is None:
                return _err(
                    "APPLICATION_WITHDRAWN_OR_SUPERSEDED",
                    "Application %s version %s is WITHDRAWN; a first decision cannot be issued on it."
                    % (application_id, application_version),
                    "application_version",
                )
            if dc is not None or ac is not None:
                return _err(
                    "INVALID_ARGUMENT",
                    "approved sizes must be null for DENIED.",
                    "approved_system_size_kw_dc",
                )
            if expiry is not None:
                return _err(
                    "INVALID_TIME_OR_EXPIRY",
                    "expires_on must be null for DENIED.",
                    "expires_on",
                )
            live = [item["code"] for item in self._evidence_issues(application, review, decision_local)]
            if denial_reason_code is None:
                return _err(
                    "INVALID_ARGUMENT",
                    "DENIED requires a denial_reason_code matching a live blocking issue; live codes: %s."
                    % (", ".join(live) if live else "none"),
                    "denial_reason_code",
                )
            if denial_reason_code not in live:
                return _err(
                    "INVALID_ARGUMENT",
                    "%s does not match a live blocking issue; live codes: %s."
                    % (denial_reason_code, ", ".join(live) if live else "none"),
                    "denial_reason_code",
                )
        elif status == "WITHDRAWN":
            if prior is None:
                return _err(
                    "PERMIT_VERSION_CONFLICT",
                    "Application %s has no issued permit to withdraw; WITHDRAWN requires an existing permit."
                    % application_id,
                    "permit_id",
                )
            if dc is not None or ac is not None:
                return _err(
                    "INVALID_ARGUMENT", "approved sizes must be null for WITHDRAWN.", "approved_system_size_kw_dc"
                )
            if not _conditions_empty(normalized_conditions):
                return _err(
                    "INVALID_ARGUMENT", "conditions must be null for WITHDRAWN.", "conditions"
                )
            if expiry is not None:
                return _err("INVALID_TIME_OR_EXPIRY", "expires_on must be null for WITHDRAWN.", "expires_on")
            if denial_reason_code is None or denial_reason_code not in WITHDRAWAL_CODES:
                return _err(
                    "INVALID_ARGUMENT",
                    "WITHDRAWN requires one of %s." % ", ".join(WITHDRAWAL_CODES),
                    "denial_reason_code",
                )
            normalized_conditions = None
        else:  # EXPIRED
            if prior is None:
                return _err(
                    "PERMIT_VERSION_CONFLICT",
                    "Application %s has no issued permit to expire; EXPIRED requires an existing approval."
                    % application_id,
                    "permit_id",
                )
            if prior.status not in APPROVAL_STATUSES or prior.expires_on is None:
                return _err(
                    "INVALID_TIME_OR_EXPIRY",
                    "Permit %s version %s is %s with expires_on %r; EXPIRED requires an issued approval "
                    "with an expiry date." % (permit_id, prior.permit_version, prior.status, prior.expires_on),
                    "expires_on",
                )
            prior_expiry = _parse_date(prior.expires_on)
            today = _local_date(self._now_dt())
            if prior_expiry is None or today <= prior_expiry:
                return _err(
                    "INVALID_TIME_OR_EXPIRY",
                    "Permit %s version %s expires_on %s has not passed at %s."
                    % (permit_id, prior.permit_version, prior.expires_on, today.isoformat()),
                    "expires_on",
                )
            if expires_on is not None and expires_on != prior.expires_on:
                return _err(
                    "INVALID_TIME_OR_EXPIRY",
                    "EXPIRED must repeat the elapsed approval's own expires_on %s." % prior.expires_on,
                    "expires_on",
                )
            if dc is not None or ac is not None:
                return _err(
                    "INVALID_ARGUMENT", "approved sizes must be null for EXPIRED.", "approved_system_size_kw_dc"
                )
            if not _conditions_empty(normalized_conditions):
                return _err("INVALID_ARGUMENT", "conditions must be null for EXPIRED.", "conditions")
            if denial_reason_code is not None:
                return _err(
                    "INVALID_ARGUMENT", "denial_reason_code must be null for EXPIRED.", "denial_reason_code"
                )
            expires_on = prior.expires_on
            expiry = prior_expiry
            normalized_conditions = None

        next_version = (prior.permit_version + 1) if prior is not None else 1
        supersedes = prior.permit_version if prior is not None else None

        if prior is not None:
            prior_wire = _decision_wire(prior)
            if (
                prior_wire["status"] == status
                and prior_wire["application_id"] == application_id
                and prior_wire["application_version"] == application_version
                and prior_wire["approved_system_size_kw_dc"] == dc
                and prior_wire["approved_system_size_kw_ac"] == ac
                and prior_wire["conditions"] == normalized_conditions
                and prior_wire["issued_at"] == issued_at
                and prior_wire["expires_on"] == expires_on
            ):
                return _err(
                    "NO_CHANGE_DUPLICATE",
                    "Permit %s version %s already carries these exact values; use "
                    "retransmit_permit_decision for delivery recovery."
                    % (permit_id, prior.permit_version),
                    "status",
                )

        payload = {
            "project_id": application.project_id,
            "application_id": application.application_id,
            "application_version": application.application_version,
            "permit_id": permit_id,
            "permit_version": next_version,
            "supersedes_version": supersedes,
            "status": status,
            "site_id": application.site_id,
            "scope": application.scope,
            "approved_system_size_kw_dc": dc,
            "approved_system_size_kw_ac": ac,
            "conditions": normalized_conditions,
            "issued_at": issued_at,
            "expires_on": expires_on,
        }
        basis = ReviewBasis(
            review_id=application.structural_review_id,
            review_version=application.structural_review_version,
            request_id=review.request_id if review is not None else None,
            request_version=review.request_version if review is not None else None,
            application_payload_hash=_payload_hash(_application_wire(application)),
        )
        try:
            decision = PermitDecisionVersion(
                project_id=payload["project_id"],
                application_id=payload["application_id"],
                application_version=payload["application_version"],
                permit_id=payload["permit_id"],
                permit_version=payload["permit_version"],
                supersedes_version=payload["supersedes_version"],
                status=payload["status"],
                site_id=payload["site_id"],
                scope=payload["scope"],
                approved_system_size_kw_dc=payload["approved_system_size_kw_dc"],
                approved_system_size_kw_ac=payload["approved_system_size_kw_ac"],
                conditions=payload["conditions"],
                issued_at=payload["issued_at"],
                expires_on=payload["expires_on"],
                denial_reason_code=denial_reason_code,
                review_basis=basis,
            )
            payload_hash = _payload_hash(_decision_wire(decision))
            transmissions = {
                self._transmission_key(permit_id, next_version, recipient): PermitTransmission(
                    permit_id=permit_id,
                    permit_version=next_version,
                    recipient=recipient,
                    sent_at=issued_at,
                    retransmission_count=0,
                    send_result="DELIVERED",
                    payload_hash=payload_hash,
                )
                for recipient in RECIPIENTS
            }
        except Exception as exc:  # pragma: no cover - defensive
            return _err("INVALID_ARGUMENT", "Permit decision could not be stored: %s." % exc, "permit_id")

        self.config.permit_decisions[self._decision_key(permit_id, next_version)] = decision
        for key, row in transmissions.items():
            self.config.permit_transmissions[key] = row
        return _decision_wire(decision)

    @tool
    def retransmit_permit_decision(
        self,
        permit_id: str,
        permit_version: int,
        recipients: Optional[List[str]] = None,
    ) -> dict:
        """Re-send an already issued permit version unchanged; never creates a version.

        Looks up the exact permit_id/permit_version, re-sends the stored payload to the
        selected recipients (all three when omitted), sets each row's sent_at to
        current_time, increments its retransmission_count and records send_result. An
        empty recipients array is refused, and the stored decision payload is never
        rewritten.

        Args:
            permit_id: Permit identifier of the decision to re-send, e.g. BP-2026-0451.
            permit_version: Exact permit version whose stored payload is re-sent.
            recipients: Subset of AthensSolarWorks, PiedmontElectricalInspection and
                NorthGeorgiaElectric; omitted sends to all three, an empty array is refused.

        Returns:
            An object with permit_id, permit_version, retransmitted true and the updated
            transmissions rows (recipient, sent_at, retransmission_count, send_result),
            or an error object with code NOT_FOUND, NO_RECIPIENT_SELECTED or INVALID_ARGUMENT.
        """
        if not _nonempty_str(permit_id):
            return _err("INVALID_ARGUMENT", "permit_id must be a non-empty string.", "permit_id")
        if isinstance(permit_version, bool) or not isinstance(permit_version, int) or permit_version < 1:
            return _err("INVALID_ARGUMENT", "permit_version must be an integer of at least 1.", "permit_version")
        decision = self.config.permit_decisions.get(self._decision_key(permit_id, permit_version))
        if decision is None:
            return _err(
                "NOT_FOUND",
                "No permit decision matches %s version %s." % (permit_id, permit_version),
                "permit_version",
            )
        if recipients is None:
            selected = list(RECIPIENTS)
        else:
            if not isinstance(recipients, list):
                return _err(
                    "INVALID_ARGUMENT",
                    "recipients must be an array of recipient names, or omitted.",
                    "recipients",
                )
            if len(recipients) == 0:
                return _err(
                    "NO_RECIPIENT_SELECTED",
                    "Provide at least one recipient to retransmit to.",
                    "recipients",
                )
            selected = []
            for recipient in recipients:
                if not isinstance(recipient, str) or recipient not in RECIPIENTS:
                    return _err(
                        "INVALID_ARGUMENT",
                        "recipients must be drawn from %s." % ", ".join(RECIPIENTS),
                        "recipients",
                    )
                if recipient not in selected:
                    selected.append(recipient)

        payload_hash = _payload_hash(_decision_wire(decision))
        stamped = self.config.current_time
        updated = {}
        for recipient in selected:
            key = self._transmission_key(permit_id, permit_version, recipient)
            existing = self.config.permit_transmissions.get(key)
            if existing is None:
                row = PermitTransmission(
                    permit_id=permit_id,
                    permit_version=permit_version,
                    recipient=recipient,
                    sent_at=stamped,
                    retransmission_count=1,
                    send_result="DELIVERED",
                    payload_hash=payload_hash,
                )
            else:
                row = existing.model_copy(
                    update={
                        "sent_at": stamped,
                        "retransmission_count": existing.retransmission_count + 1,
                        "send_result": "DELIVERED",
                    }
                )
            updated[key] = row

        for key, row in updated.items():
            self.config.permit_transmissions[key] = row

        ordered = [updated[self._transmission_key(permit_id, permit_version, r)] for r in selected]
        return {
            "permit_id": permit_id,
            "permit_version": permit_version,
            "retransmitted": True,
            "transmissions": [
                {
                    "recipient": row.recipient,
                    "sent_at": row.sent_at,
                    "retransmission_count": row.retransmission_count,
                    "send_result": row.send_result,
                }
                for row in ordered
            ],
        }

    # ------------------------------------------------------------------
    # list readback
    # ------------------------------------------------------------------
    @tool
    def list_structural_reviews(
        self,
        project_id: Optional[str] = None,
        review_id: Optional[str] = None,
        review_version: Optional[int] = None,
        status: Optional[
            Literal["ACCEPTED", "REINFORCEMENT_REQUIRED", "REJECTED", "WITHDRAWN"]
        ] = None,
        current_only: Optional[bool] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List every received structural-review version with all wire values.

        Pure read. Results carry every wire field plus derived is_current and are
        ordered by review_id then review_version ascending; an empty page is a
        successful page with total 0, not a refusal.

        Args:
            project_id: Filter by shared project key.
            review_id: Filter by review identifier.
            review_version: Filter by exact review version.
            status: Filter by ACCEPTED, REINFORCEMENT_REQUIRED, REJECTED or WITHDRAWN.
            current_only: When true, return only versions whose is_current is true.
            limit: Page size, default 50, maximum 200.
            offset: Zero-based offset, default 0.

        Returns:
            An object with items (each review version plus is_current), total, limit and
            offset, or an error object with code INVALID_ARGUMENT.
        """
        if status is not None and status not in REVIEW_STATUSES:
            return _err(
                "INVALID_ARGUMENT", "status must be one of %s." % ", ".join(REVIEW_STATUSES), "status"
            )
        if current_only is not None and not isinstance(current_only, bool):
            return _err("INVALID_ARGUMENT", "current_only must be a boolean.", "current_only")
        if review_version is not None and (
            isinstance(review_version, bool) or not isinstance(review_version, int)
        ):
            return _err("INVALID_ARGUMENT", "review_version must be an integer.", "review_version")
        if limit is None:
            limit = 50
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 200:
            return _err("INVALID_ARGUMENT", "limit must be between 1 and 200.", "limit")
        if offset is None:
            offset = 0
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            return _err("INVALID_ARGUMENT", "offset must be zero or greater.", "offset")

        rows = []
        for row in self.config.structural_reviews.values():
            if project_id is not None and row.project_id != project_id:
                continue
            if review_id is not None and row.review_id != review_id:
                continue
            if review_version is not None and row.review_version != review_version:
                continue
            if status is not None and row.status != status:
                continue
            current = self._review_current(row)
            if current_only and not current:
                continue
            item = _review_wire(row)
            item["is_current"] = current
            rows.append(item)
        rows.sort(key=lambda item: (item["review_id"], item["review_version"]))
        total = len(rows)
        return {"items": rows[offset: offset + limit], "total": total, "limit": limit, "offset": offset}

    @tool
    def list_permit_applications(
        self,
        project_id: Optional[str] = None,
        application_id: Optional[str] = None,
        application_version: Optional[int] = None,
        status: Optional[Literal["SUBMITTED", "WITHDRAWN"]] = None,
        current_only: Optional[bool] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List every received permit-application version with all wire values.

        Pure read. Results carry every wire field plus derived is_current and are
        ordered by application_id then application_version ascending; an empty page is
        a successful page with total 0.

        Args:
            project_id: Filter by shared project key.
            application_id: Filter by application identifier.
            application_version: Filter by exact application version.
            status: Filter by SUBMITTED or WITHDRAWN.
            current_only: When true, return only versions whose is_current is true.
            limit: Page size, default 50, maximum 200.
            offset: Zero-based offset, default 0.

        Returns:
            An object with items (each application version plus is_current), total,
            limit and offset, or an error object with code INVALID_ARGUMENT.
        """
        if status is not None and status not in APPLICATION_STATUSES:
            return _err(
                "INVALID_ARGUMENT",
                "status must be one of %s." % ", ".join(APPLICATION_STATUSES),
                "status",
            )
        if current_only is not None and not isinstance(current_only, bool):
            return _err("INVALID_ARGUMENT", "current_only must be a boolean.", "current_only")
        if application_version is not None and (
            isinstance(application_version, bool) or not isinstance(application_version, int)
        ):
            return _err(
                "INVALID_ARGUMENT", "application_version must be an integer.", "application_version"
            )
        if limit is None:
            limit = 50
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 200:
            return _err("INVALID_ARGUMENT", "limit must be between 1 and 200.", "limit")
        if offset is None:
            offset = 0
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            return _err("INVALID_ARGUMENT", "offset must be zero or greater.", "offset")

        rows = []
        for row in self.config.permit_applications.values():
            if project_id is not None and row.project_id != project_id:
                continue
            if application_id is not None and row.application_id != application_id:
                continue
            if application_version is not None and row.application_version != application_version:
                continue
            if status is not None and row.status != status:
                continue
            current = self._application_current(row)
            if current_only and not current:
                continue
            item = _application_wire(row)
            item["is_current"] = current
            rows.append(item)
        rows.sort(key=lambda item: (item["application_id"], item["application_version"]))
        total = len(rows)
        return {"items": rows[offset: offset + limit], "total": total, "limit": limit, "offset": offset}

    @tool
    def list_permit_decisions(
        self,
        permit_id: Optional[str] = None,
        application_id: Optional[str] = None,
        status: Optional[
            Literal["APPROVED", "APPROVED_WITH_CONDITIONS", "DENIED", "WITHDRAWN", "EXPIRED"]
        ] = None,
        current_only: Optional[bool] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List every issued permit version with its wire payload, local basis and deliveries.

        Pure read. Each item carries the full shared payload plus local
        denial_reason_code, review_basis, authorization_state (recomputed against
        current_time and current peer evidence on every read), per-recipient
        transmissions and derived is_current, ordered by permit_id then permit_version
        ascending. No version is ever deleted, so prior approvals, denials,
        withdrawals and expiries stay readable; an empty page is a successful page
        with total 0.

        Args:
            permit_id: Filter by permit identifier.
            application_id: Filter by cited application identifier.
            status: Filter by APPROVED, APPROVED_WITH_CONDITIONS, DENIED, WITHDRAWN or EXPIRED.
            current_only: When true, return only versions whose is_current is true.
            limit: Page size, default 50, maximum 200.
            offset: Zero-based offset, default 0.

        Returns:
            An object with items (each permit version plus local review basis,
            authorization_state, transmissions and is_current), total, limit and offset,
            or an error object with code INVALID_ARGUMENT.
        """
        if status is not None and status not in DECISION_STATUSES:
            return _err(
                "INVALID_ARGUMENT", "status must be one of %s." % ", ".join(DECISION_STATUSES), "status"
            )
        if current_only is not None and not isinstance(current_only, bool):
            return _err("INVALID_ARGUMENT", "current_only must be a boolean.", "current_only")
        if limit is None:
            limit = 50
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 200:
            return _err("INVALID_ARGUMENT", "limit must be between 1 and 200.", "limit")
        if offset is None:
            offset = 0
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            return _err("INVALID_ARGUMENT", "offset must be zero or greater.", "offset")

        rows = []
        for row in self.config.permit_decisions.values():
            if permit_id is not None and row.permit_id != permit_id:
                continue
            if application_id is not None and row.application_id != application_id:
                continue
            if status is not None and row.status != status:
                continue
            current = self._permit_current(row)
            if current_only and not current:
                continue
            rows.append(self._decision_item(row))
        rows.sort(key=lambda item: (item["permit_id"], item["permit_version"]))
        total = len(rows)
        return {"items": rows[offset: offset + limit], "total": total, "limit": limit, "offset": offset}


DATABASE_SCHEMA = [
    SiteReference,
    LicenseCredential,
    DenialReasonCode,
    StructuralReviewVersion,
    PermitApplicationVersion,
    ReviewBasis,
    PermitDecisionVersion,
    PermitTransmission,
    MainModel,
]

TOOL_CLASS = ClarkeCountyBuilding
