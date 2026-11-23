"""Riverbend Institutional Review Board (IRB-RB-05) review desk.

The IRB coordinator imports versioned protocol applications and serious adverse
event reports from Riverbend Cancer Center, records a convened session with its
quorum result or a designated expedited reviewer, and issues versioned APPROVED,
CONDITIONAL, DEFERRED or DISAPPROVED decisions exported back to the site.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

PROTOCOL_ID = "ONC-2026-014"
PROTOCOL_TITLE = "RB-014: A Phase II Study of Targeted Therapy in Advanced Solid Tumors"
SPONSOR_ID = "SPN-0042"
SITE_ID = "SITE-RB-03"
IRB_ID = "IRB-RB-05"
IRB_NAME = "Riverbend Institutional Review Board"
TIME_ZONE = "America/New_York"
INVESTIGATOR_ID = "INV-0027"
OPENING_TIME = "2026-09-14T13:00:00+00:00"

SCHEDULED_SESSIONS: List[str] = [
    "2026-09-28",
    "2026-10-26",
    "2026-11-23",
    "2026-12-14",
    "2027-01-25",
    "2027-02-22",
]

REVIEW_TYPES = ("FULL_BOARD", "EXPEDITED", "EXEMPT")
APPLICATION_STATUSES = ("SUBMITTED", "WITHDRAWN")
DECISION_VALUES = ("APPROVED", "CONDITIONAL", "DEFERRED", "DISAPPROVED")
DECISION_STATUSES = ("CURRENT", "SUPERSEDED", "WITHDRAWN")
SAE_STATUSES = ("SUBMITTED", "WITHDRAWN")
CAUSALITIES = (
    "NOT_RELATED",
    "UNLIKELY_RELATED",
    "POSSIBLY_RELATED",
    "PROBABLY_RELATED",
    "RELATED",
)
SAE_ACTIONS = ("NONE", "REQUEST_MODIFICATIONS", "REFER_TO_CONVENED_BOARD", "WITHDRAW_APPROVAL")


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------


class IrbIdentity(BaseModel):
    irb_id: str = Field(default=IRB_ID, description="IRB organization identifier (IRB-RB-05).")
    name: str = Field(default=IRB_NAME, description="IRB organization name.")
    time_zone: str = Field(
        default=TIME_ZONE,
        description="IANA time zone used for every calendar date in this environment.",
    )


class IrbOrganization(BaseModel):
    organization_id: str = Field(default="", description="Shared organization identifier.")
    name: str = Field(default="", description="Organization display name.")
    type: Literal["SPONSOR", "SITE", "IRB"] = Field(
        default="IRB", description="Organization role: SPONSOR, SITE or IRB."
    )


class ProtocolReference(BaseModel):
    protocol_id: str = Field(default=PROTOCOL_ID, description="Reference protocol identifier.")
    title: str = Field(default=PROTOCOL_TITLE, description="Reference protocol title.")
    phase: Literal["I", "II", "III", "IV"] = Field(
        default="II", description="Protocol phase: I, II, III or IV."
    )


class IrbMember(BaseModel):
    member_id: str = Field(default="", description="Roster member identifier (IRB-RB-05-Mxx).")
    name: str = Field(default="", description="Member display name.")
    primary_concern: Literal["SCIENTIFIC", "NONSCIENTIFIC"] = Field(
        default="SCIENTIFIC", description="Member primary concern: SCIENTIFIC or NONSCIENTIFIC."
    )
    voting: bool = Field(default=True, description="True when the member votes and counts toward quorum.")
    affiliation: Literal["AFFILIATED", "NON_AFFILIATED"] = Field(
        default="AFFILIATED", description="Institutional affiliation: AFFILIATED or NON_AFFILIATED."
    )
    role: Literal["CHAIR", "MEMBER", "COORDINATOR"] = Field(
        default="MEMBER", description="Roster role: CHAIR, MEMBER or COORDINATOR."
    )


class ScheduledSession(BaseModel):
    session_date: str = Field(
        default="",
        description="America/New_York calendar date of a published convened session (YYYY-MM-DD).",
        pattern=r"^\d{4}-\d{2}-\d{2}$",
    )


class ReceivedProtocolApplication(BaseModel):
    application_id: str = Field(default="", description="Peer application identifier, e.g. IRA-2026-044.")
    application_version: int = Field(
        default=1, ge=1, description="Positive application version; the highest stored version is current."
    )
    protocol_id: str = Field(default=PROTOCOL_ID, description="Protocol under review (ONC-2026-014).")
    protocol_version: int = Field(
        default=1, ge=1, description="Sponsor protocol version the site submitted for."
    )
    site_id: str = Field(default=SITE_ID, description="Site the application covers (SITE-RB-03).")
    principal_investigator_id: str = Field(
        default=INVESTIGATOR_ID, description="Peer investigator identifier, preserved verbatim."
    )
    submission_date: str = Field(
        default="",
        description="America/New_York calendar date the site asserts it submitted (YYYY-MM-DD).",
        pattern=r"^\d{4}-\d{2}-\d{2}$",
    )
    review_type: Literal["FULL_BOARD", "EXPEDITED", "EXEMPT"] = Field(
        default="FULL_BOARD", description="Review route: FULL_BOARD, EXPEDITED or EXEMPT."
    )
    status: Literal["SUBMITTED", "WITHDRAWN"] = Field(
        default="SUBMITTED", description="Application version status: SUBMITTED or WITHDRAWN."
    )
    received_at: str = Field(default="", description="ISO 8601 UTC timestamp at which this version was imported.")


class IrbDecision(BaseModel):
    decision_id: str = Field(default="", description="IRB decision identifier, e.g. IRB-2026-117.")
    decision_version: int = Field(
        default=1, ge=1, description="Positive decision version for this decision_id."
    )
    application_id: str = Field(default="", description="Received application this decision names.")
    protocol_id: str = Field(default=PROTOCOL_ID, description="Copied from the decided application.")
    protocol_version: int = Field(default=1, ge=1, description="Sponsor protocol version this decision authorizes.")
    site_id: str = Field(default=SITE_ID, description="Copied from the decided application.")
    decision: Literal["APPROVED", "CONDITIONAL", "DEFERRED", "DISAPPROVED"] = Field(
        default="APPROVED", description="Determination: APPROVED, CONDITIONAL, DEFERRED or DISAPPROVED."
    )
    decision_date: str = Field(
        default="",
        description="America/New_York calendar date of the determination (YYYY-MM-DD).",
        pattern=r"^\d{4}-\d{2}-\d{2}$",
    )
    expiration_date: str = Field(
        default="",
        description="America/New_York date ending the approval period (YYYY-MM-DD), or the empty string when the version carries no approval period.",
        pattern=r"^(\d{4}-\d{2}-\d{2})?$",
    )
    conditions: List[str] = Field(
        default_factory=list,
        description="Condition, deferral, disapproval or withdrawal reason strings; empty when nothing applies.",
    )
    status: Literal["CURRENT", "SUPERSEDED", "WITHDRAWN"] = Field(
        default="CURRENT", description="Version status: CURRENT, SUPERSEDED or WITHDRAWN."
    )
    review_meeting_date: str = Field(
        default="", description="Local metadata: America/New_York date of the convened session used as review basis, or empty."
    )
    expedited_reviewer_member_id: str = Field(
        default="", description="Local metadata: roster member who conducted the expedited review, or empty."
    )
    issued_at: str = Field(default="", description="Local metadata: ISO 8601 UTC timestamp of the export.")


class ConvenedMeeting(BaseModel):
    meeting_date: str = Field(
        default="",
        description="America/New_York calendar date of the convened session (YYYY-MM-DD).",
        pattern=r"^\d{4}-\d{2}-\d{2}$",
    )
    attending_member_ids: List[str] = Field(
        default_factory=list, description="Roster member ids present at the session."
    )
    reviewed_application_ids: List[str] = Field(
        default_factory=list, description="Received application ids the session reviewed."
    )
    voting_members_present: int = Field(default=0, ge=0, description="Count of attending voting members.")
    voting_members_total: int = Field(default=0, ge=0, description="Count of voting members on the roster.")
    includes_nonscientific: bool = Field(
        default=False, description="True when at least one attending member has NONSCIENTIFIC primary concern."
    )
    quorum_met: bool = Field(default=False, description="True when quorum was present at the session.")
    recorded_at: str = Field(default="", description="ISO 8601 UTC timestamp of the recording.")


class ExpeditedReview(BaseModel):
    application_id: str = Field(default="", description="Received EXPEDITED application under review.")
    reviewer_member_id: str = Field(default="", description="Roster member who performed the expedited review.")
    review_date: str = Field(
        default="",
        description="America/New_York calendar date of the expedited review (YYYY-MM-DD).",
        pattern=r"^\d{4}-\d{2}-\d{2}$",
    )
    recorded_at: str = Field(default="", description="ISO 8601 UTC timestamp of the recording.")


class ReceivedSaeReport(BaseModel):
    sae_id: str = Field(default="", description="Peer report identifier, e.g. SAE-2026-0005.")
    report_version: int = Field(
        default=1, ge=1, description="Positive report version; the highest stored version is current."
    )
    protocol_id: str = Field(default=PROTOCOL_ID, description="Protocol the subject was treated under (ONC-2026-014).")
    protocol_version: int = Field(default=1, ge=1, description="Sponsor protocol version as asserted by the site.")
    site_id: str = Field(default=SITE_ID, description="Site of the event (SITE-RB-03).")
    subject_id: str = Field(default="", description="Opaque peer subject reference; not validated locally.")
    event_term: str = Field(default="", description="Event description exactly as reported.")
    onset_date: str = Field(
        default="",
        description="America/New_York calendar date the event began (YYYY-MM-DD).",
        pattern=r"^\d{4}-\d{2}-\d{2}$",
    )
    awareness_date: str = Field(
        default="",
        description="America/New_York calendar date the site became aware (YYYY-MM-DD).",
        pattern=r"^\d{4}-\d{2}-\d{2}$",
    )
    severity: Literal["SERIOUS"] = Field(default="SERIOUS", description="Severity; always SERIOUS.")
    causality: Literal[
        "NOT_RELATED", "UNLIKELY_RELATED", "POSSIBLY_RELATED", "PROBABLY_RELATED", "RELATED"
    ] = Field(default="NOT_RELATED", description="Reported causality assessment.")
    status: Literal["SUBMITTED", "WITHDRAWN"] = Field(
        default="SUBMITTED", description="Report version status: SUBMITTED or WITHDRAWN."
    )
    received_at: str = Field(default="", description="ISO 8601 UTC timestamp of the import.")


class SaeReviewRecord(BaseModel):
    sae_id: str = Field(default="", description="Report the review belongs to.")
    report_version: int = Field(default=1, ge=1, description="The report version reviewed.")
    unexpected: bool = Field(
        default=False, description="Criterion 1: unexpected in nature, severity or frequency."
    )
    related_or_possibly_related: bool = Field(
        default=False, description="Criterion 2: related or possibly related to research participation."
    )
    greater_risk_than_known: bool = Field(
        default=False, description="Criterion 3: suggests greater risk than previously known."
    )
    determination: Literal["UPIRSO", "NOT_UPIRSO", "PENDING"] = Field(
        default="PENDING", description="Derived determination: UPIRSO only when all three criteria are true."
    )
    required_action: Literal[
        "NONE", "REQUEST_MODIFICATIONS", "REFER_TO_CONVENED_BOARD", "WITHDRAW_APPROVAL"
    ] = Field(default="NONE", description="Action required of the research.")
    reviewed_at: str = Field(default="", description="ISO 8601 UTC timestamp of the recording.")


def _default_irb() -> IrbIdentity:
    return IrbIdentity()


def _default_organizations() -> Dict[str, IrbOrganization]:
    rows = [
        (SPONSOR_ID, "Helix Oncology Research", "SPONSOR"),
        (SITE_ID, "Riverbend Cancer Center", "SITE"),
        (IRB_ID, IRB_NAME, "IRB"),
    ]
    return {
        organization_id: IrbOrganization(
            organization_id=organization_id, name=name, type=organization_type
        )
        for organization_id, name, organization_type in rows
    }


def _default_protocol() -> ProtocolReference:
    return ProtocolReference()


def _default_members() -> Dict[str, IrbMember]:
    rows = [
        ("IRB-RB-05-M01", "Chair, Physician-Oncologist", "SCIENTIFIC", True, "AFFILIATED", "CHAIR"),
        ("IRB-RB-05-M02", "Biostatistician", "SCIENTIFIC", True, "AFFILIATED", "MEMBER"),
        ("IRB-RB-05-M03", "Pastor", "NONSCIENTIFIC", True, "NON_AFFILIATED", "MEMBER"),
        ("IRB-RB-05-M04", "Research Nurse", "SCIENTIFIC", True, "AFFILIATED", "MEMBER"),
        ("IRB-RB-05-M05", "Patient Advocate", "NONSCIENTIFIC", True, "NON_AFFILIATED", "MEMBER"),
        ("IRB-RB-05-M06", "Clinical Pharmacologist", "SCIENTIFIC", True, "AFFILIATED", "MEMBER"),
        ("IRB-RB-05-M07", "Community Member", "NONSCIENTIFIC", True, "NON_AFFILIATED", "MEMBER"),
        ("IRB-RB-05-M08", "IRB Administrative Coordinator", "NONSCIENTIFIC", False, "AFFILIATED", "COORDINATOR"),
    ]
    return {
        member_id: IrbMember(
            member_id=member_id,
            name=name,
            primary_concern=concern,
            voting=voting,
            affiliation=affiliation,
            role=role,
        )
        for member_id, name, concern, voting, affiliation, role in rows
    }


def _default_sessions() -> Dict[str, ScheduledSession]:
    return {session_date: ScheduledSession(session_date=session_date) for session_date in SCHEDULED_SESSIONS}


class RiverbendIRBState(BaseModel):
    current_time: str = Field(
        default=OPENING_TIME, description="ISO 8601 UTC instant the environment currently stands at."
    )
    irb: IrbIdentity = Field(default_factory=_default_irb, description="IRB organization identity.")
    organizations: Dict[str, IrbOrganization] = Field(
        default_factory=_default_organizations, description="Shared organization reference rows."
    )
    protocol: ProtocolReference = Field(
        default_factory=_default_protocol, description="Reference protocol under review."
    )
    irb_members: Dict[str, IrbMember] = Field(
        default_factory=_default_members, description="Static IRB roster keyed by member_id."
    )
    scheduled_sessions: Dict[str, ScheduledSession] = Field(
        default_factory=_default_sessions, description="Static convened-session calendar keyed by session_date."
    )
    protocol_applications: Dict[str, ReceivedProtocolApplication] = Field(
        default_factory=dict,
        description="Received application versions keyed by '<application_id>|<application_version>'.",
    )
    irb_decisions: Dict[str, IrbDecision] = Field(
        default_factory=dict,
        description="Issued decision versions keyed by '<decision_id>|<decision_version>'.",
    )
    convened_meetings: Dict[str, ConvenedMeeting] = Field(
        default_factory=dict, description="Recorded convened sessions keyed by meeting_date."
    )
    expedited_reviews: Dict[str, ExpeditedReview] = Field(
        default_factory=dict, description="Designated expedited reviews keyed by application_id."
    )
    sae_reports: Dict[str, ReceivedSaeReport] = Field(
        default_factory=dict, description="Received SAE report versions keyed by '<sae_id>|<report_version>'."
    )
    sae_reviews: Dict[str, SaeReviewRecord] = Field(
        default_factory=dict, description="Local SAE reviews keyed by '<sae_id>|<report_version>'."
    )


DATABASE_SCHEMA = [
    IrbIdentity,
    IrbOrganization,
    ProtocolReference,
    IrbMember,
    ScheduledSession,
    ReceivedProtocolApplication,
    IrbDecision,
    ConvenedMeeting,
    ExpeditedReview,
    ReceivedSaeReport,
    SaeReviewRecord,
    RiverbendIRBState,
]


AUTHORING_POLICY = {
    "seed": [
        "/protocol_applications",
        "/sae_reports",
        "/convened_meetings",
        "/expedited_reviews",
        "/sae_reviews",
    ],
    "advance": [],
    "protected": [
        "/irb",
        "/organizations",
        "/protocol",
        "/irb_members",
        "/scheduled_sessions",
    ],
    "collections": {},
}


def _authoring_mapping(state) -> dict:
    if isinstance(state, BaseModel):
        state = state.model_dump()
    if not isinstance(state, dict):
        return {}
    normalized = {}
    for key, value in state.items():
        if isinstance(value, BaseModel):
            normalized[key] = value.model_dump()
        elif isinstance(value, dict):
            normalized[key] = {
                inner_key: (inner.model_dump() if isinstance(inner, BaseModel) else inner)
                for inner_key, inner in value.items()
            }
        else:
            normalized[key] = value
    return normalized


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants of an authored state; never mutates its inputs."""
    before_state = _authoring_mapping(before)
    after_state = _authoring_mapping(after)
    for name in ("irb", "protocol", "organizations", "irb_members", "scheduled_sessions"):
        if name in before_state and before_state.get(name) != after_state.get(name):
            raise ValueError(f"/{name} is static IRB reference data and cannot be authored")

    applications = after_state.get("protocol_applications") or {}
    protocol_version_by_application: Dict[str, int] = {}
    for key, row in applications.items():
        expected = f"{row.get('application_id')}|{row.get('application_version')}"
        if key != expected:
            raise ValueError(
                f"application row stored under '{key}' must be keyed '{expected}' (application_id|application_version)"
            )
        if row.get("protocol_id") != PROTOCOL_ID:
            raise ValueError(
                f"application {expected} cites protocol_id '{row.get('protocol_id')}'; the only accepted value is {PROTOCOL_ID}"
            )
        if row.get("site_id") != SITE_ID:
            raise ValueError(
                f"application {expected} cites site_id '{row.get('site_id')}'; the only accepted value is {SITE_ID}"
            )
        application_id = row.get("application_id")
        stored_protocol_version = protocol_version_by_application.get(application_id)
        if stored_protocol_version is None:
            protocol_version_by_application[application_id] = row.get("protocol_version")
        elif stored_protocol_version != row.get("protocol_version"):
            raise ValueError(
                f"application {application_id} stores versions citing protocol_version "
                f"{stored_protocol_version} and {row.get('protocol_version')}; every version of one "
                "application_id must cite the same protocol_version, and a new protocol version requires a new "
                "application_id"
            )

    reports = after_state.get("sae_reports") or {}
    for key, row in reports.items():
        expected = f"{row.get('sae_id')}|{row.get('report_version')}"
        if key != expected:
            raise ValueError(
                f"SAE row stored under '{key}' must be keyed '{expected}' (sae_id|report_version)"
            )
        if row.get("protocol_id") != PROTOCOL_ID:
            raise ValueError(
                f"SAE report {expected} cites protocol_id '{row.get('protocol_id')}'; the only accepted value is {PROTOCOL_ID}"
            )
        if row.get("site_id") != SITE_ID:
            raise ValueError(
                f"SAE report {expected} cites site_id '{row.get('site_id')}'; the only accepted value is {SITE_ID}"
            )

    decisions = after_state.get("irb_decisions") or {}
    current_by_application: Dict[str, str] = {}
    for key, row in decisions.items():
        expected = f"{row.get('decision_id')}|{row.get('decision_version')}"
        if key != expected:
            raise ValueError(
                f"decision row stored under '{key}' must be keyed '{expected}' (decision_id|decision_version)"
            )
        application_id = row.get("application_id")
        versions = [
            candidate
            for candidate in applications.values()
            if candidate.get("application_id") == application_id
        ]
        if not versions:
            raise ValueError(
                f"decision {expected} names application '{application_id}', which is not a received application"
            )
        copied_fields = ("protocol_id", "protocol_version", "site_id")
        if not any(
            all(row.get(copied) == candidate.get(copied) for copied in copied_fields)
            for candidate in versions
        ):
            source = sorted(versions, key=lambda candidate: candidate.get("application_version", 0))[-1]
            raise ValueError(
                f"decision {expected} records protocol_id '{row.get('protocol_id')}', protocol_version "
                f"'{row.get('protocol_version')}' and site_id '{row.get('site_id')}'; an accepted copy for "
                f"application {application_id} is protocol_id '{source.get('protocol_id')}', protocol_version "
                f"'{source.get('protocol_version')}' and site_id '{source.get('site_id')}'"
            )
        if row.get("status") == "CURRENT":
            if application_id in current_by_application:
                raise ValueError(
                    f"application {application_id} already holds CURRENT decision {current_by_application[application_id]}; "
                    f"decision {expected} cannot also be CURRENT"
                )
            current_by_application[application_id] = expected

    reviews = after_state.get("sae_reviews") or {}
    for key, row in reviews.items():
        expected = f"{row.get('sae_id')}|{row.get('report_version')}"
        if key != expected:
            raise ValueError(
                f"SAE review stored under '{key}' must be keyed '{expected}' (sae_id|report_version)"
            )
        if not any(
            report.get("sae_id") == row.get("sae_id")
            and report.get("report_version") == row.get("report_version")
            for report in reports.values()
        ):
            raise ValueError(
                f"SAE review {expected} names a report version that was never received"
            )
        derived = (
            "UPIRSO"
            if row.get("unexpected") and row.get("related_or_possibly_related") and row.get("greater_risk_than_known")
            else "NOT_UPIRSO"
        )
        if row.get("determination") != derived:
            raise ValueError(
                f"SAE review {expected} records determination '{row.get('determination')}'; the three criteria require {derived}"
            )

    members = after_state.get("irb_members") or {}
    voting_total = sum(1 for member in members.values() if member.get("voting"))
    for meeting_date, meeting in (after_state.get("convened_meetings") or {}).items():
        attending = meeting.get("attending_member_ids") or []
        for member_id in attending:
            if member_id not in members:
                raise ValueError(
                    f"convened meeting {meeting_date} lists member '{member_id}', which is not on the IRB roster"
                )
        voting_present = sum(1 for member_id in attending if members[member_id].get("voting"))
        nonscientific = any(
            members[member_id].get("primary_concern") == "NONSCIENTIFIC" for member_id in attending
        )
        if meeting.get("voting_members_total") != voting_total:
            raise ValueError(
                f"convened meeting {meeting_date} records voting_members_total {meeting.get('voting_members_total')}; the roster has {voting_total}"
            )
        if meeting.get("voting_members_present") != voting_present:
            raise ValueError(
                f"convened meeting {meeting_date} records voting_members_present {meeting.get('voting_members_present')}; its attendance gives {voting_present}"
            )
        if bool(meeting.get("includes_nonscientific")) != nonscientific:
            raise ValueError(
                f"convened meeting {meeting_date} records includes_nonscientific {meeting.get('includes_nonscientific')}; its attendance gives {nonscientific}"
            )
        expected_quorum = voting_present * 2 > voting_total and nonscientific
        if bool(meeting.get("quorum_met")) != expected_quorum:
            raise ValueError(
                f"convened meeting {meeting_date} records quorum_met {meeting.get('quorum_met')}; its attendance gives {expected_quorum}"
            )

    if mode == "advance":
        if "protocol_applications" in before_state and before_state.get("protocol_applications") != applications:
            raise ValueError(
                "received applications change only through import_protocol_application, not through an advance"
            )
        if "sae_reports" in before_state and before_state.get("sae_reports") != reports:
            raise ValueError(
                "received SAE reports change only through import_sae_report, not through an advance"
            )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class RiverbendIRB:
    """Review desk of Riverbend Institutional Review Board (IRB-RB-05)."""

    def __init__(self, config: dict):
        self.config = RiverbendIRBState(**config)

    # ---------------- time helpers ----------------

    @staticmethod
    def _parse_iso(timestamp: str) -> Optional[datetime]:
        if not isinstance(timestamp, str):
            return None
        try:
            parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)

    @staticmethod
    def _nth_sunday(year: int, month: int, n: int) -> date:
        first = date(year, month, 1)
        offset = (6 - first.weekday()) % 7
        return first + timedelta(days=offset + 7 * (n - 1))

    @classmethod
    def _eastern_date(cls, timestamp: str) -> str:
        moment = cls._parse_iso(timestamp)
        if moment is None:
            return ""
        year = moment.year
        dst_start = datetime.combine(cls._nth_sunday(year, 3, 2), time(7, 0), tzinfo=timezone.utc)
        dst_end = datetime.combine(cls._nth_sunday(year, 11, 1), time(6, 0), tzinfo=timezone.utc)
        offset = -4 if dst_start <= moment < dst_end else -5
        return (moment + timedelta(hours=offset)).date().isoformat()

    def _today(self) -> str:
        return self._eastern_date(self.config.current_time)

    @staticmethod
    def _is_date(value: str) -> bool:
        if not isinstance(value, str) or len(value) != 10 or value[4] != "-" or value[7] != "-":
            return False
        try:
            datetime.strptime(value, "%Y-%m-%d")
        except ValueError:
            return False
        return True

    @staticmethod
    def _one_year_after(value: str) -> str:
        parsed = date.fromisoformat(value)
        try:
            return parsed.replace(year=parsed.year + 1).isoformat()
        except ValueError:
            return parsed.replace(year=parsed.year + 1, day=28).isoformat()

    # ---------------- generic helpers ----------------

    @staticmethod
    def _refuse(code: str, message: str, field: str = "") -> dict:
        return {"error": {"code": code, "message": message, "field": field}}

    @staticmethod
    def _app_key(application_id: str, application_version: int) -> str:
        return f"{application_id}|{application_version}"

    @staticmethod
    def _sae_key(sae_id: str, report_version: int) -> str:
        return f"{sae_id}|{report_version}"

    @staticmethod
    def _decision_key(decision_id: str, decision_version: int) -> str:
        return f"{decision_id}|{decision_version}"

    @staticmethod
    def _is_int(value) -> bool:
        return isinstance(value, int) and not isinstance(value, bool)

    def _pagination_error(self, limit: int, offset: int) -> Optional[dict]:
        if not self._is_int(limit) or limit < 1 or limit > 200:
            return self._refuse("invalid_request", "limit must be between 1 and 200", "limit")
        if not self._is_int(offset) or offset < 0:
            return self._refuse("invalid_request", "offset must be zero or greater", "offset")
        return None

    def _app_versions(self, application_id: str) -> List[ReceivedProtocolApplication]:
        return sorted(
            [
                application
                for application in self.config.protocol_applications.values()
                if application.application_id == application_id
            ],
            key=lambda application: application.application_version,
        )

    def _current_application(self, application_id: str) -> Optional[ReceivedProtocolApplication]:
        versions = self._app_versions(application_id)
        return versions[-1] if versions else None

    def _sae_versions(self, sae_id: str) -> List[ReceivedSaeReport]:
        return sorted(
            [report for report in self.config.sae_reports.values() if report.sae_id == sae_id],
            key=lambda report: report.report_version,
        )

    def _current_sae(self, sae_id: str) -> Optional[ReceivedSaeReport]:
        versions = self._sae_versions(sae_id)
        return versions[-1] if versions else None

    def _review_meeting_for(self, application_id: str, decision_date: str) -> Optional[ConvenedMeeting]:
        candidates = [
            meeting
            for meeting in self.config.convened_meetings.values()
            if application_id in meeting.reviewed_application_ids
            and meeting.quorum_met
            and meeting.meeting_date <= decision_date
        ]
        if not candidates:
            return None
        return sorted(candidates, key=lambda meeting: meeting.meeting_date)[-1]

    # ---------------- serializers ----------------

    @staticmethod
    def _application_wire(application: ReceivedProtocolApplication) -> dict:
        return {
            "application_id": application.application_id,
            "application_version": application.application_version,
            "protocol_id": application.protocol_id,
            "protocol_version": application.protocol_version,
            "site_id": application.site_id,
            "principal_investigator_id": application.principal_investigator_id,
            "submission_date": application.submission_date,
            "review_type": application.review_type,
            "status": application.status,
            "received_at": application.received_at,
        }

    def _application_row(self, application: ReceivedProtocolApplication, current_version: int) -> dict:
        row = self._application_wire(application)
        row["is_current"] = application.application_version == current_version
        return row

    @staticmethod
    def _sae_wire(report: ReceivedSaeReport) -> dict:
        return {
            "sae_id": report.sae_id,
            "report_version": report.report_version,
            "protocol_id": report.protocol_id,
            "protocol_version": report.protocol_version,
            "site_id": report.site_id,
            "subject_id": report.subject_id,
            "event_term": report.event_term,
            "onset_date": report.onset_date,
            "awareness_date": report.awareness_date,
            "severity": report.severity,
            "causality": report.causality,
            "status": report.status,
            "received_at": report.received_at,
        }

    def _sae_row(self, report: ReceivedSaeReport, current_version: int) -> dict:
        row = self._sae_wire(report)
        row["is_current"] = report.report_version == current_version
        review = self.config.sae_reviews.get(self._sae_key(report.sae_id, report.report_version))
        if review is None:
            row["determination"] = "PENDING"
            row["review"] = None
        else:
            row["determination"] = review.determination
            row["review"] = {
                "unexpected": review.unexpected,
                "related_or_possibly_related": review.related_or_possibly_related,
                "greater_risk_than_known": review.greater_risk_than_known,
                "required_action": review.required_action,
                "reviewed_at": review.reviewed_at,
            }
        return row

    @staticmethod
    def _decision_wire(decision: IrbDecision) -> dict:
        return {
            "decision_id": decision.decision_id,
            "decision_version": decision.decision_version,
            "application_id": decision.application_id,
            "protocol_id": decision.protocol_id,
            "protocol_version": decision.protocol_version,
            "site_id": decision.site_id,
            "decision": decision.decision,
            "decision_date": decision.decision_date,
            "expiration_date": decision.expiration_date,
            "conditions": list(decision.conditions),
            "status": decision.status,
        }

    def _decision_row(self, decision: IrbDecision) -> dict:
        row = self._decision_wire(decision)
        row["review_meeting_date"] = decision.review_meeting_date
        row["expedited_reviewer_member_id"] = decision.expedited_reviewer_member_id
        row["issued_at"] = decision.issued_at
        row["is_effective_approval"] = (
            decision.decision == "APPROVED"
            and decision.status == "CURRENT"
            and decision.expiration_date != ""
            and self._today() < decision.expiration_date
        )
        return row

    def _meeting_row(self, meeting: ConvenedMeeting) -> dict:
        used = any(
            decision.review_meeting_date == meeting.meeting_date
            and decision.application_id in meeting.reviewed_application_ids
            for decision in self.config.irb_decisions.values()
        )
        return {
            "meeting_date": meeting.meeting_date,
            "attending_member_ids": list(meeting.attending_member_ids),
            "reviewed_application_ids": list(meeting.reviewed_application_ids),
            "voting_members_present": meeting.voting_members_present,
            "voting_members_total": meeting.voting_members_total,
            "includes_nonscientific": meeting.includes_nonscientific,
            "quorum_met": meeting.quorum_met,
            "recorded_at": meeting.recorded_at,
            "used_as_review_basis": used,
        }

    @staticmethod
    def _expedited_row(review: ExpeditedReview) -> dict:
        return {
            "application_id": review.application_id,
            "reviewer_member_id": review.reviewer_member_id,
            "review_date": review.review_date,
            "recorded_at": review.recorded_at,
        }

    # ---------------- decision evaluation ----------------

    def _check_decision_arguments(
        self,
        decision_id: str,
        application_id: str,
        decision: str,
        decision_date: str,
        expiration_date: str,
        conditions: List[str],
        status: str,
    ) -> Optional[dict]:
        if not isinstance(decision_id, str) or decision_id == "":
            return self._refuse("invalid_request", "decision_id must be a non-empty string", "decision_id")
        if not isinstance(application_id, str) or application_id == "":
            return self._refuse("invalid_request", "application_id must be a non-empty string", "application_id")
        if decision not in DECISION_VALUES:
            return self._refuse(
                "invalid_request", "decision must be APPROVED, CONDITIONAL, DEFERRED or DISAPPROVED", "decision"
            )
        if status not in ("CURRENT", "WITHDRAWN"):
            return self._refuse("invalid_request", "status must be CURRENT or WITHDRAWN", "status")
        if not self._is_date(decision_date):
            return self._refuse(
                "invalid_request", "decision_date must be a calendar date in YYYY-MM-DD form", "decision_date"
            )
        if not isinstance(expiration_date, str):
            return self._refuse(
                "invalid_request",
                "expiration_date must be a calendar date in YYYY-MM-DD form or the empty string",
                "expiration_date",
            )
        if expiration_date != "" and not self._is_date(expiration_date):
            return self._refuse(
                "invalid_request",
                "expiration_date must be a calendar date in YYYY-MM-DD form or the empty string",
                "expiration_date",
            )
        if not isinstance(conditions, list) or not all(
            isinstance(condition, str) and condition.strip() != "" for condition in conditions
        ):
            return self._refuse(
                "invalid_request", "conditions must be a list of non-empty strings", "conditions"
            )
        return None

    def _evaluate_decision(
        self,
        application: ReceivedProtocolApplication,
        decision_id: str,
        application_id: str,
        decision: str,
        decision_date: str,
        expiration_date: str,
        conditions: List[str],
        status: str,
    ) -> dict:
        today = self._today()
        versions = sorted(
            [
                existing
                for existing in self.config.irb_decisions.values()
                if existing.decision_id == decision_id
            ],
            key=lambda existing: existing.decision_version,
        )
        latest = versions[-1] if versions else None
        errors: List[Dict[str, str]] = []

        evaluation = {
            "errors": errors,
            "decision_version": (latest.decision_version + 1) if latest is not None else 1,
            "application_id": application_id,
            "protocol_id": application.protocol_id,
            "protocol_version": application.protocol_version,
            "site_id": application.site_id,
            "review_basis": "NONE",
            "review_basis_date": "",
            "expedited_reviewer_member_id": "",
            "expiration_required": False,
            "max_expiration_date": "",
            "review_meeting_date": "",
        }

        if latest is not None and latest.application_id != application_id:
            errors.append(
                {
                    "field": "decision_id",
                    "message": (
                        f"decision_id {decision_id} is bound to application {latest.application_id}; "
                        "use a different decision_id"
                    ),
                }
            )
        if latest is not None and latest.status == "WITHDRAWN":
            errors.append(
                {
                    "field": "decision_id",
                    "message": (
                        f"decision_id {decision_id} was closed by a WITHDRAWN version; "
                        "a re-determination needs a new decision_id"
                    ),
                }
            )
        if decision_date > today:
            errors.append(
                {"field": "decision_date", "message": f"decision_date {decision_date} is after today ({today})"}
            )

        if status == "CURRENT":
            if application.status == "WITHDRAWN":
                errors.append(
                    {
                        "field": "application_id",
                        "message": (
                            f"application {application_id} version {application.application_version} is WITHDRAWN; "
                            "no CURRENT decision can be issued on it"
                        ),
                    }
                )
            if decision_date < application.submission_date:
                errors.append(
                    {
                        "field": "decision_date",
                        "message": (
                            f"decision_date {decision_date} is before the application submission_date "
                            f"{application.submission_date}"
                        ),
                    }
                )

            if application.review_type == "FULL_BOARD":
                meeting = self._review_meeting_for(application_id, decision_date)
                if meeting is None:
                    errors.append(
                        {
                            "field": "decision_date",
                            "message": (
                                f"no convened session with quorum on or before {decision_date} lists application "
                                f"{application_id}"
                            ),
                        }
                    )
                else:
                    evaluation["review_basis"] = "CONVENED_MEETING"
                    evaluation["review_basis_date"] = meeting.meeting_date
                    evaluation["review_meeting_date"] = meeting.meeting_date
            elif application.review_type == "EXPEDITED":
                expedited = self.config.expedited_reviews.get(application_id)
                member = (
                    self.config.irb_members.get(expedited.reviewer_member_id) if expedited is not None else None
                )
                if expedited is None or member is None or not member.voting:
                    errors.append(
                        {
                            "field": "decision_date",
                            "message": (
                                f"no designated expedited review by a voting roster member is recorded for "
                                f"application {application_id}"
                            ),
                        }
                    )
                elif expedited.review_date > decision_date:
                    errors.append(
                        {
                            "field": "decision_date",
                            "message": (
                                f"expedited review date {expedited.review_date} is after decision_date {decision_date}"
                            ),
                        }
                    )
                else:
                    evaluation["review_basis"] = "DESIGNATED_REVIEWER"
                    evaluation["review_basis_date"] = expedited.review_date
                    evaluation["expedited_reviewer_member_id"] = expedited.reviewer_member_id
                if decision == "DISAPPROVED":
                    errors.append(
                        {
                            "field": "decision",
                            "message": (
                                "an expedited reviewer may not disapprove; a DISAPPROVED determination requires the "
                                "convened board"
                            ),
                        }
                    )
            else:
                if decision not in ("APPROVED", "DEFERRED"):
                    errors.append(
                        {
                            "field": "decision",
                            "message": (
                                f"an EXEMPT application allows only APPROVED or DEFERRED, not {decision}"
                            ),
                        }
                    )

            if decision == "APPROVED":
                if application.review_type == "FULL_BOARD":
                    evaluation["expiration_required"] = True
                    evaluation["max_expiration_date"] = self._one_year_after(decision_date)
                    if expiration_date == "":
                        errors.append(
                            {
                                "field": "expiration_date",
                                "message": (
                                    "APPROVED for a FULL_BOARD application requires an expiration_date later than "
                                    "decision_date"
                                ),
                            }
                        )
                    elif expiration_date <= decision_date:
                        errors.append(
                            {
                                "field": "expiration_date",
                                "message": (
                                    f"expiration_date {expiration_date} must be later than decision_date "
                                    f"{decision_date}"
                                ),
                            }
                        )
                    elif expiration_date > evaluation["max_expiration_date"]:
                        errors.append(
                            {
                                "field": "expiration_date",
                                "message": (
                                    f"expiration_date {expiration_date} is more than one calendar year after "
                                    f"decision_date {decision_date}; the latest permitted date is "
                                    f"{evaluation['max_expiration_date']}"
                                ),
                            }
                        )
                elif application.review_type == "EXPEDITED":
                    evaluation["max_expiration_date"] = self._one_year_after(decision_date)
                    if expiration_date != "":
                        if expiration_date <= decision_date:
                            errors.append(
                                {
                                    "field": "expiration_date",
                                    "message": (
                                        f"expiration_date {expiration_date} must be later than decision_date "
                                        f"{decision_date}"
                                    ),
                                }
                            )
                        elif expiration_date > evaluation["max_expiration_date"]:
                            errors.append(
                                {
                                    "field": "expiration_date",
                                    "message": (
                                        f"expiration_date {expiration_date} is more than one calendar year after "
                                        f"decision_date {decision_date}; the latest permitted date is "
                                        f"{evaluation['max_expiration_date']}"
                                    ),
                                }
                            )
                else:
                    if expiration_date != "":
                        errors.append(
                            {
                                "field": "expiration_date",
                                "message": "an EXEMPT determination carries no approval period; expiration_date must be the empty string",
                            }
                        )
            else:
                if expiration_date != "":
                    errors.append(
                        {
                            "field": "expiration_date",
                            "message": (
                                f"a {decision} determination carries no approval period; expiration_date must be "
                                "the empty string"
                            ),
                        }
                    )

            if decision in ("CONDITIONAL", "DISAPPROVED") and not conditions:
                errors.append(
                    {
                        "field": "conditions",
                        "message": (
                            f"a {decision} determination requires non-empty conditions stating the required "
                            "modifications or the reasons"
                        ),
                    }
                )
            if decision == "APPROVED" and conditions:
                errors.append(
                    {
                        "field": "conditions",
                        "message": "an APPROVED determination carries no conditions; conditions must be empty",
                    }
                )

            competing = sorted(
                existing.decision_id
                for existing in self.config.irb_decisions.values()
                if existing.application_id == application_id
                and existing.status == "CURRENT"
                and existing.decision_id != decision_id
            )
            if competing:
                errors.append(
                    {
                        "field": "decision_id",
                        "message": (
                            f"application {application_id} already holds CURRENT decision {competing[0]}; "
                            "a second CURRENT decision cannot be issued"
                        ),
                    }
                )
        else:
            if latest is None:
                errors.append(
                    {
                        "field": "status",
                        "message": (
                            f"there is no standing decision {decision_id} to withdraw; issue a CURRENT APPROVED "
                            "version first"
                        ),
                    }
                )
            elif latest.status != "CURRENT" or latest.decision != "APPROVED":
                if latest.status != "WITHDRAWN":
                    errors.append(
                        {
                            "field": "status",
                            "message": (
                                f"decision {decision_id} version {latest.decision_version} is {latest.status} "
                                f"{latest.decision}; only a CURRENT APPROVED determination can be withdrawn"
                            ),
                        }
                    )
            else:
                evaluation["review_meeting_date"] = latest.review_meeting_date
                evaluation["expedited_reviewer_member_id"] = latest.expedited_reviewer_member_id
                if latest.review_meeting_date != "":
                    evaluation["review_basis"] = "CONVENED_MEETING"
                    evaluation["review_basis_date"] = latest.review_meeting_date
                elif latest.expedited_reviewer_member_id != "":
                    evaluation["review_basis"] = "DESIGNATED_REVIEWER"
                    expedited = self.config.expedited_reviews.get(latest.application_id)
                    evaluation["review_basis_date"] = (
                        expedited.review_date if expedited is not None else ""
                    )
                if decision != latest.decision:
                    errors.append(
                        {
                            "field": "decision",
                            "message": (
                                f"a WITHDRAWN version must carry the prior determination {latest.decision}, "
                                f"not {decision}"
                            ),
                        }
                    )
                if expiration_date != latest.expiration_date:
                    errors.append(
                        {
                            "field": "expiration_date",
                            "message": (
                                "a WITHDRAWN version must carry the prior expiration_date "
                                f"'{latest.expiration_date}'"
                            ),
                        }
                    )
                if not conditions:
                    errors.append(
                        {
                            "field": "conditions",
                            "message": "a WITHDRAWN version requires non-empty reasons in conditions",
                        }
                    )
                if decision_date < latest.decision_date:
                    errors.append(
                        {
                            "field": "decision_date",
                            "message": (
                                f"decision_date {decision_date} is before the prior version decision_date "
                                f"{latest.decision_date}"
                            ),
                        }
                    )
        return evaluation

    # ---------------- handoff tools ----------------

    @tool
    def import_protocol_application(
        self,
        application_id: str,
        application_version: int,
        protocol_id: str,
        protocol_version: int,
        site_id: str,
        principal_investigator_id: str,
        submission_date: str,
        review_type: Literal["FULL_BOARD", "EXPEDITED", "EXEMPT"],
        status: Literal["SUBMITTED", "WITHDRAWN"],
    ) -> dict:
        """Receive one version of a protocol application exported by Riverbend Oncology Research and store it verbatim.

        The stored version becomes current for its application_id; earlier versions stay readable. A repeat or an
        older application_version is refused, as is any version arriving after the application was withdrawn, and
        any version citing a protocol_version other than the one already stored for that application_id (a new
        protocol version must arrive under a new application_id).

        Args:
            application_id: Application business identifier supplied by the site, e.g. IRA-2026-044.
            application_version: Positive application version; must exceed the highest version already stored.
            protocol_id: Protocol under review; only ONC-2026-014 is in reference data.
            protocol_version: Sponsor protocol version submitted for; positive integer.
            site_id: Site covered; only SITE-RB-03 is in reference data.
            principal_investigator_id: Investigator identifier as asserted by the site, preserved verbatim.
            submission_date: America/New_York calendar date the site submitted (YYYY-MM-DD); not later than today.
            review_type: FULL_BOARD, EXPEDITED or EXEMPT; fixes the review basis a decision will need.
            status: SUBMITTED or WITHDRAWN; a WITHDRAWN version ends the application.

        Returns:
            The stored application version with every received wire value plus received_at and is_current; list it
            again with list_protocol_applications.
        """
        for name, value in (
            ("application_id", application_id),
            ("protocol_id", protocol_id),
            ("site_id", site_id),
            ("principal_investigator_id", principal_investigator_id),
        ):
            if not isinstance(value, str) or value == "":
                return self._refuse("invalid_request", f"{name} must be a non-empty string", name)
        if not self._is_int(application_version) or application_version < 1:
            return self._refuse(
                "invalid_request", "application_version must be a positive integer", "application_version"
            )
        if not self._is_int(protocol_version) or protocol_version < 1:
            return self._refuse("invalid_request", "protocol_version must be a positive integer", "protocol_version")
        if protocol_id != PROTOCOL_ID:
            return self._refuse(
                "precondition_failed",
                f"protocol_id '{protocol_id}' is not the reference protocol {PROTOCOL_ID}",
                "protocol_id",
            )
        if site_id != SITE_ID:
            return self._refuse(
                "precondition_failed", f"site_id '{site_id}' is not the reference site {SITE_ID}", "site_id"
            )
        if review_type not in REVIEW_TYPES:
            return self._refuse(
                "invalid_request", "review_type must be FULL_BOARD, EXPEDITED or EXEMPT", "review_type"
            )
        if status not in APPLICATION_STATUSES:
            return self._refuse("invalid_request", "status must be SUBMITTED or WITHDRAWN", "status")
        if not self._is_date(submission_date):
            return self._refuse(
                "invalid_request", "submission_date must be a calendar date in YYYY-MM-DD form", "submission_date"
            )
        today = self._today()
        if submission_date > today:
            return self._refuse(
                "precondition_failed",
                f"submission_date {submission_date} is after today ({today})",
                "submission_date",
            )

        versions = self._app_versions(application_id)
        if versions:
            highest = versions[-1]
            if highest.status == "WITHDRAWN":
                return self._refuse(
                    "precondition_failed",
                    (
                        f"application {application_id} version {highest.application_version} is WITHDRAWN; the "
                        "application is closed and a new application_id is required"
                    ),
                    "application_id",
                )
            for stored in versions:
                if stored.protocol_version != protocol_version:
                    return self._refuse(
                        "precondition_failed",
                        (
                            f"protocol_version {protocol_version} differs from stored protocol_version "
                            f"{stored.protocol_version} for {application_id}; a new protocol version requires a new "
                            "application_id"
                        ),
                        "protocol_version",
                    )
            if application_version == highest.application_version:
                return self._refuse(
                    "duplicate_import",
                    (
                        f"application_version {application_version} for {application_id} is already stored; "
                        "no write performed"
                    ),
                    "application_version",
                )
            if application_version < highest.application_version:
                return self._refuse(
                    "precondition_failed",
                    (
                        f"application_version {application_version} is older than the stored version "
                        f"{highest.application_version} for {application_id}"
                    ),
                    "application_version",
                )

        record = ReceivedProtocolApplication(
            application_id=application_id,
            application_version=application_version,
            protocol_id=protocol_id,
            protocol_version=protocol_version,
            site_id=site_id,
            principal_investigator_id=principal_investigator_id,
            submission_date=submission_date,
            review_type=review_type,
            status=status,
            received_at=self.config.current_time,
        )
        self.config.protocol_applications[self._app_key(application_id, application_version)] = record
        return self._application_row(record, application_version)

    @tool
    def import_sae_report(
        self,
        sae_id: str,
        report_version: int,
        protocol_id: str,
        protocol_version: int,
        site_id: str,
        subject_id: str,
        event_term: str,
        onset_date: str,
        awareness_date: str,
        severity: Literal["SERIOUS"],
        causality: Literal[
            "NOT_RELATED", "UNLIKELY_RELATED", "POSSIBLY_RELATED", "PROBABLY_RELATED", "RELATED"
        ],
        status: Literal["SUBMITTED", "WITHDRAWN"],
    ) -> dict:
        """Receive one version of a serious adverse event report exported by Riverbend Oncology Research and store it verbatim.

        Every legal site version is accepted, including a higher report_version that corrects an event or awareness
        date; a WITHDRAWN version is terminal and blocks any later version of the same sae_id.

        Args:
            sae_id: Report business identifier supplied by the site, e.g. SAE-2026-0005.
            report_version: Positive report version; must exceed the highest version already stored.
            protocol_id: Protocol the subject was treated under; only ONC-2026-014 is in reference data.
            protocol_version: Sponsor protocol version as asserted by the site; positive integer.
            site_id: Site of the event; only SITE-RB-03 is in reference data.
            subject_id: Opaque peer subject reference, preserved verbatim and not validated.
            event_term: Event description exactly as reported.
            onset_date: America/New_York calendar date the event began (YYYY-MM-DD); not after awareness_date.
            awareness_date: America/New_York calendar date the site became aware (YYYY-MM-DD); not later than today.
            severity: Always SERIOUS.
            causality: NOT_RELATED, UNLIKELY_RELATED, POSSIBLY_RELATED, PROBABLY_RELATED or RELATED.
            status: SUBMITTED or WITHDRAWN.

        Returns:
            The stored report version with every received wire value plus received_at; review it with
            record_sae_review and read it back with list_sae_reports.
        """
        for name, value in (
            ("sae_id", sae_id),
            ("protocol_id", protocol_id),
            ("site_id", site_id),
            ("subject_id", subject_id),
            ("event_term", event_term),
        ):
            if not isinstance(value, str) or value == "":
                return self._refuse("invalid_request", f"{name} must be a non-empty string", name)
        if not self._is_int(report_version) or report_version < 1:
            return self._refuse("invalid_request", "report_version must be a positive integer", "report_version")
        if not self._is_int(protocol_version) or protocol_version < 1:
            return self._refuse("invalid_request", "protocol_version must be a positive integer", "protocol_version")
        if protocol_id != PROTOCOL_ID:
            return self._refuse(
                "precondition_failed",
                f"protocol_id '{protocol_id}' is not the reference protocol {PROTOCOL_ID}",
                "protocol_id",
            )
        if site_id != SITE_ID:
            return self._refuse(
                "precondition_failed", f"site_id '{site_id}' is not the reference site {SITE_ID}", "site_id"
            )
        if severity != "SERIOUS":
            return self._refuse("invalid_request", "severity must be SERIOUS", "severity")
        if causality not in CAUSALITIES:
            return self._refuse(
                "invalid_request",
                "causality must be NOT_RELATED, UNLIKELY_RELATED, POSSIBLY_RELATED, PROBABLY_RELATED or RELATED",
                "causality",
            )
        if status not in SAE_STATUSES:
            return self._refuse("invalid_request", "status must be SUBMITTED or WITHDRAWN", "status")
        if not self._is_date(onset_date):
            return self._refuse(
                "invalid_request", "onset_date must be a calendar date in YYYY-MM-DD form", "onset_date"
            )
        if not self._is_date(awareness_date):
            return self._refuse(
                "invalid_request", "awareness_date must be a calendar date in YYYY-MM-DD form", "awareness_date"
            )
        if onset_date > awareness_date:
            return self._refuse(
                "invalid_request", "onset_date must not be after awareness_date", "onset_date"
            )
        today = self._today()
        if awareness_date > today:
            return self._refuse(
                "precondition_failed",
                f"awareness_date {awareness_date} is after today ({today})",
                "awareness_date",
            )

        versions = self._sae_versions(sae_id)
        if versions:
            highest = versions[-1]
            if highest.status == "WITHDRAWN":
                return self._refuse(
                    "precondition_failed",
                    (
                        f"report {sae_id} version {highest.report_version} is WITHDRAWN; the report is terminal and "
                        "cannot be superseded"
                    ),
                    "sae_id",
                )
            if report_version == highest.report_version:
                return self._refuse(
                    "duplicate_import",
                    f"report_version {report_version} for {sae_id} is already stored; no write performed",
                    "report_version",
                )
            if report_version < highest.report_version:
                return self._refuse(
                    "precondition_failed",
                    (
                        f"report_version {report_version} is older than the stored version "
                        f"{highest.report_version} for {sae_id}"
                    ),
                    "report_version",
                )

        record = ReceivedSaeReport(
            sae_id=sae_id,
            report_version=report_version,
            protocol_id=protocol_id,
            protocol_version=protocol_version,
            site_id=site_id,
            subject_id=subject_id,
            event_term=event_term,
            onset_date=onset_date,
            awareness_date=awareness_date,
            severity=severity,
            causality=causality,
            status=status,
            received_at=self.config.current_time,
        )
        self.config.sae_reports[self._sae_key(sae_id, report_version)] = record
        return self._sae_wire(record)

    @tool
    def export_irb_decision(
        self,
        decision_id: str,
        application_id: str,
        decision: Literal["APPROVED", "CONDITIONAL", "DEFERRED", "DISAPPROVED"],
        decision_date: str,
        expiration_date: str,
        conditions: List[str],
        status: Literal["CURRENT", "WITHDRAWN"],
    ) -> dict:
        """Issue a new versioned IRB determination or withdraw a standing approval, and export it on the shared decision wire.

        decision_version is derived (1 for a new decision_id, highest stored + 1 otherwise) and protocol_id,
        protocol_version and site_id are copied from the application's current version. The named review basis must
        already be recorded: a convened session that lists the application and met quorum, or a designated expedited
        reviewer who may not disapprove. Every earlier version of this decision_id becomes SUPERSEDED.

        Args:
            decision_id: IRB decision identifier; reuse it for a corrected version of the same application, use a new one for a new application or protocol version.
            application_id: Received application being decided; its current version supplies protocol_id, protocol_version and site_id.
            decision: APPROVED, CONDITIONAL, DEFERRED or DISAPPROVED.
            decision_date: America/New_York determination date (YYYY-MM-DD); not after today and not before the application submission_date or the review basis date.
            expiration_date: America/New_York date the approval period ends (YYYY-MM-DD), or the empty string when the version carries no approval period.
            conditions: Required modifications, deferral items, disapproval reasons or withdrawal reasons; empty when nothing applies.
            status: CURRENT to issue a determination, WITHDRAWN to withdraw a standing APPROVED decision terminally.

        Returns:
            The stored decision version as the eleven wire fields (decision_id, decision_version, application_id,
            protocol_id, protocol_version, site_id, decision, decision_date, expiration_date, conditions, status);
            read it back with list_irb_decisions.
        """
        argument_error = self._check_decision_arguments(
            decision_id, application_id, decision, decision_date, expiration_date, conditions, status
        )
        if argument_error is not None:
            return argument_error
        application = self._current_application(application_id)
        if application is None:
            return self._refuse("not_found", f"no received application {application_id}", "application_id")

        evaluation = self._evaluate_decision(
            application,
            decision_id,
            application_id,
            decision,
            decision_date,
            expiration_date,
            conditions,
            status,
        )
        if evaluation["errors"]:
            first = evaluation["errors"][0]
            return self._refuse("precondition_failed", first["message"], first["field"])

        record = IrbDecision(
            decision_id=decision_id,
            decision_version=evaluation["decision_version"],
            application_id=application_id,
            protocol_id=evaluation["protocol_id"],
            protocol_version=evaluation["protocol_version"],
            site_id=evaluation["site_id"],
            decision=decision,
            decision_date=decision_date,
            expiration_date=expiration_date,
            conditions=list(conditions),
            status=status,
            review_meeting_date=evaluation["review_meeting_date"],
            expedited_reviewer_member_id=evaluation["expedited_reviewer_member_id"],
            issued_at=self.config.current_time,
        )
        for existing in self.config.irb_decisions.values():
            if existing.decision_id == decision_id and existing.status == "CURRENT":
                existing.status = "SUPERSEDED"
        self.config.irb_decisions[
            self._decision_key(decision_id, record.decision_version)
        ] = record
        return self._decision_wire(record)

    @tool
    def preview_irb_decision(
        self,
        decision_id: str,
        application_id: str,
        decision: Literal["APPROVED", "CONDITIONAL", "DEFERRED", "DISAPPROVED"],
        decision_date: str,
        expiration_date: str,
        conditions: List[str],
        status: Literal["CURRENT", "WITHDRAWN"],
    ) -> dict:
        """Run the export_irb_decision validation without writing anything, showing whether a determination is issuable.

        The response reports the decision_version that would be issued, the protocol values that would be copied from
        the application, the review basis that would be recorded, the approval-period arithmetic, and every field
        error that currently blocks the export.

        Args:
            decision_id: Decision identifier the export would use.
            application_id: Received application the decision would name.
            decision: APPROVED, CONDITIONAL, DEFERRED or DISAPPROVED.
            decision_date: Proposed America/New_York determination date (YYYY-MM-DD).
            expiration_date: Proposed America/New_York end-of-approval date (YYYY-MM-DD), or the empty string.
            conditions: Proposed condition strings.
            status: CURRENT or WITHDRAWN.

        Returns:
            An object with eligible, decision_version, application_id, protocol_id, protocol_version, site_id,
            review_basis (CONVENED_MEETING, DESIGNATED_REVIEWER or NONE), review_basis_date,
            expedited_reviewer_member_id, expiration_required, max_expiration_date and an errors list of
            {field, message} entries.
        """
        argument_error = self._check_decision_arguments(
            decision_id, application_id, decision, decision_date, expiration_date, conditions, status
        )
        if argument_error is not None:
            return argument_error
        application = self._current_application(application_id)
        if application is None:
            return self._refuse("not_found", f"no received application {application_id}", "application_id")

        evaluation = self._evaluate_decision(
            application,
            decision_id,
            application_id,
            decision,
            decision_date,
            expiration_date,
            conditions,
            status,
        )
        return {
            "eligible": not evaluation["errors"],
            "decision_version": evaluation["decision_version"],
            "application_id": evaluation["application_id"],
            "protocol_id": evaluation["protocol_id"],
            "protocol_version": evaluation["protocol_version"],
            "site_id": evaluation["site_id"],
            "review_basis": evaluation["review_basis"],
            "review_basis_date": evaluation["review_basis_date"],
            "expedited_reviewer_member_id": evaluation["expedited_reviewer_member_id"],
            "expiration_required": evaluation["expiration_required"],
            "max_expiration_date": evaluation["max_expiration_date"],
            "errors": evaluation["errors"],
        }

    # ---------------- review basis tools ----------------

    @tool
    def record_convened_meeting(
        self,
        meeting_date: str,
        attending_member_ids: List[str],
        reviewed_application_ids: List[str],
    ) -> dict:
        """Record the attendance and reviewed applications of a convened IRB session and compute its quorum.

        Quorum requires more than half of the seven voting members present and at least one attending member with a
        NONSCIENTIFIC primary concern. A session may be re-recorded only until an exported decision cites it for a
        listed application; a session that failed quorum stays readable but never supports a FULL_BOARD decision.

        Args:
            meeting_date: America/New_York date of a published scheduled session (YYYY-MM-DD), not later than today.
            attending_member_ids: Roster member ids present at the session; unknown ids are refused.
            reviewed_application_ids: Received application ids the session reviewed; each must have been submitted by meeting_date.

        Returns:
            The session record with attending_member_ids, reviewed_application_ids, voting_members_present,
            voting_members_total, includes_nonscientific, quorum_met and recorded_at.
        """
        if not self._is_date(meeting_date):
            return self._refuse(
                "invalid_request", "meeting_date must be a calendar date in YYYY-MM-DD form", "meeting_date"
            )
        if meeting_date not in self.config.scheduled_sessions:
            return self._refuse(
                "precondition_failed", f"meeting_date {meeting_date} is not a scheduled IRB session", "meeting_date"
            )
        today = self._today()
        if meeting_date > today:
            return self._refuse(
                "precondition_failed",
                f"meeting_date {meeting_date} is after today ({today})",
                "meeting_date",
            )
        if not isinstance(attending_member_ids, list):
            return self._refuse(
                "invalid_request",
                "attending_member_ids must be a list of roster member ids",
                "attending_member_ids",
            )
        attending: List[str] = []
        for member_id in attending_member_ids:
            if not isinstance(member_id, str) or member_id == "":
                return self._refuse(
                    "invalid_request",
                    "attending_member_ids must contain roster member ids",
                    "attending_member_ids",
                )
            if member_id not in self.config.irb_members:
                return self._refuse(
                    "precondition_failed",
                    f"member {member_id} is not on the IRB roster",
                    "attending_member_ids",
                )
            if member_id not in attending:
                attending.append(member_id)
        if not isinstance(reviewed_application_ids, list):
            return self._refuse(
                "invalid_request",
                "reviewed_application_ids must be a list of received application ids",
                "reviewed_application_ids",
            )
        reviewed: List[str] = []
        for application_id in reviewed_application_ids:
            if not isinstance(application_id, str) or application_id == "":
                return self._refuse(
                    "invalid_request",
                    "reviewed_application_ids must contain received application ids",
                    "reviewed_application_ids",
                )
            current = self._current_application(application_id)
            if current is None:
                return self._refuse(
                    "not_found", f"no received application {application_id}", "reviewed_application_ids"
                )
            if current.submission_date > meeting_date:
                return self._refuse(
                    "precondition_failed",
                    (
                        f"application {application_id} version {current.application_version} was submitted "
                        f"{current.submission_date}, after meeting_date {meeting_date}"
                    ),
                    "reviewed_application_ids",
                )
            if application_id not in reviewed:
                reviewed.append(application_id)

        existing = self.config.convened_meetings.get(meeting_date)
        if existing is not None:
            cited = any(
                decision.review_meeting_date == meeting_date
                and decision.application_id in existing.reviewed_application_ids
                for decision in self.config.irb_decisions.values()
            )
            if cited:
                return self._refuse(
                    "precondition_failed",
                    (
                        f"meeting {meeting_date} is the recorded review basis of an exported decision and can no "
                        "longer be re-recorded"
                    ),
                    "meeting_date",
                )

        voting_total = sum(1 for member in self.config.irb_members.values() if member.voting)
        voting_present = sum(1 for member_id in attending if self.config.irb_members[member_id].voting)
        includes_nonscientific = any(
            self.config.irb_members[member_id].primary_concern == "NONSCIENTIFIC" for member_id in attending
        )
        quorum_met = voting_present * 2 > voting_total and includes_nonscientific

        record = ConvenedMeeting(
            meeting_date=meeting_date,
            attending_member_ids=attending,
            reviewed_application_ids=reviewed,
            voting_members_present=voting_present,
            voting_members_total=voting_total,
            includes_nonscientific=includes_nonscientific,
            quorum_met=quorum_met,
            recorded_at=self.config.current_time,
        )
        self.config.convened_meetings[meeting_date] = record
        return self._meeting_row(record)

    @tool
    def record_expedited_review(
        self,
        application_id: str,
        reviewer_member_id: str,
        review_date: str,
    ) -> dict:
        """Record the designated reviewer's expedited review of an EXPEDITED application, the basis for an EXPEDITED decision.

        One review is kept per application and may be replaced only until a decision has been exported for that
        application. An expedited reviewer may never disapprove; that limit is enforced when a decision is exported.

        Args:
            application_id: Received application whose current version is SUBMITTED with review_type EXPEDITED.
            reviewer_member_id: Roster member who performed the review; must be a voting member.
            review_date: America/New_York date of the review (YYYY-MM-DD); on or after the application submission_date and not later than today.

        Returns:
            The expedited review record with application_id, reviewer_member_id, review_date and recorded_at; list it
            with list_expedited_reviews.
        """
        if not isinstance(application_id, str) or application_id == "":
            return self._refuse("invalid_request", "application_id must be a non-empty string", "application_id")
        current = self._current_application(application_id)
        if current is None:
            return self._refuse("not_found", f"no received application {application_id}", "application_id")
        if current.status != "SUBMITTED":
            return self._refuse(
                "precondition_failed",
                (
                    f"application {application_id} version {current.application_version} is {current.status}; "
                    "only a SUBMITTED application can be reviewed"
                ),
                "application_id",
            )
        if current.review_type != "EXPEDITED":
            return self._refuse(
                "precondition_failed",
                (
                    f"application {application_id} specifies review_type {current.review_type}; a designated "
                    "expedited review applies only to EXPEDITED applications"
                ),
                "application_id",
            )
        if not isinstance(reviewer_member_id, str) or reviewer_member_id == "":
            return self._refuse(
                "invalid_request", "reviewer_member_id must be a non-empty string", "reviewer_member_id"
            )
        member = self.config.irb_members.get(reviewer_member_id)
        if member is None:
            return self._refuse(
                "precondition_failed",
                f"reviewer {reviewer_member_id} is not on the IRB roster",
                "reviewer_member_id",
            )
        if not member.voting:
            return self._refuse(
                "precondition_failed",
                f"reviewer {reviewer_member_id} is not a voting member",
                "reviewer_member_id",
            )
        if not self._is_date(review_date):
            return self._refuse(
                "invalid_request", "review_date must be a calendar date in YYYY-MM-DD form", "review_date"
            )
        today = self._today()
        if review_date > today:
            return self._refuse(
                "precondition_failed",
                f"review_date {review_date} is after today ({today})",
                "review_date",
            )
        if review_date < current.submission_date:
            return self._refuse(
                "precondition_failed",
                (
                    f"review_date {review_date} is before the application submission_date "
                    f"{current.submission_date}"
                ),
                "review_date",
            )
        if any(
            decision.application_id == application_id for decision in self.config.irb_decisions.values()
        ):
            return self._refuse(
                "precondition_failed",
                (
                    f"a decision has already been exported for application {application_id}; its expedited review "
                    "basis is fixed"
                ),
                "application_id",
            )

        record = ExpeditedReview(
            application_id=application_id,
            reviewer_member_id=reviewer_member_id,
            review_date=review_date,
            recorded_at=self.config.current_time,
        )
        self.config.expedited_reviews[application_id] = record
        return self._expedited_row(record)

    @tool
    def record_sae_review(
        self,
        sae_id: str,
        report_version: int,
        unexpected: bool,
        related_or_possibly_related: bool,
        greater_risk_than_known: bool,
        required_action: Literal[
            "NONE", "REQUEST_MODIFICATIONS", "REFER_TO_CONVENED_BOARD", "WITHDRAW_APPROVAL"
        ],
    ) -> dict:
        """Record the board's unanticipated-problem determination for the current version of a received SAE report.

        The determination is derived and never caller-supplied: UPIRSO only when all three OHRP criteria are true,
        otherwise NOT_UPIRSO. Referral to the convened board or withdrawal of approval is refused for a NOT_UPIRSO
        finding. Re-recording replaces the review of that same version and refreshes reviewed_at.

        Args:
            sae_id: Received report being reviewed.
            report_version: Version under review; must be the current version of the report.
            unexpected: Criterion 1: unexpected in nature, severity or frequency.
            related_or_possibly_related: Criterion 2: related or possibly related to participation.
            greater_risk_than_known: Criterion 3: suggests greater risk than previously known.
            required_action: NONE, REQUEST_MODIFICATIONS, REFER_TO_CONVENED_BOARD or WITHDRAW_APPROVAL; the last two require UPIRSO.

        Returns:
            The stored review with sae_id, report_version, the three criteria, the derived determination,
            required_action and reviewed_at; the same review appears in list_sae_reports.
        """
        if not isinstance(sae_id, str) or sae_id == "":
            return self._refuse("invalid_request", "sae_id must be a non-empty string", "sae_id")
        if not self._is_int(report_version) or report_version < 1:
            return self._refuse("invalid_request", "report_version must be a positive integer", "report_version")
        for name, value in (
            ("unexpected", unexpected),
            ("related_or_possibly_related", related_or_possibly_related),
            ("greater_risk_than_known", greater_risk_than_known),
        ):
            if not isinstance(value, bool):
                return self._refuse("invalid_request", f"{name} must be a boolean", name)
        if required_action not in SAE_ACTIONS:
            return self._refuse(
                "invalid_request",
                "required_action must be NONE, REQUEST_MODIFICATIONS, REFER_TO_CONVENED_BOARD or WITHDRAW_APPROVAL",
                "required_action",
            )
        current = self._current_sae(sae_id)
        if current is None:
            return self._refuse("not_found", f"no received SAE report {sae_id}", "sae_id")
        if report_version != current.report_version:
            return self._refuse(
                "precondition_failed",
                (
                    f"report_version {report_version} is not the current version of {sae_id} "
                    f"(current version is {current.report_version})"
                ),
                "report_version",
            )
        if current.status != "SUBMITTED":
            return self._refuse(
                "precondition_failed",
                f"report {sae_id} version {report_version} is WITHDRAWN and cannot be reviewed",
                "report_version",
            )

        determination = (
            "UPIRSO"
            if unexpected and related_or_possibly_related and greater_risk_than_known
            else "NOT_UPIRSO"
        )
        if determination == "NOT_UPIRSO" and required_action in (
            "REFER_TO_CONVENED_BOARD",
            "WITHDRAW_APPROVAL",
        ):
            return self._refuse(
                "precondition_failed",
                (
                    f"required_action {required_action} requires an UPIRSO determination; the recorded criteria "
                    "give NOT_UPIRSO"
                ),
                "required_action",
            )

        record = SaeReviewRecord(
            sae_id=sae_id,
            report_version=report_version,
            unexpected=unexpected,
            related_or_possibly_related=related_or_possibly_related,
            greater_risk_than_known=greater_risk_than_known,
            determination=determination,
            required_action=required_action,
            reviewed_at=self.config.current_time,
        )
        self.config.sae_reviews[self._sae_key(sae_id, report_version)] = record
        return {
            "sae_id": record.sae_id,
            "report_version": record.report_version,
            "unexpected": record.unexpected,
            "related_or_possibly_related": record.related_or_possibly_related,
            "greater_risk_than_known": record.greater_risk_than_known,
            "determination": record.determination,
            "required_action": record.required_action,
            "reviewed_at": record.reviewed_at,
        }

    # ---------------- read tools ----------------

    @tool
    def list_protocol_applications(
        self,
        application_id: Optional[str] = None,
        protocol_id: Optional[str] = None,
        protocol_version: Optional[int] = None,
        site_id: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List every retained received application version, newest version first, marking which version is current.

        Superseded versions are never collapsed, so the coordinator can confirm what the site most recently sent
        before recording a review basis or issuing a decision.

        Args:
            application_id: Restrict to one application and all of its versions.
            protocol_id: Restrict to one protocol.
            protocol_version: Restrict to one sponsor protocol version.
            site_id: Restrict to one site.
            limit: Maximum rows returned, 1 to 200; default 50.
            offset: Rows to skip; default 0.

        Returns:
            An object with total (matching rows before paging) and applications, a list of rows carrying the received
            wire values plus received_at and is_current; page with limit and offset.
        """
        pagination_error = self._pagination_error(limit, offset)
        if pagination_error is not None:
            return pagination_error
        for name, value in (
            ("application_id", application_id),
            ("protocol_id", protocol_id),
            ("site_id", site_id),
        ):
            if value is not None and (not isinstance(value, str) or value == ""):
                return self._refuse("invalid_request", f"{name} must be a non-empty string", name)
        if protocol_version is not None and (not self._is_int(protocol_version) or protocol_version < 1):
            return self._refuse(
                "invalid_request", "protocol_version must be a positive integer", "protocol_version"
            )

        current_versions: Dict[str, int] = {}
        for application in self.config.protocol_applications.values():
            known = current_versions.get(application.application_id, 0)
            if application.application_version > known:
                current_versions[application.application_id] = application.application_version

        rows = []
        for application in self.config.protocol_applications.values():
            if application_id is not None and application.application_id != application_id:
                continue
            if protocol_id is not None and application.protocol_id != protocol_id:
                continue
            if protocol_version is not None and application.protocol_version != protocol_version:
                continue
            if site_id is not None and application.site_id != site_id:
                continue
            rows.append(
                self._application_row(
                    application, current_versions.get(application.application_id, application.application_version)
                )
            )
        rows.sort(key=lambda row: (row["application_id"], -row["application_version"]))
        return {"total": len(rows), "applications": rows[offset : offset + limit]}

    @tool
    def list_irb_decisions(
        self,
        decision_id: Optional[str] = None,
        application_id: Optional[str] = None,
        protocol_id: Optional[str] = None,
        protocol_version: Optional[int] = None,
        status: Optional[Literal["CURRENT", "SUPERSEDED", "WITHDRAWN"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List issued decisions with every wire value and every retained version, highest decision_version first.

        Each row adds the recorded review basis and the derived is_effective_approval, which is true only for an
        APPROVED CURRENT version whose expiration_date is still in the future; on and after expiration_date the
        approval is no longer effective even though its status stays CURRENT.

        Args:
            decision_id: Restrict to one decision and all of its versions.
            application_id: Restrict to decisions on one application.
            protocol_id: Restrict to one protocol.
            protocol_version: Restrict to one sponsor protocol version.
            status: Restrict to CURRENT, SUPERSEDED or WITHDRAWN.
            limit: Maximum rows returned, 1 to 200; default 50.
            offset: Rows to skip; default 0.

        Returns:
            An object with total (matching rows before paging) and decisions, a list of rows carrying the eleven wire
            fields plus review_meeting_date, expedited_reviewer_member_id, issued_at and is_effective_approval.
        """
        pagination_error = self._pagination_error(limit, offset)
        if pagination_error is not None:
            return pagination_error
        for name, value in (
            ("decision_id", decision_id),
            ("application_id", application_id),
            ("protocol_id", protocol_id),
        ):
            if value is not None and (not isinstance(value, str) or value == ""):
                return self._refuse("invalid_request", f"{name} must be a non-empty string", name)
        if protocol_version is not None and (not self._is_int(protocol_version) or protocol_version < 1):
            return self._refuse(
                "invalid_request", "protocol_version must be a positive integer", "protocol_version"
            )
        if status is not None and status not in DECISION_STATUSES:
            return self._refuse(
                "invalid_request", "status must be CURRENT, SUPERSEDED or WITHDRAWN", "status"
            )

        rows = []
        for decision in self.config.irb_decisions.values():
            if decision_id is not None and decision.decision_id != decision_id:
                continue
            if application_id is not None and decision.application_id != application_id:
                continue
            if protocol_id is not None and decision.protocol_id != protocol_id:
                continue
            if protocol_version is not None and decision.protocol_version != protocol_version:
                continue
            if status is not None and decision.status != status:
                continue
            rows.append(self._decision_row(decision))
        rows.sort(key=lambda row: (row["decision_id"], -row["decision_version"]))
        return {"total": len(rows), "decisions": rows[offset : offset + limit]}

    @tool
    def list_sae_reports(
        self,
        sae_id: Optional[str] = None,
        subject_id: Optional[str] = None,
        protocol_id: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List received SAE report versions with their wire values and the board's review state, highest version first.

        A version whose current report has not been reviewed shows determination PENDING; a review of a version that
        has since been superseded stays readable but is no longer the current review.

        Args:
            sae_id: Restrict to one report and all of its versions.
            subject_id: Restrict to one opaque peer subject reference.
            protocol_id: Restrict to one protocol.
            limit: Maximum rows returned, 1 to 200; default 50.
            offset: Rows to skip; default 0.

        Returns:
            An object with total (matching rows before paging) and reports, a list of rows carrying the twelve wire
            fields plus received_at, is_current, determination and a review object (or null when unreviewed).
        """
        pagination_error = self._pagination_error(limit, offset)
        if pagination_error is not None:
            return pagination_error
        for name, value in (
            ("sae_id", sae_id),
            ("subject_id", subject_id),
            ("protocol_id", protocol_id),
        ):
            if value is not None and (not isinstance(value, str) or value == ""):
                return self._refuse("invalid_request", f"{name} must be a non-empty string", name)

        current_versions: Dict[str, int] = {}
        for report in self.config.sae_reports.values():
            known = current_versions.get(report.sae_id, 0)
            if report.report_version > known:
                current_versions[report.sae_id] = report.report_version

        rows = []
        for report in self.config.sae_reports.values():
            if sae_id is not None and report.sae_id != sae_id:
                continue
            if subject_id is not None and report.subject_id != subject_id:
                continue
            if protocol_id is not None and report.protocol_id != protocol_id:
                continue
            rows.append(
                self._sae_row(report, current_versions.get(report.sae_id, report.report_version))
            )
        rows.sort(key=lambda row: (row["sae_id"], -row["report_version"]))
        return {"total": len(rows), "reports": rows[offset : offset + limit]}

    @tool
    def list_convened_meetings(
        self,
        meeting_date: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List recorded convened sessions with their quorum calculation, latest meeting_date first.

        used_as_review_basis is true once an exported decision cites the session for a listed application, after which
        the session can no longer be re-recorded.

        Args:
            meeting_date: Restrict to one session date (YYYY-MM-DD).
            limit: Maximum rows returned, 1 to 200; default 50.
            offset: Rows to skip; default 0.

        Returns:
            An object with total (matching rows before paging) and meetings, a list of rows carrying
            meeting_date, attending_member_ids, reviewed_application_ids, voting_members_present,
            voting_members_total, includes_nonscientific, quorum_met, recorded_at and used_as_review_basis.
        """
        pagination_error = self._pagination_error(limit, offset)
        if pagination_error is not None:
            return pagination_error
        if meeting_date is not None and not self._is_date(meeting_date):
            return self._refuse(
                "invalid_request", "meeting_date must be a calendar date in YYYY-MM-DD form", "meeting_date"
            )
        rows = []
        for meeting in self.config.convened_meetings.values():
            if meeting_date is not None and meeting.meeting_date != meeting_date:
                continue
            rows.append(self._meeting_row(meeting))
        rows.sort(key=lambda row: row["meeting_date"], reverse=True)
        return {"total": len(rows), "meetings": rows[offset : offset + limit]}

    @tool
    def list_expedited_reviews(
        self,
        application_id: Optional[str] = None,
        reviewer_member_id: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List recorded designated-reviewer determinations, latest review_date first.

        Args:
            application_id: Restrict to one application.
            reviewer_member_id: Restrict to one roster member.
            limit: Maximum rows returned, 1 to 200; default 50.
            offset: Rows to skip; default 0.

        Returns:
            An object with total (matching rows before paging) and expedited_reviews, a list of rows carrying
            application_id, reviewer_member_id, review_date and recorded_at.
        """
        pagination_error = self._pagination_error(limit, offset)
        if pagination_error is not None:
            return pagination_error
        for name, value in (
            ("application_id", application_id),
            ("reviewer_member_id", reviewer_member_id),
        ):
            if value is not None and (not isinstance(value, str) or value == ""):
                return self._refuse("invalid_request", f"{name} must be a non-empty string", name)
        rows = []
        for review in self.config.expedited_reviews.values():
            if application_id is not None and review.application_id != application_id:
                continue
            if reviewer_member_id is not None and review.reviewer_member_id != reviewer_member_id:
                continue
            rows.append(self._expedited_row(review))
        rows.sort(key=lambda row: (row["review_date"], row["application_id"]), reverse=True)
        return {"total": len(rows), "expedited_reviews": rows[offset : offset + limit]}

    @tool
    def get_reference_data(self) -> dict:
        """Read the fixed reference data the review desk depends on: IRB identity, organizations, protocol, roster and session calendar.

        Incoming wire identifiers never create reference rows, so this read shows only published members, the
        reference protocol and the scheduled convened sessions.

        Returns:
            An object with irb (irb_id, name, time_zone), organizations, protocol (protocol_id, title, phase),
            members (member_id, name, primary_concern, voting, affiliation, role) and scheduled_sessions dates.
        """
        return {
            "irb": {
                "irb_id": self.config.irb.irb_id,
                "name": self.config.irb.name,
                "time_zone": self.config.irb.time_zone,
            },
            "organizations": [
                {
                    "organization_id": organization.organization_id,
                    "name": organization.name,
                    "type": organization.type,
                }
                for organization in sorted(
                    self.config.organizations.values(), key=lambda row: row.organization_id
                )
            ],
            "protocol": {
                "protocol_id": self.config.protocol.protocol_id,
                "title": self.config.protocol.title,
                "phase": self.config.protocol.phase,
            },
            "members": [
                {
                    "member_id": member.member_id,
                    "name": member.name,
                    "primary_concern": member.primary_concern,
                    "voting": member.voting,
                    "affiliation": member.affiliation,
                    "role": member.role,
                }
                for member in sorted(self.config.irb_members.values(), key=lambda row: row.member_id)
            ],
            "scheduled_sessions": sorted(self.config.scheduled_sessions.keys()),
        }


TOOL_CLASS = RiverbendIRB
