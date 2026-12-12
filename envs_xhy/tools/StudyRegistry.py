"""StudyRegistry — Marston Library's public study registry desk.

Registry of record for study registration identifiers, registration dates, sponsors,
numbered protocol versions and results postings (including superseding postings),
cited separately from any DOI.
"""

from __future__ import annotations

import base64
import re
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# --------------------------------------------------------------------------- #
# Closed catalogues
# --------------------------------------------------------------------------- #

REGISTRY_CODES: Dict[str, Dict[str, str]] = {
    "NCT": {
        "name": "ClinicalTrials.gov",
        "operator": "US NLM",
        "pattern": r"^NCT\d{8}$",
        "publishesSubmissionAndPostingDates": "true",
        "mintTemplate": "NCT########",
    },
    "ISRCTN": {
        "name": "ISRCTN registry",
        "operator": "ISRCTN",
        "pattern": r"^ISRCTN\d{8}$",
        "publishesSubmissionAndPostingDates": "false",
        "mintTemplate": "ISRCTN########",
    },
    "EUCTR": {
        "name": "EU Clinical Trials Register",
        "operator": "EMA",
        "pattern": r"^EUCTR\d{4}-\d{6}-\d{2}-[A-Z]{2}$",
        "publishesSubmissionAndPostingDates": "false",
        "mintTemplate": "EUCTR{YYYY}-######-##-CC",
    },
    "ACTRN": {
        "name": "ANZCTR",
        "operator": "Australian New Zealand Clinical Trials Registry",
        "pattern": r"^ACTRN\d{14}$",
        "publishesSubmissionAndPostingDates": "false",
        "mintTemplate": "ACTRN##############",
    },
    "DRKS": {
        "name": "German Clinical Trials Register",
        "operator": "DRKS",
        "pattern": r"^DRKS\d{8}$",
        "publishesSubmissionAndPostingDates": "false",
        "mintTemplate": "DRKS########",
    },
    "ChiCTR": {
        "name": "Chinese Clinical Trial Registry",
        "operator": "ChiCTR",
        "pattern": r"^ChiCTR\d{10}$",
        "publishesSubmissionAndPostingDates": "false",
        "mintTemplate": "ChiCTR##########",
    },
    "CTRI": {
        "name": "Clinical Trials Registry - India",
        "operator": "CTRI",
        "pattern": r"^CTRI/\d{4}/\d{2}/\d{6}$",
        "publishesSubmissionAndPostingDates": "false",
        "mintTemplate": "CTRI/{YYYY}/{MM}/######",
    },
    "UMIN": {
        "name": "UMIN-CTR",
        "operator": "UMIN",
        "pattern": r"^UMIN\d{9}$",
        "publishesSubmissionAndPostingDates": "false",
        "mintTemplate": "UMIN#########",
    },
}

OVERALL_STATUS = [
    "ACTIVE_NOT_RECRUITING",
    "COMPLETED",
    "ENROLLING_BY_INVITATION",
    "NOT_YET_RECRUITING",
    "RECRUITING",
    "SUSPENDED",
    "TERMINATED",
    "UNKNOWN",
    "WITHDRAWN",
]
SPONSOR_CLASS = ["NIH", "FED", "OTHER_GOV", "INDIV", "INDUSTRY", "NETWORK", "AMBIG", "OTHER"]
STUDY_TYPE = ["INTERVENTIONAL", "OBSERVATIONAL", "EXPANDED_ACCESS"]
RESULTS_CONTENT_CODES = [
    "participant_flow",
    "baseline_characteristics",
    "outcome_measures",
    "adverse_events",
    "more_info",
]
REGISTRATION_DATE_BASIS = ["REGISTRY_REGISTRATION", "FIRST_SUBMITTED", "FIRST_POSTED"]
PROTOCOL_CHANGE_REASON = [
    "AMENDMENT",
    "PROTOCOL_CLARIFICATION",
    "SAMPLE_SIZE_CHANGE",
    "OUTCOME_CHANGE",
    "ELIGIBILITY_CHANGE",
    "ADMINISTRATIVE",
]
CORRECTION_REASON = [
    "TYPO",
    "WRONG_DATE",
    "WRONG_SPONSOR",
    "WRONG_IDENTIFIER",
    "DUPLICATE_REGISTRATION",
    "RECORDED_IN_ERROR",
    "SUPERSEDED_BY",
]
RECORD_STATUS = ["ACTIVE", "SUPERSEDED", "WITHDRAWN_BEFORE_ENROLLMENT", "RETIRED"]
POSTING_TYPE = ["SUMMARY", "TABLES", "DOCUMENT"]
ENROLLMENT_TYPE = ["ACTUAL", "ANTICIPATED"]
START_DATE_TYPE = ["ACTUAL", "ANTICIPATED"]
RESULTS_STANDING = ["NONE", "POSTED", "WITHDRAWN"]
PROTOCOL_STATUS = ["CURRENT", "SUPERSEDED", "VOIDED"]
EVENT_TYPES = [
    "REGISTERED",
    "PROTOCOL_VERSION_RECORDED",
    "PROTOCOL_VERSION_CORRECTED",
    "PROTOCOL_VERSION_VOIDED",
    "RESULTS_POSTED",
    "RESULTS_POSTING_WITHDRAWN",
    "REGISTRATION_CORRECTED",
    "OVERALL_STATUS_UPDATED",
    "SUPERSEDED",
    "RETIRED",
]
WITHDRAWAL_REASONS = ["RECORDED_IN_ERROR", "DUPLICATE_REGISTRATION", "TYPO"]
DISCARD_REASONS = ["TYPO", "WRONG_DATE", "WRONG_SPONSOR", "WRONG_IDENTIFIER", "RECORDED_IN_ERROR"]
RETIRE_REASONS = ["RECORDED_IN_ERROR", "WRONG_IDENTIFIER", "DUPLICATE_REGISTRATION"]

ACTOR = "public study registry officer"
TIME_ZONE = "America/Chicago"
REFERENCE_DATE_AT_OPEN = "2026-07-20"


# --------------------------------------------------------------------------- #
# Time helpers (America/Chicago, DST-aware, no wall clock)
# --------------------------------------------------------------------------- #

def _parse_instant(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    return datetime.fromisoformat(text)


def _chi_offset(d: date) -> timedelta:
    """US DST rule: second Sunday of March .. first Sunday of November (CDT, UTC-5)."""
    year = d.year
    march = date(year, 3, 1)
    first_sunday = march + timedelta(days=(6 - march.weekday()) % 7)
    dst_start = first_sunday + timedelta(days=7)
    nov = date(year, 11, 1)
    dst_end = nov + timedelta(days=(6 - nov.weekday()) % 7)
    if dst_start <= d < dst_end:
        return timedelta(hours=-5)
    return timedelta(hours=-6)


def _localize(moment: datetime) -> datetime:
    """Render a UTC-aware instant as an America/Chicago aware datetime."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    utc = moment.astimezone(timezone.utc)
    offset = _chi_offset(utc.date())
    return utc.astimezone(timezone(offset))


def _local_iso(value: str) -> str:
    return _localize(_parse_instant(value)).isoformat()


def _local_date(value: str) -> date:
    return _localize(_parse_instant(value)).date()


def _parse_calendar_date(value: str) -> Optional[date]:
    """Strict YYYY-MM-DD parse; returns None unless the text round-trips exactly."""
    if not isinstance(value, str):
        return None
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    if parsed.isoformat() != value:
        return None
    return parsed


def _parse_month(value: str) -> Optional[str]:
    if not isinstance(value, str):
        return None
    if not re.fullmatch(r"\d{4}-\d{2}", value):
        return None
    try:
        date(int(value[:4]), int(value[5:7]), 1)
    except ValueError:
        return None
    return value


# --------------------------------------------------------------------------- #
# Pydantic state models
# --------------------------------------------------------------------------- #

class Collaborator(BaseModel):
    name: str = Field(description="Collaborator organisation name.")
    cls: str = Field(description="sponsor_class catalogue value.")


class SecondaryIdentifier(BaseModel):
    identifier: str = Field(description="Sponsor protocol number or other-registry cross-reference.")
    type: str = Field(description="Identifier type, e.g. ORG_STUDY_ID.")
    domain: str = Field(description="Organisation or registry that issued the identifier.")


class ProtocolDocument(BaseModel):
    filename: str = Field(description="Protocol document filename.")
    upload_date: str = Field(description="YYYY-MM-DD upload date.")
    document_type_code: str = Field(description="Registrar document type code.")


class ProtocolVersion(BaseModel):
    registration_identifier: str = Field(description="Owning registration identifier.")
    protocol_version_id: str = Field(description="Stable storage key <registration_identifier>#<protocol_version>.")
    protocol_version: int = Field(description="Version number, 1 at registration then max + 1.")
    effective_date: str = Field(description="YYYY-MM-DD date the version takes effect.")
    version_label: Optional[str] = Field(default=None, description="Registrar version label.")
    change_reason_code: Optional[str] = Field(default=None, description="protocol_change_reason value.")
    change_summary: Optional[str] = Field(default=None, description="Plain statement of what changed.")
    primary_outcome_summary: Optional[str] = Field(default=None, description="Primary outcome summary.")
    target_enrollment: Optional[int] = Field(default=None, description="Target enrollment for this version.")
    protocol_document: Optional[ProtocolDocument] = Field(default=None, description="Protocol document filed with this version.")
    status: Literal["CURRENT", "SUPERSEDED", "VOIDED"] = Field(description="CURRENT, SUPERSEDED or VOIDED.")
    supersedes_protocol_version: Optional[int] = Field(default=None, description="Version this one replaced.")
    prior_values: Dict[str, str] = Field(default_factory=dict, description="Retained pre-correction values.")
    correction_reason_code: Optional[str] = Field(default=None, description="Reason of the last correction.")
    correction_note: Optional[str] = Field(default=None, description="Note of the last correction.")
    void_reason_code: Optional[str] = Field(default=None, description="Reason the version was voided.")
    void_note: Optional[str] = Field(default=None, description="Note recorded when voiding.")
    voided_at: Optional[str] = Field(default=None, description="Instant the version was voided.")
    recorded_at: str = Field(description="Instant the version was recorded.")


class ResultsPosting(BaseModel):
    results_posting_id: str = Field(description="Opaque posting identifier.")
    registration_identifier: str = Field(description="Owning registration identifier.")
    posting_version: int = Field(description="1 for the first posting then max + 1.")
    posted_date: str = Field(description="YYYY-MM-DD date the results were posted.")
    posting_type: Literal["SUMMARY", "TABLES", "DOCUMENT"] = Field(description="Posting type.")
    posting_content: List[str] = Field(default_factory=list, description="results_content_codes values.")
    is_current: bool = Field(default=False, description="True only for the newest non-withdrawn posting.")
    supersedes_posting_id: Optional[str] = Field(default=None, description="Posting this one replaced.")
    superseded_by_posting_id: Optional[str] = Field(default=None, description="Posting that replaced this one.")
    withdrawn_at: Optional[str] = Field(default=None, description="Instant withdrawn, or null.")
    withdrawal_reason_code: Optional[str] = Field(default=None, description="Reason of the withdrawal.")
    withdrawal_note: Optional[str] = Field(default=None, description="Free-text withdrawal explanation.")
    recorded_at: str = Field(description="Instant the posting was recorded.")


class RegistrationEvent(BaseModel):
    event_id: str = Field(description="Sequential identifier EV-000123.")
    event_type: str = Field(description="Closed event type.")
    registration_identifier: str = Field(description="Registration the event belongs to.")
    protocol_version: Optional[int] = Field(default=None, description="Protocol version affected.")
    results_posting_id: Optional[str] = Field(default=None, description="Posting affected.")
    at: str = Field(description="America/Chicago instant of the event.")
    actor: str = Field(description="The signed-in public study registry officer.")
    reason_code: Optional[str] = Field(default=None, description="Catalogue code supplied with the change.")
    note: Optional[str] = Field(default=None, description="Free-text note supplied with the change.")
    changed_fields: List[str] = Field(default_factory=list, description="Fields the event changed.")
    prior_values: Dict[str, str] = Field(default_factory=dict, description="Values replaced by this event.")


class StudyRegistration(BaseModel):
    registration_identifier: str = Field(description="Registry-code prefix plus serial.")
    registry_code: str = Field(description="One of the eight registry_codes values.")
    registration_date: str = Field(description="YYYY-MM-DD registration date.")
    registration_date_basis: str = Field(description="Which date the registration_date cites.")
    first_submitted_date: Optional[str] = Field(default=None, description="YYYY-MM-DD first submission date.")
    first_posted_date: Optional[str] = Field(default=None, description="YYYY-MM-DD first public posting date.")
    last_update_posted_date: str = Field(description="YYYY-MM-DD date of the most recent accepted change.")
    brief_title: str = Field(description="Short title as registered.")
    official_title: Optional[str] = Field(default=None, description="Full scientific title.")
    acronym: Optional[str] = Field(default=None, description="Study acronym.")
    conditions: List[str] = Field(default_factory=list, description="Condition or disease term strings.")
    study_type: str = Field(description="INTERVENTIONAL, OBSERVATIONAL or EXPANDED_ACCESS.")
    overall_status: str = Field(description="overall_status catalogue value.")
    status_verified_date: Optional[str] = Field(default=None, description="YYYY-MM status verification month.")
    start_date: Optional[str] = Field(default=None, description="YYYY-MM-DD study start date.")
    start_date_type: Optional[str] = Field(default=None, description="ACTUAL or ANTICIPATED.")
    lead_sponsor_name: str = Field(description="Lead sponsor name as registered.")
    lead_sponsor_class: str = Field(description="sponsor_class catalogue value.")
    collaborators: List[Collaborator] = Field(default_factory=list, description="Collaborator objects.")
    secondary_identifiers: List[SecondaryIdentifier] = Field(default_factory=list, description="Linkage identifiers.")
    enrollment_count: Optional[int] = Field(default=None, description="Target or actual enrollment count.")
    enrollment_type: Optional[str] = Field(default=None, description="ACTUAL or ANTICIPATED.")
    has_results: bool = Field(default=False, description="True while a non-withdrawn posting exists.")
    results_first_posted_date: Optional[str] = Field(default=None, description="Date the first non-withdrawn posting was posted.")
    supersedes_registration_identifier: Optional[str] = Field(default=None, description="Record this one replaces.")
    superseded_by_registration_identifier: Optional[str] = Field(default=None, description="Surviving record that replaced this one.")
    supersession_effective_date: Optional[str] = Field(default=None, description="YYYY-MM-DD supersession effective date.")
    retirement_reason_code: Optional[str] = Field(default=None, description="Reason the record was retired.")
    retirement_note: Optional[str] = Field(default=None, description="Note recorded at retirement.")
    retirement_date: Optional[str] = Field(default=None, description="YYYY-MM-DD retirement date.")
    record_status: str = Field(default="ACTIVE", description="ACTIVE, SUPERSEDED, WITHDRAWN_BEFORE_ENROLLMENT or RETIRED.")
    revision_number: int = Field(default=1, description="Monotonic revision counter.")
    last_correction_reason: Optional[str] = Field(default=None, description="Most recent correction reason.")
    last_corrected_at: Optional[str] = Field(default=None, description="Instant of the most recent correction.")
    created_at: str = Field(description="America/Chicago instant the record was registered.")
    updated_at: str = Field(description="America/Chicago instant of the most recent change.")


class RegistrationDraft(BaseModel):
    draft_id: str = Field(description="Opaque draft identifier DRF-000045.")
    registry_code: Optional[str] = Field(default=None, description="Proposed registry code.")
    registration_identifier: Optional[str] = Field(default=None, description="Proposed identifier, or null to mint.")
    registration_date: Optional[str] = Field(default=None, description="Proposed YYYY-MM-DD registration date.")
    registration_date_basis: Optional[str] = Field(default=None, description="Proposed date basis.")
    first_submitted_date: Optional[str] = Field(default=None, description="Proposed first submission date.")
    first_posted_date: Optional[str] = Field(default=None, description="Proposed first posting date.")
    brief_title: Optional[str] = Field(default=None, description="Proposed short title.")
    official_title: Optional[str] = Field(default=None, description="Proposed official title.")
    acronym: Optional[str] = Field(default=None, description="Proposed acronym.")
    conditions: List[str] = Field(default_factory=list, description="Proposed condition terms.")
    study_type: Optional[str] = Field(default=None, description="Proposed study type.")
    overall_status: Optional[str] = Field(default=None, description="Proposed overall status.")
    lead_sponsor_name: Optional[str] = Field(default=None, description="Proposed lead sponsor name.")
    lead_sponsor_class: Optional[str] = Field(default=None, description="Proposed sponsor class.")
    collaborators: List[Collaborator] = Field(default_factory=list, description="Proposed collaborators.")
    secondary_identifiers: List[SecondaryIdentifier] = Field(default_factory=list, description="Proposed linkage identifiers.")
    enrollment_count: Optional[int] = Field(default=None, description="Proposed enrollment count.")
    enrollment_type: Optional[str] = Field(default=None, description="Proposed enrollment type.")
    start_date: Optional[str] = Field(default=None, description="Proposed start date.")
    start_date_type: Optional[str] = Field(default=None, description="Proposed start date type.")
    status_verified_date: Optional[str] = Field(default=None, description="Proposed YYYY-MM verification month.")
    validation_errors: List[str] = Field(default_factory=list, description="Blocking validation messages.")
    updated_at: str = Field(description="Instant of the last save.")


class DraftDiscard(BaseModel):
    draft_id: str = Field(description="Draft that was discarded.")
    reason_code: str = Field(description="Reason the draft was discarded.")
    note: Optional[str] = Field(default=None, description="Free-text explanation.")
    discarded_at: str = Field(description="Instant the draft was discarded.")


class MainModel(BaseModel):
    current_time: str = Field(default="2026-07-20T15:00:00+00:00", description="Environment clock (UTC instant).")
    studies: Dict[str, StudyRegistration] = Field(default_factory=dict, description="Registrations keyed by identifier.")
    protocol_versions: Dict[str, ProtocolVersion] = Field(default_factory=dict, description="Versions keyed by '<id>#<n>'.")
    results_postings: Dict[str, ResultsPosting] = Field(default_factory=dict, description="Postings keyed by posting id.")
    events: Dict[str, RegistrationEvent] = Field(default_factory=dict, description="Audit events keyed by event id.")
    drafts: Dict[str, RegistrationDraft] = Field(default_factory=dict, description="Editable unsent drafts.")
    discarded_drafts: Dict[str, DraftDiscard] = Field(default_factory=dict, description="Discarded draft records.")
    draft_seq: int = Field(default=0, description="Draft id counter.")
    event_seq: int = Field(default=0, description="Event id counter.")
    identifier_seq: Dict[str, int] = Field(default_factory=dict, description="Per-registry mint counters.")


AUTHORING_POLICY = {
    "seed": [
        "/studies",
        "/protocol_versions",
        "/results_postings",
        "/events",
        "/drafts",
        "/discarded_drafts",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/draft_seq",
        "/event_seq",
        "/identifier_seq",
        "/studies/*/registration_identifier",
    ],
    "collections": {
        "/studies": {"key": "registration_identifier"},
        "/protocol_versions": {"key": "protocol_version_id"},
        "/results_postings": {"key": "results_posting_id"},
        "/events": {"key": "event_id"},
        "/drafts": {"key": "draft_id"},
        "/discarded_drafts": {"key": "draft_id"},
    },
}


# --------------------------------------------------------------------------- #
# Opening fixtures
# --------------------------------------------------------------------------- #

def _pv(reg, n, eff, label, reason, summary, outcome, target, status, supersedes, recorded, doc=None):
    return ProtocolVersion(
        registration_identifier=reg,
        protocol_version_id=f"{reg}#{n}",
        protocol_version=n,
        effective_date=eff,
        version_label=label,
        change_reason_code=reason,
        change_summary=summary,
        primary_outcome_summary=outcome,
        target_enrollment=target,
        protocol_document=doc,
        status=status,
        supersedes_protocol_version=supersedes,
        recorded_at=recorded,
    )


def _opening_studies() -> Dict[str, StudyRegistration]:
    return {
        "NCT04000165": StudyRegistration(
            registration_identifier="NCT04000165",
            registry_code="NCT",
            registration_date="2019-06-14",
            registration_date_basis="FIRST_POSTED",
            first_submitted_date="2019-06-14",
            first_posted_date="2019-07-01",
            last_update_posted_date="2024-04-02",
            brief_title="Trial of Metformin Adjunct Therapy in Early Parkinson Disease",
            official_title="A Randomized Double-Blind Trial of Metformin Adjunct Therapy in Early Parkinson Disease",
            acronym="MAP-D",
            conditions=["Parkinson Disease"],
            study_type="INTERVENTIONAL",
            overall_status="COMPLETED",
            status_verified_date="2024-03",
            start_date="2019-05-01",
            start_date_type="ACTUAL",
            lead_sponsor_name="Calder University",
            lead_sponsor_class="OTHER",
            collaborators=[Collaborator(name="Ashbury Neurological Foundation", cls="NETWORK")],
            secondary_identifiers=[SecondaryIdentifier(identifier="PROT-2019-014", type="ORG_STUDY_ID", domain="Calder University")],
            enrollment_count=120,
            enrollment_type="ACTUAL",
            has_results=True,
            results_first_posted_date="2023-01-10",
            record_status="ACTIVE",
            revision_number=4,
            created_at="2019-06-14T11:20:00-05:00",
            updated_at="2024-04-02T09:00:00-05:00",
        ),
        "ISRCTN12345678": StudyRegistration(
            registration_identifier="ISRCTN12345678",
            registry_code="ISRCTN",
            registration_date="2018-02-05",
            registration_date_basis="REGISTRY_REGISTRATION",
            last_update_posted_date="2023-05-02",
            brief_title="Nurse-Led Hypertension Review in Primary Care",
            official_title="A Cluster Randomised Trial of Nurse-Led Hypertension Review in Primary Care",
            acronym="HTN-NURSE",
            conditions=["Hypertension"],
            study_type="INTERVENTIONAL",
            overall_status="ACTIVE_NOT_RECRUITING",
            status_verified_date="2023-05",
            start_date="2018-03-01",
            start_date_type="ACTUAL",
            lead_sponsor_name="Ashbury Primary Care Trust",
            lead_sponsor_class="OTHER_GOV",
            collaborators=[],
            secondary_identifiers=[SecondaryIdentifier(identifier="ISRCTN-REG-4471", type="ORG_STUDY_ID", domain="Ashbury Primary Care Trust")],
            enrollment_count=880,
            enrollment_type="ACTUAL",
            has_results=True,
            results_first_posted_date="2022-01-18",
            record_status="ACTIVE",
            revision_number=7,
            last_correction_reason="WRONG_SPONSOR",
            last_corrected_at="2021-09-14T10:12:00-05:00",
            created_at="2018-02-05T09:00:00-06:00",
            updated_at="2023-05-02T13:40:00-05:00",
        ),
        "NCT04111222": StudyRegistration(
            registration_identifier="NCT04111222",
            registry_code="NCT",
            registration_date="2019-10-02",
            registration_date_basis="FIRST_POSTED",
            first_submitted_date="2019-09-20",
            first_posted_date="2019-10-02",
            last_update_posted_date="2021-06-11",
            brief_title="Vitamin D Supplementation in Relapsing-Remitting Multiple Sclerosis",
            official_title="Vitamin D Supplementation in Relapsing-Remitting Multiple Sclerosis: a Randomised Trial",
            acronym="VITD-MS",
            conditions=["Multiple Sclerosis", "Relapsing-Remitting"],
            study_type="INTERVENTIONAL",
            overall_status="COMPLETED",
            status_verified_date="2021-06",
            start_date="2019-11-04",
            start_date_type="ACTUAL",
            lead_sponsor_name="Marston Institute of Neurology",
            lead_sponsor_class="NIH",
            collaborators=[],
            secondary_identifiers=[SecondaryIdentifier(identifier="VITD-2019-02", type="ORG_STUDY_ID", domain="Marston Institute of Neurology")],
            enrollment_count=240,
            enrollment_type="ACTUAL",
            has_results=False,
            record_status="ACTIVE",
            revision_number=3,
            created_at="2019-10-02T08:30:00-05:00",
            updated_at="2021-06-11T15:10:00-05:00",
        ),
        "NCT04000166": StudyRegistration(
            registration_identifier="NCT04000166",
            registry_code="NCT",
            registration_date="2019-06-15",
            registration_date_basis="FIRST_POSTED",
            first_submitted_date="2019-06-15",
            first_posted_date="2019-07-02",
            last_update_posted_date="2020-02-18",
            brief_title="Metformin Adjunct Therapy in Early Parkinson Disease (duplicate entry)",
            official_title="A Randomized Double-Blind Trial of Metformin Adjunct Therapy in Early Parkinson Disease",
            acronym="MAP-D",
            conditions=["Parkinson Disease"],
            study_type="INTERVENTIONAL",
            overall_status="COMPLETED",
            status_verified_date="2020-02",
            start_date="2019-05-01",
            start_date_type="ACTUAL",
            lead_sponsor_name="Calder University",
            lead_sponsor_class="OTHER",
            collaborators=[],
            secondary_identifiers=[],
            enrollment_count=120,
            enrollment_type="ACTUAL",
            has_results=False,
            superseded_by_registration_identifier="NCT04000165",
            supersession_effective_date="2020-02-18",
            record_status="SUPERSEDED",
            revision_number=2,
            created_at="2019-06-15T10:00:00-05:00",
            updated_at="2020-02-18T11:25:00-06:00",
        ),
        "DRKS00012345": StudyRegistration(
            registration_identifier="DRKS00012345",
            registry_code="DRKS",
            registration_date="2020-04-21",
            registration_date_basis="REGISTRY_REGISTRATION",
            last_update_posted_date="2025-11-03",
            brief_title="Dietary Fibre and Post-Operative Recovery",
            official_title="Dietary Fibre Supplementation and Post-Operative Recovery after Colorectal Surgery",
            acronym=None,
            conditions=["Colorectal Surgery"],
            study_type="OBSERVATIONAL",
            overall_status="UNKNOWN",
            status_verified_date="2025-11",
            start_date="2020-06-01",
            start_date_type="ANTICIPATED",
            lead_sponsor_name="Unrecorded Sponsor",
            lead_sponsor_class="AMBIG",
            collaborators=[],
            secondary_identifiers=[],
            enrollment_count=None,
            enrollment_type=None,
            has_results=False,
            retirement_reason_code="RECORDED_IN_ERROR",
            retirement_note="Registered against the wrong sponsor; no study exists under this identifier.",
            retirement_date="2025-11-03",
            record_status="RETIRED",
            revision_number=3,
            created_at="2020-04-21T09:15:00-05:00",
            updated_at="2025-11-03T10:00:00-06:00",
        ),
        "CTRI/2019/03/017895": StudyRegistration(
            registration_identifier="CTRI/2019/03/017895",
            registry_code="CTRI",
            registration_date="2019-03-12",
            registration_date_basis="REGISTRY_REGISTRATION",
            last_update_posted_date="2022-08-30",
            brief_title="Yoga-Based Rehabilitation after Ischaemic Stroke",
            official_title="Yoga-Based Rehabilitation after Ischaemic Stroke: a Randomised Controlled Trial",
            acronym="YOG-STROKE",
            conditions=["Ischaemic Stroke"],
            study_type="INTERVENTIONAL",
            overall_status="WITHDRAWN",
            status_verified_date="2022-08",
            start_date="2019-04-01",
            start_date_type="ANTICIPATED",
            lead_sponsor_name="Ashbury College of Physiotherapy",
            lead_sponsor_class="OTHER",
            collaborators=[],
            secondary_identifiers=[],
            enrollment_count=60,
            enrollment_type="ANTICIPATED",
            has_results=False,
            record_status="WITHDRAWN_BEFORE_ENROLLMENT",
            revision_number=2,
            created_at="2019-03-12T12:00:00-05:00",
            updated_at="2022-08-30T09:45:00-05:00",
        ),
    }


def _opening_versions() -> Dict[str, ProtocolVersion]:
    rows = [
        _pv("NCT04000165", 1, "2019-06-14", "v1.0", None, "Initial registration",
            "Change in MDS-UPDRS Part III from baseline to 12 months", 100, "SUPERSEDED", None,
            "2019-06-14T11:20:00-05:00",
            ProtocolDocument(filename="Prot_SAP_000.pdf", upload_date="2019-06-20", document_type_code="Prot_SAP_000")),
        _pv("NCT04000165", 2, "2020-03-02", "v2.0", "SAMPLE_SIZE_CHANGE",
            "Target enrollment raised from 100 to 120", "Change in MDS-UPDRS Part III from baseline to 12 months",
            120, "CURRENT", 1, "2020-03-02T09:05:00-06:00"),
        _pv("ISRCTN12345678", 1, "2018-02-05", "v1.0", None, "Initial registration",
            "Systolic blood pressure at 12 months", 800, "SUPERSEDED", None, "2018-02-05T09:00:00-06:00"),
        _pv("ISRCTN12345678", 2, "2021-09-14", "v2.0", "SAMPLE_SIZE_CHANGE",
            "Target enrollment raised from 800 to 880", "Systolic blood pressure at 12 months",
            880, "SUPERSEDED", 1, "2021-09-14T10:12:00-05:00"),
        _pv("ISRCTN12345678", 3, "2021-09-14", "v2.1", "PROTOCOL_CLARIFICATION",
            "Clarified the primary outcome time window", "Systolic blood pressure at 12 months",
            880, "CURRENT", 2, "2021-09-14T10:20:00-05:00"),
        _pv("NCT04111222", 1, "2019-10-02", "v1.0", None, "Initial registration",
            "Annualised relapse rate over 24 months", 240, "CURRENT", None, "2019-10-02T08:30:00-05:00"),
        _pv("NCT04000166", 1, "2019-06-15", "v1.0", None, "Initial registration",
            "Change in MDS-UPDRS Part III from baseline to 12 months", 120, "CURRENT", None,
            "2019-06-15T10:00:00-05:00"),
        _pv("DRKS00012345", 1, "2020-04-21", "v1.0", None, "Initial registration",
            "Length of post-operative stay", 150, "CURRENT", None, "2020-04-21T09:15:00-05:00"),
        _pv("CTRI/2019/03/017895", 1, "2019-03-12", "v1.0", None, "Initial registration",
            "Functional independence measure at 90 days", 60, "CURRENT", None, "2019-03-12T12:00:00-05:00"),
    ]
    return {r.protocol_version_id: r for r in rows}


def _opening_postings() -> Dict[str, ResultsPosting]:
    rows = [
        ResultsPosting(
            results_posting_id="RP-NCT04000165-1",
            registration_identifier="NCT04000165",
            posting_version=1,
            posted_date="2023-01-10",
            posting_type="SUMMARY",
            posting_content=["participant_flow", "outcome_measures"],
            is_current=True,
            recorded_at="2023-01-10T14:00:00-06:00",
        ),
        ResultsPosting(
            results_posting_id="RP-ISRCTN12345678-1",
            registration_identifier="ISRCTN12345678",
            posting_version=1,
            posted_date="2022-01-18",
            posting_type="SUMMARY",
            posting_content=["participant_flow", "baseline_characteristics"],
            is_current=False,
            superseded_by_posting_id="RP-ISRCTN12345678-2",
            recorded_at="2022-01-18T10:30:00-06:00",
        ),
        ResultsPosting(
            results_posting_id="RP-ISRCTN12345678-2",
            registration_identifier="ISRCTN12345678",
            posting_version=2,
            posted_date="2023-05-02",
            posting_type="TABLES",
            posting_content=["participant_flow", "baseline_characteristics", "outcome_measures", "adverse_events"],
            is_current=True,
            supersedes_posting_id="RP-ISRCTN12345678-1",
            recorded_at="2023-05-02T13:40:00-05:00",
        ),
    ]
    return {r.results_posting_id: r for r in rows}


def _opening_events() -> Dict[str, RegistrationEvent]:
    seeds = [
        ("NCT04000165", "REGISTERED", None, None, "2019-06-14T11:20:00-05:00", None, None, [], {}),
        ("NCT04000165", "PROTOCOL_VERSION_RECORDED", 2, None, "2020-03-02T09:05:00-06:00", "SAMPLE_SIZE_CHANGE",
         "Target enrollment raised from 100 to 120", ["protocol_version"], {}),
        ("NCT04000165", "RESULTS_POSTED", None, "RP-NCT04000165-1", "2023-01-10T14:00:00-06:00", None,
         "Results summary posted", ["has_results", "results_first_posted_date"], {"has_results": "false"}),
        ("ISRCTN12345678", "REGISTERED", None, None, "2018-02-05T09:00:00-06:00", None, None, [], {}),
        ("ISRCTN12345678", "REGISTRATION_CORRECTED", None, None, "2021-09-14T10:12:00-05:00", "WRONG_SPONSOR",
         "Lead sponsor corrected", ["lead_sponsor_name"], {"lead_sponsor_name": "Ashbury Health Trust"}),
        ("ISRCTN12345678", "PROTOCOL_VERSION_RECORDED", 3, None, "2021-09-14T10:20:00-05:00", "PROTOCOL_CLARIFICATION",
         "Clarified the primary outcome time window", ["protocol_version"], {}),
        ("ISRCTN12345678", "RESULTS_POSTED", None, "RP-ISRCTN12345678-1", "2022-01-18T10:30:00-06:00", None,
         "Results summary posted", ["has_results", "results_first_posted_date"], {"has_results": "false"}),
        ("ISRCTN12345678", "RESULTS_POSTED", None, "RP-ISRCTN12345678-2", "2023-05-02T13:40:00-05:00", None,
         "Full tables posting supersedes the summary", ["results_postings"], {}),
        ("NCT04111222", "REGISTERED", None, None, "2019-10-02T08:30:00-05:00", None, None, [], {}),
        ("NCT04000166", "REGISTERED", None, None, "2019-06-15T10:00:00-05:00", None, None, [], {}),
        ("NCT04000166", "SUPERSEDED", None, None, "2020-02-18T11:25:00-06:00", "DUPLICATE_REGISTRATION",
         "Duplicate of NCT04000165", ["record_status", "superseded_by_registration_identifier"],
         {"record_status": "ACTIVE", "superseded_by_registration_identifier": ""}),
        ("DRKS00012345", "REGISTERED", None, None, "2020-04-21T09:15:00-05:00", None, None, [], {}),
        ("DRKS00012345", "RETIRED", None, None, "2025-11-03T10:00:00-06:00", "RECORDED_IN_ERROR",
         "Registered against the wrong sponsor", ["record_status"], {"record_status": "ACTIVE"}),
        ("CTRI/2019/03/017895", "REGISTERED", None, None, "2019-03-12T12:00:00-05:00", None, None, [], {}),
        ("CTRI/2019/03/017895", "OVERALL_STATUS_UPDATED", None, None, "2022-08-30T09:45:00-05:00", None,
         "Sponsor withdrew the study before enrollment", ["overall_status", "status_verified_date", "record_status"],
         {"overall_status": "NOT_YET_RECRUITING", "status_verified_date": "2019-03"}),
    ]
    out: Dict[str, RegistrationEvent] = {}
    for index, (reg, etype, pv, posting, at, reason, note, fields, prior) in enumerate(seeds, start=1):
        event = RegistrationEvent(
            event_id=f"EV-{index:06d}",
            event_type=etype,
            registration_identifier=reg,
            protocol_version=pv,
            results_posting_id=posting,
            at=at,
            actor=ACTOR,
            reason_code=reason,
            note=note,
            changed_fields=fields,
            prior_values=prior,
        )
        out[event.event_id] = event
    return out


def _opening_state() -> dict:
    return {
        "current_time": "2026-07-20T15:00:00+00:00",
        "studies": _opening_studies(),
        "protocol_versions": _opening_versions(),
        "results_postings": _opening_postings(),
        "events": _opening_events(),
        "drafts": {},
        "discarded_drafts": {},
        "draft_seq": 0,
        "event_seq": len(_opening_events()),
        "identifier_seq": {},
    }


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #

class StudyRegistry:
    def __init__(self, config: dict):
        seed = _opening_state()
        seed.update(config or {})
        self.config = MainModel(**seed)

    # -- clock ------------------------------------------------------------- #
    @property
    def _now(self) -> str:
        return _local_iso(self.config.current_time)

    @property
    def _today(self) -> date:
        return _local_date(self.config.current_time)

    # -- helpers ----------------------------------------------------------- #
    @staticmethod
    def _err(code: str, message: str, field: Optional[str] = None) -> dict:
        return {"error": {"code": code, "message": message, "field": field}}

    def _event(self, event_type, reg, reason=None, note=None, changed=None, prior=None,
               protocol_version=None, results_posting_id=None) -> RegistrationEvent:
        self.config.event_seq += 1
        event = RegistrationEvent(
            event_id=f"EV-{self.config.event_seq:06d}",
            event_type=event_type,
            registration_identifier=reg,
            protocol_version=protocol_version,
            results_posting_id=results_posting_id,
            at=self._now,
            actor=ACTOR,
            reason_code=reason,
            note=note,
            changed_fields=changed or [],
            prior_values=prior or {},
        )
        self.config.events[event.event_id] = event
        return event

    def _versions(self, reg: str) -> List[ProtocolVersion]:
        rows = [v for v in self.config.protocol_versions.values() if v.registration_identifier == reg]
        return sorted(rows, key=lambda v: v.protocol_version)

    def _postings(self, reg: str) -> List[ResultsPosting]:
        rows = [p for p in self.config.results_postings.values() if p.registration_identifier == reg]
        return sorted(rows, key=lambda p: p.posting_version)

    def _current_version(self, reg: str) -> Optional[ProtocolVersion]:
        for v in self._versions(reg):
            if v.status == "CURRENT":
                return v
        return None

    def _current_posting(self, reg: str) -> Optional[ResultsPosting]:
        for p in self._postings(reg):
            if p.is_current and p.withdrawn_at is None:
                return p
        return None

    @staticmethod
    def _results_standing(study: StudyRegistration, postings: List[ResultsPosting]) -> str:
        live = [p for p in postings if p.withdrawn_at is None]
        if live:
            return "POSTED"
        if postings:
            return "WITHDRAWN"
        return "NONE"

    def _recompute_results(self, study: StudyRegistration) -> None:
        postings = self._postings(study.registration_identifier)
        live = [p for p in postings if p.withdrawn_at is None]
        study.has_results = bool(live)
        if live and study.results_first_posted_date is None:
            study.results_first_posted_date = min(p.posted_date for p in live)

    def _parse_identifier(self, value: str):
        """Return (registry_code, error_dict) for a caller-held identifier."""
        if not isinstance(value, str) or not value.strip():
            return None, self._err("MALFORMED_IDENTIFIER",
                                   "The identifier does not match any registration pattern; see get_registry_reference.",
                                   "registration_identifier")
        text = value
        if text.startswith("10."):
            return None, self._err("INVALID_IDENTIFIER_SCHEME",
                                   "A DOI is owned by ScholarIndex; this desk answers only registration identifiers.",
                                   "registration_identifier")
        digits = re.sub(r"[- ]", "", text)
        if re.fullmatch(r"97[89]\d{10}", digits):
            return None, self._err("INVALID_IDENTIFIER_SCHEME",
                                   "An ISBN is owned by TitleIndex; this desk answers only registration identifiers.",
                                   "registration_identifier")
        for code, row in REGISTRY_CODES.items():
            if re.fullmatch(row["pattern"], text):
                return code, None
        return None, self._err("MALFORMED_IDENTIFIER",
                               "The identifier does not match any registration pattern; see get_registry_reference.",
                               "registration_identifier")

    def _lookup(self, value: str):
        code, error = self._parse_identifier(value)
        if error:
            return None, error
        study = self.config.studies.get(value)
        if study is None:
            return None, self._err("UNKNOWN_IDENTIFIER",
                                   "No registration with this identifier is recorded at this desk.",
                                   "registration_identifier")
        return study, None

    @staticmethod
    def _norm(text: str) -> str:
        return re.sub(r"\s+", " ", text).strip().lower()

    def _mismatches(self, study, held_title, held_year, held_sponsor) -> List[dict]:
        out: List[dict] = []
        if held_title is not None:
            held = self._norm(held_title)
            candidates = [study.brief_title] + ([study.official_title] if study.official_title else [])
            if held not in [self._norm(c) for c in candidates]:
                out.append({
                    "field": "title",
                    "held": held_title,
                    "recorded": study.brief_title,
                    "kind": "TITLE_DISAGREEMENT",
                    "message": "The held title matches neither the brief nor the official registered title; the registry answers with its recorded title.",
                })
        if held_year is not None:
            recorded_year = int(study.registration_date[:4])
            if int(held_year) != recorded_year:
                out.append({
                    "field": "publicationYear",
                    "held": str(held_year),
                    "recorded": str(recorded_year),
                    "kind": "YEAR_DISAGREEMENT",
                    "message": f"The reader's year does not match the recorded registration date year; the registry answers with {recorded_year}.",
                })
        if held_sponsor is not None:
            held = self._norm(held_sponsor)
            names = [study.lead_sponsor_name] + [c.name for c in study.collaborators]
            if held not in [self._norm(n) for n in names]:
                out.append({
                    "field": "sponsor",
                    "held": held_sponsor,
                    "recorded": study.lead_sponsor_name,
                    "kind": "SPONSOR_DISAGREEMENT",
                    "message": "The held sponsor name matches neither the lead sponsor nor a collaborator; the registry answers with its recorded lead sponsor.",
                })
        return out

    def _frozen(self, study) -> Optional[dict]:
        if study.record_status in ("SUPERSEDED", "RETIRED"):
            return self._err("RECORD_FROZEN",
                             "A SUPERSEDED or RETIRED registration cannot be changed.",
                             "registration_identifier")
        return None

    def _writable(self, study) -> Optional[dict]:
        err = self._frozen(study)
        if err:
            return err
        if study.record_status == "WITHDRAWN_BEFORE_ENROLLMENT":
            return self._err("RECORD_WITHDRAWN",
                             "The study was withdrawn before enrollment; no protocol version or results posting may be recorded.",
                             "registration_identifier")
        return None

    def _mint_identifier(self, code: str, reference: date) -> str:
        used = set(self.config.studies.keys())
        used |= {d.registration_identifier for d in self.config.drafts.values() if d.registration_identifier}
        used |= {s.superseded_by_registration_identifier for s in self.config.studies.values() if s.superseded_by_registration_identifier}
        seq = self.config.identifier_seq.get(code, 0)
        while True:
            seq += 1
            if code == "NCT":
                candidate = f"NCT{70000000 + seq:08d}"
            elif code == "ISRCTN":
                candidate = f"ISRCTN{90000000 + seq:08d}"
            elif code == "EUCTR":
                candidate = f"EUCTR{reference.year}-{seq:06d}-01-GB"
            elif code == "ACTRN":
                candidate = f"ACTRN{12618000000000 + seq:014d}"
            elif code == "DRKS":
                candidate = f"DRKS{50000000 + seq:08d}"
            elif code == "ChiCTR":
                candidate = f"ChiCTR{2100000000 + seq:010d}"
            elif code == "CTRI":
                candidate = f"CTRI/{reference.year}/{reference.month:02d}/{900000 + seq:06d}"
            else:
                candidate = f"UMIN{300000000 + seq:09d}"
            if candidate not in used:
                self.config.identifier_seq[code] = seq
                return candidate
            if seq > 999999:
                raise ValueError("identifier space exhausted")

    # -- serializers ------------------------------------------------------- #
    def _protocol_version_out(self, v: ProtocolVersion) -> dict:
        return {
            "protocolVersion": v.protocol_version,
            "effectiveDate": v.effective_date,
            "versionLabel": v.version_label,
            "changeReasonCode": v.change_reason_code,
            "changeSummary": v.change_summary,
            "primaryOutcomeSummary": v.primary_outcome_summary,
            "targetEnrollment": v.target_enrollment,
            "protocolDocument": (
                {
                    "filename": v.protocol_document.filename,
                    "upload_date": v.protocol_document.upload_date,
                    "document_type_code": v.protocol_document.document_type_code,
                }
                if v.protocol_document
                else None
            ),
            "status": v.status,
            "supersedesProtocolVersion": v.supersedes_protocol_version,
            "priorValues": dict(v.prior_values) or None,
            "correctionReasonCode": v.correction_reason_code,
            "correctionNote": v.correction_note,
            "voidReasonCode": v.void_reason_code,
            "voidNote": v.void_note,
            "voidedAt": v.voided_at,
            "recordedAt": v.recorded_at,
        }

    def _posting_out(self, p: ResultsPosting) -> dict:
        return {
            "resultsPostingId": p.results_posting_id,
            "postingVersion": p.posting_version,
            "postedDate": p.posted_date,
            "postingType": p.posting_type,
            "postingContent": list(p.posting_content),
            "isCurrent": p.is_current,
            "supersedesPostingId": p.supersedes_posting_id,
            "supersededByPostingId": p.superseded_by_posting_id,
            "withdrawnAt": p.withdrawn_at,
            "withdrawalReasonCode": p.withdrawal_reason_code,
            "withdrawalNote": p.withdrawal_note,
            "recordedAt": p.recorded_at,
        }

    def _event_out(self, e: RegistrationEvent) -> dict:
        return {
            "eventId": e.event_id,
            "eventType": e.event_type,
            "protocolVersion": e.protocol_version,
            "resultsPostingId": e.results_posting_id,
            "at": e.at,
            "actor": e.actor,
            "reasonCode": e.reason_code,
            "note": e.note,
            "changedFields": list(e.changed_fields),
            "priorValues": dict(e.prior_values),
        }

    def _study_summary(self, s: StudyRegistration) -> dict:
        postings = self._postings(s.registration_identifier)
        current = self._current_version(s.registration_identifier)
        return {
            "registrationIdentifier": s.registration_identifier,
            "registryCode": s.registry_code,
            "briefTitle": s.brief_title,
            "overallStatus": s.overall_status,
            "leadSponsorName": s.lead_sponsor_name,
            "studyType": s.study_type,
            "registrationDate": s.registration_date,
            "recordStatus": s.record_status,
            "hasResults": s.has_results,
            "resultsStanding": self._results_standing(s, postings),
            "currentProtocolVersion": current.protocol_version if current else None,
            "lastUpdatePostedDate": s.last_update_posted_date,
        }

    def _study_full(self, s: StudyRegistration) -> dict:
        reg = s.registration_identifier
        versions = self._versions(reg)
        postings = self._postings(reg)
        current = self._current_version(reg)
        documents = []
        for v in versions:
            if v.protocol_document:
                documents.append({
                    "filename": v.protocol_document.filename,
                    "typeAbbrev": v.protocol_document.document_type_code,
                    "uploadDate": v.protocol_document.upload_date,
                })
        publishes_split = REGISTRY_CODES[s.registry_code]["publishesSubmissionAndPostingDates"] == "true"
        status_module = {
            "statusVerifiedDate": s.status_verified_date,
            "overallStatus": s.overall_status,
            "studyFirstSubmitDate": s.first_submitted_date if publishes_split else None,
            "studyFirstPostDateStruct": (
                {"date": s.first_posted_date, "type": "ACTUAL"} if publishes_split and s.first_posted_date else None
            ),
            "lastUpdatePostDateStruct": (
                {"date": s.last_update_posted_date, "type": "ACTUAL"} if s.last_update_posted_date else None
            ),
            "resultsFirstPostDateStruct": (
                {"date": s.results_first_posted_date, "type": "ACTUAL"} if s.results_first_posted_date else None
            ),
        }
        return {
            "protocolSection": {
                "identificationModule": {
                    "nctId": s.registration_identifier,
                    "orgStudyIdInfo": (
                        {"id": s.secondary_identifiers[0].identifier} if s.secondary_identifiers else None
                    ),
                    "briefTitle": s.brief_title,
                    "officialTitle": s.official_title,
                    "acronym": s.acronym,
                },
                "statusModule": status_module,
                "sponsorCollaboratorsModule": {
                    "leadSponsor": {"name": s.lead_sponsor_name, "class": s.lead_sponsor_class},
                    "collaborators": [{"name": c.name, "class": c.cls} for c in s.collaborators],
                },
                "designModule": {
                    "studyType": s.study_type,
                    "enrollmentInfo": (
                        {"count": s.enrollment_count, "type": s.enrollment_type}
                        if s.enrollment_count is not None
                        else None
                    ),
                },
                "conditionsModule": {"conditions": list(s.conditions)},
                "documentSection": {"largeDocumentModule": {"largeDocs": documents}},
            },
            "hasResults": s.has_results,
            "registryModule": {
                "registrationIdentifier": s.registration_identifier,
                "registryCode": s.registry_code,
                "registryName": REGISTRY_CODES[s.registry_code]["name"],
                "registrationDate": s.registration_date,
                "registrationDateBasis": s.registration_date_basis,
                "startDate": (
                    {"date": s.start_date, "type": s.start_date_type} if s.start_date else None
                ),
                "recordStatus": s.record_status,
                "revisionNumber": s.revision_number,
                "supersedesRegistrationIdentifier": s.supersedes_registration_identifier,
                "supersededByRegistrationIdentifier": s.superseded_by_registration_identifier,
                "supersessionEffectiveDate": s.supersession_effective_date,
                "retirementReasonCode": s.retirement_reason_code,
                "retirementDate": s.retirement_date,
                "retirementNote": s.retirement_note,
                "secondaryIdentifiers": [
                    {"identifier": i.identifier, "type": i.type, "domain": i.domain}
                    for i in s.secondary_identifiers
                ],
                "currentProtocolVersion": current.protocol_version if current else None,
                "resultsStanding": self._results_standing(s, postings),
                "protocolVersions": [self._protocol_version_out(v) for v in versions],
                "resultsPostings": [self._posting_out(p) for p in postings],
                "createdAt": s.created_at,
                "updatedAt": s.updated_at,
            },
        }

    # -- pagination -------------------------------------------------------- #
    @staticmethod
    def _fingerprint(parts: list) -> str:
        raw = "|".join("" if p is None else str(p) for p in parts)
        return base64.urlsafe_b64encode(raw.encode("utf-8")).decode("ascii")

    @staticmethod
    def _token(offset: int, fingerprint: str) -> str:
        return f"{offset}:{fingerprint}"

    def _page_offset(self, token, fingerprint, field_name: str = "page_token"):
        if token is None:
            return 0, None
        if not isinstance(token, str) or ":" not in token:
            return None, self._err("INVALID_PAGE_TOKEN", "The page token was not issued by this registry.", field_name)
        head, _, tail = token.partition(":")
        if not re.fullmatch(r"\d+", head) or tail != fingerprint:
            return None, self._err("INVALID_PAGE_TOKEN", "The page token was not issued by this registry for these filters.", field_name)
        return int(head), None

    @staticmethod
    def _int_arg(value, name: str, minimum=None, maximum=None):
        if value is None:
            return None, None
        if isinstance(value, bool) or not isinstance(value, int):
            return None, StudyRegistry._err("INVALID_PARAMETER_TYPE", f"{name} must be an integer.", name)
        if minimum is not None and value < minimum:
            return None, StudyRegistry._err("INVALID_PARAMETER_RANGE", f"{name} must be at least {minimum}.", name)
        if maximum is not None and value > maximum:
            return None, StudyRegistry._err("INVALID_PARAMETER_RANGE", f"{name} must be at most {maximum}.", name)
        return value, None

    @staticmethod
    def _bool_arg(value, name: str):
        if value is None:
            return None, None
        if not isinstance(value, bool):
            return None, StudyRegistry._err("INVALID_PARAMETER_TYPE", f"{name} must be a boolean.", name)
        return value, None

    @staticmethod
    def _str_arg(value, name: str):
        if value is None:
            return None, None
        if not isinstance(value, str):
            return None, StudyRegistry._err("INVALID_PARAMETER_TYPE", f"{name} must be a string.", name)
        return value, None

    # ================================================================== #
    # Read tools
    # ================================================================== #
    @tool
    def get_registry_reference(self) -> dict:
        """Read the closed catalogues and the current registry clock values that bound every write.

        Returns the registry reference date (today's America/Chicago calendar date computed from
        the environment clock), the current America/Chicago verification instant, the time zone,
        and every closed catalogue the officer must choose from before any write. Never returns
        records or record counts.

        Returns:
            dict: referenceDate, currentLocalInstant, timeZone, registryCodes (code, name,
            operator, identifierPattern, publishesSubmissionAndPostingDates) and the overallStatus,
            sponsorClass, studyType, resultsContentCodes, registrationDateBasis,
            protocolChangeReason, correctionReason, recordStatus, postingType, enrollmentType,
            startDateType, eventType and resultsStanding catalogues.
        """
        return {
            "referenceDate": self._today.isoformat(),
            "currentLocalInstant": self._now,
            "timeZone": TIME_ZONE,
            "registryCodes": [
                {
                    "code": code,
                    "name": row["name"],
                    "operator": row["operator"],
                    "identifierPattern": row["pattern"],
                    "publishesSubmissionAndPostingDates": row["publishesSubmissionAndPostingDates"] == "true",
                }
                for code, row in REGISTRY_CODES.items()
            ],
            "overallStatus": list(OVERALL_STATUS),
            "sponsorClass": list(SPONSOR_CLASS),
            "studyType": list(STUDY_TYPE),
            "resultsContentCodes": list(RESULTS_CONTENT_CODES),
            "registrationDateBasis": list(REGISTRATION_DATE_BASIS),
            "protocolChangeReason": list(PROTOCOL_CHANGE_REASON),
            "correctionReason": list(CORRECTION_REASON),
            "recordStatus": list(RECORD_STATUS),
            "postingType": list(POSTING_TYPE),
            "enrollmentType": list(ENROLLMENT_TYPE),
            "startDateType": list(START_DATE_TYPE),
            "eventType": list(EVENT_TYPES),
            "resultsStanding": list(RESULTS_STANDING),
        }

    @tool
    def search_studies(
        self,
        query_term: Optional[str] = None,
        condition: Optional[str] = None,
        sponsor: Optional[str] = None,
        registry_code: Optional[str] = None,
        overall_status: Optional[str] = None,
        record_status: Optional[str] = None,
        has_results: Optional[bool] = None,
        page_size: Optional[int] = None,
        page_token: Optional[str] = None,
        count_total: Optional[bool] = None,
    ) -> dict:
        """Find registrations by title, condition, sponsor, registry, status or results flag.

        Use this when you hold a title, condition or sponsor but no identifier. Filters combine
        with AND; query_term matches brief title, official title, acronym, conditions, lead sponsor
        name and secondary identifier values case-insensitively. Drafts are never searched.

        Args:
            query_term: Free-text term matched against titles, acronym, conditions, sponsor and
                secondary identifiers; omit for no free-text filter.
            condition: Substring matched against the condition terms.
            sponsor: Substring matched against the lead sponsor name.
            registry_code: Exact code: NCT, ISRCTN, EUCTR, ACTRN, DRKS, ChiCTR, CTRI or UMIN.
            overall_status: Exact overall status catalogue value.
            record_status: Exact ACTIVE, SUPERSEDED, WITHDRAWN_BEFORE_ENROLLMENT or RETIRED;
                omit to return every status.
            has_results: true returns only registrations with a non-withdrawn posting; false
                returns only those without.
            page_size: Rows per page, 1 to 100; defaults to 10.
            page_token: Opaque token from a previous response's nextPageToken; omit for page one.
            count_total: When true the response includes totalCount for the same filters.

        Returns:
            dict: studies (summaries with registrationIdentifier, briefTitle, overallStatus,
            recordStatus, hasResults, resultsStanding, currentProtocolVersion), nextPageToken
            (null on the last page) and totalCount when count_total is true.
        """
        for name, value in (("query_term", query_term), ("condition", condition), ("sponsor", sponsor),
                            ("registry_code", registry_code), ("overall_status", overall_status),
                            ("record_status", record_status), ("page_token", page_token)):
            _, err = self._str_arg(value, name)
            if err:
                return err
        has_results, err = self._bool_arg(has_results, "has_results")
        if err:
            return err
        count_total, err = self._bool_arg(count_total, "count_total")
        if err:
            return err
        page_size, err = self._int_arg(page_size if page_size is not None else 10, "page_size", 1, 100)
        if err:
            return err
        if registry_code is not None and registry_code not in REGISTRY_CODES:
            return self._err("INVALID_REGISTRY_CODE", "Not one of the eight registry codes; see get_registry_reference.", "registry_code")
        if overall_status is not None and overall_status not in OVERALL_STATUS:
            return self._err("INVALID_OVERALL_STATUS", "Not one of the overall status catalogue values; see get_registry_reference.", "overall_status")
        if record_status is not None and record_status not in RECORD_STATUS:
            return self._err("INVALID_RECORD_STATUS", "Not one of the record status catalogue values; see get_registry_reference.", "record_status")

        term = self._norm(query_term) if query_term else None
        cond = self._norm(condition) if condition else None
        spons = self._norm(sponsor) if sponsor else None

        matched = []
        for study in self.config.studies.values():
            if registry_code is not None and study.registry_code != registry_code:
                continue
            if overall_status is not None and study.overall_status != overall_status:
                continue
            if record_status is not None and study.record_status != record_status:
                continue
            if has_results is not None and study.has_results != has_results:
                continue
            if cond is not None and not any(cond in self._norm(c) for c in study.conditions):
                continue
            if spons is not None and spons not in self._norm(study.lead_sponsor_name):
                continue
            if term is not None:
                haystack = [study.brief_title, study.official_title, study.acronym]
                haystack += list(study.conditions)
                haystack += [study.lead_sponsor_name]
                haystack += [i.identifier for i in study.secondary_identifiers]
                if not any(h is not None and term in self._norm(h) for h in haystack):
                    continue
            matched.append(study)

        matched.sort(key=lambda s: (-_parse_instant(s.updated_at).timestamp(), s.registration_identifier))
        fingerprint = self._fingerprint([term, cond, spons, registry_code, overall_status,
                                         record_status, has_results, count_total, page_size])
        offset, err = self._page_offset(page_token, fingerprint)
        if err:
            return err
        page = matched[offset:offset + page_size]
        next_token = self._token(offset + page_size, fingerprint) if offset + page_size < len(matched) else None
        response = {
            "studies": [self._study_summary(s) for s in page],
            "nextPageToken": next_token,
        }
        if count_total:
            response["totalCount"] = len(matched)
        return response

    @tool
    def get_study(self, registration_identifier: str) -> dict:
        """Read one complete registration: ClinicalTrials.gov-shaped modules plus registry-local state.

        Pure read by identifier. Returns protocol modules, top-level hasResults and a registryModule
        carrying the registration date and basis, record status and revision, secondary identifiers,
        every protocol version with its CURRENT/SUPERSEDED/VOIDED standing, every results posting
        with its standing, and the derived results standing. Retired and superseded records remain
        fully readable here.

        Args:
            registration_identifier: The identifier exactly as held, e.g. NCT04000165,
                ISRCTN12345678 or CTRI/2019/03/017895; must match one registry_codes pattern.

        Returns:
            dict: protocolSection (identificationModule, statusModule,
            sponsorCollaboratorsModule, designModule, conditionsModule, documentSection), hasResults
            and registryModule (registrationDate, registrationDateBasis, recordStatus,
            revisionNumber, supersession fields, protocolVersions, resultsPostings, resultsStanding).
        """
        _, err = self._str_arg(registration_identifier, "registration_identifier")
        if err:
            return err
        study, err = self._lookup(registration_identifier)
        if err:
            return err
        return self._study_full(study)

    def _held_args(self, held_title, held_publication_year, held_sponsor_name):
        for name, value in (("held_title", held_title), ("held_sponsor_name", held_sponsor_name)):
            _, err = self._str_arg(value, name)
            if err:
                return None, err
        year, err = self._int_arg(held_publication_year, "held_publication_year", 1000, 9999)
        if err:
            return None, err
        return (held_title, year, held_sponsor_name), None

    @tool
    def resolve_registration(
        self,
        registration_identifier: str,
        held_title: Optional[str] = None,
        held_publication_year: Optional[int] = None,
        held_sponsor_name: Optional[str] = None,
    ) -> dict:
        """Resolve an identifier exactly as held, with optional held title, year and sponsor.

        Pure read. Returns the recorded facts plus an explicit mismatch list; held values are
        compared, never written. A DOI or ISBN is refused and referred to its owning desk.

        Args:
            registration_identifier: The identifier exactly as held, e.g. NCT04000165 or
                ISRCTN12345678; must match one registry_codes pattern.
            held_title: Title as the reader holds it; compared case-insensitively against the brief
                and official title to produce a TITLE_DISAGREEMENT mismatch.
            held_publication_year: Four-digit year the citation carries; compared with the recorded
                registration date year to produce a YEAR_DISAGREEMENT mismatch.
            held_sponsor_name: Sponsor name as held; compared against the lead sponsor and
                collaborators to produce a SPONSOR_DISAGREEMENT mismatch.

        Returns:
            dict: outcome (RESOLVED, SUPERSEDED, UNVERIFIABLE or UNKNOWN_IDENTIFIER), verifiable,
            registrationIdentifier, registrationDate and basis, leadSponsor, currentProtocolVersion,
            protocolEffectiveDate, resultsStanding, supersededBy, citeInstead, asOf, mismatches,
            discoveryQuery and note.
        """
        _, err = self._str_arg(registration_identifier, "registration_identifier")
        if err:
            return err
        held, err = self._held_args(held_title, held_publication_year, held_sponsor_name)
        if err:
            return err
        held_title, held_year, held_sponsor = held
        code, err = self._parse_identifier(registration_identifier)
        if err:
            return err
        study = self.config.studies.get(registration_identifier)
        base = {
            "registrationIdentifier": registration_identifier,
            "registryCode": code,
            "registryName": REGISTRY_CODES[code]["name"],
            "recordStatus": None,
            "briefTitle": None,
            "officialTitle": None,
            "registrationDate": None,
            "registrationDateBasis": None,
            "leadSponsor": None,
            "currentProtocolVersion": None,
            "protocolEffectiveDate": None,
            "resultsStanding": None,
            "resultsFirstPostedDate": None,
            "supersededBy": None,
            "citeInstead": None,
            "asOf": self._now,
            "mismatches": [],
            "discoveryQuery": None,
            "note": None,
        }
        if study is None:
            base.update({
                "outcome": "UNKNOWN_IDENTIFIER",
                "verifiable": False,
                "discoveryQuery": registration_identifier,
                "note": "No registration with this identifier is recorded at this desk; unverifiable at this desk. Search by title, condition or sponsor with search_studies.",
            })
            return base
        postings = self._postings(study.registration_identifier)
        current = self._current_version(study.registration_identifier)
        base.update({
            "recordStatus": study.record_status,
            "briefTitle": study.brief_title,
            "officialTitle": study.official_title,
            "registrationDate": study.registration_date,
            "registrationDateBasis": study.registration_date_basis,
            "leadSponsor": {"name": study.lead_sponsor_name, "class": study.lead_sponsor_class},
            "currentProtocolVersion": current.protocol_version if current else None,
            "protocolEffectiveDate": current.effective_date if current else None,
            "resultsStanding": self._results_standing(study, postings),
            "resultsFirstPostedDate": study.results_first_posted_date,
            "mismatches": self._mismatches(study, held_title, held_year, held_sponsor),
        })
        if study.record_status == "SUPERSEDED":
            base.update({
                "outcome": "SUPERSEDED",
                "verifiable": True,
                "supersededBy": study.superseded_by_registration_identifier,
                "citeInstead": study.superseded_by_registration_identifier,
                "note": f"This identifier is superseded; cite {study.superseded_by_registration_identifier} instead.",
            })
            return base
        if study.record_status == "RETIRED":
            base.update({
                "outcome": "UNVERIFIABLE",
                "verifiable": False,
                "note": "Unverifiable at this desk: the record is retired; carry an unverifiable note rather than a verified answer.",
            })
            return base
        if study.record_status == "WITHDRAWN_BEFORE_ENROLLMENT":
            base.update({
                "outcome": "UNVERIFIABLE",
                "verifiable": False,
                "note": "Unverifiable at this desk: the study was withdrawn before enrollment; carry an unverifiable note rather than a verified answer.",
            })
            return base
        base.update({"outcome": "RESOLVED", "verifiable": True})
        return base

    @tool
    def get_registration_standing(
        self,
        registration_identifier: str,
        held_title: Optional[str] = None,
        held_publication_year: Optional[int] = None,
        held_sponsor_name: Optional[str] = None,
    ) -> dict:
        """Answer for one identifier as of now: recorded facts, current protocol version, results standing.

        Pure read scoped to one identifier and the environment clock's America/Chicago instant, which
        is stamped as asOf. Covers only this desk's facts; DOI, ISBN, full-text locators and
        correction notices are answered by their own desks. Caller-held values only produce mismatch
        entries and never change the record.

        Args:
            registration_identifier: The identifier to answer for, exactly as held.
            held_title: Optional held title compared against the brief and official title.
            held_publication_year: Optional four-digit held year compared with the recorded
                registration date year.
            held_sponsor_name: Optional held sponsor name compared against the lead sponsor and
                collaborators.

        Returns:
            dict: outcome (VERIFIED, SUPERSEDED, UNVERIFIABLE_RETIRED or UNVERIFIABLE_WITHDRAWN),
            verifiable, registrationDate and basis, leadSponsor, currentProtocolVersion and
            protocolEffectiveDate, resultsStanding with currentResultsPosting and
            supersededPostings, resultsFirstPostedDate, registrationSupersession, correctionStanding,
            asOf, mismatches and scopeNote.
        """
        _, err = self._str_arg(registration_identifier, "registration_identifier")
        if err:
            return err
        held, err = self._held_args(held_title, held_publication_year, held_sponsor_name)
        if err:
            return err
        held_title, held_year, held_sponsor = held
        code, err = self._parse_identifier(registration_identifier)
        if err:
            return err
        study = self.config.studies.get(registration_identifier)
        if study is None:
            return self._err("UNKNOWN_IDENTIFIER",
                             "No registration with this identifier is recorded at this desk.",
                             "registration_identifier")
        scope = ("Covers registration identifier, registration date and basis, sponsor, protocol version "
                 "and results standing only; DOI, ISBN, full-text locators and correction notices are "
                 "answered by their own desks.")
        postings = self._postings(study.registration_identifier)
        current = self._current_version(study.registration_identifier)
        current_posting = self._current_posting(study.registration_identifier)
        superseded_postings = [
            {
                "resultsPostingId": p.results_posting_id,
                "postingVersion": p.posting_version,
                "postedDate": p.posted_date,
                "withdrawnAt": p.withdrawn_at,
            }
            for p in postings if not p.is_current or p.withdrawn_at is not None
        ]
        correction = {
            "corrected": study.last_correction_reason is not None,
            "lastCorrectionReason": study.last_correction_reason,
            "lastCorrectedAt": study.last_corrected_at,
        }
        base = {
            "registrationIdentifier": study.registration_identifier,
            "registryCode": study.registry_code,
            "registryName": REGISTRY_CODES[study.registry_code]["name"],
            "registrationDate": None,
            "registrationDateBasis": None,
            "leadSponsor": None,
            "currentProtocolVersion": None,
            "protocolEffectiveDate": None,
            "resultsStanding": None,
            "currentResultsPosting": None,
            "supersededPostings": [],
            "resultsFirstPostedDate": None,
            "registrationSupersession": {
                "recordStatus": study.record_status,
                "supersededBy": study.superseded_by_registration_identifier,
                "citeInstead": None,
            },
            "correctionStanding": correction,
            "asOf": self._now,
            "mismatches": [],
            "scopeNote": scope,
        }
        if study.record_status == "RETIRED":
            base.update({
                "outcome": "UNVERIFIABLE_RETIRED",
                "verifiable": False,
                "scopeNote": (f"Unverifiable at this desk: the record was retired on "
                              f"{study.retirement_date} with reason {study.retirement_reason_code}; "
                              "carry an unverifiable note rather than a verified answer."),
            })
            return base
        if study.record_status == "WITHDRAWN_BEFORE_ENROLLMENT":
            base.update({
                "outcome": "UNVERIFIABLE_WITHDRAWN",
                "verifiable": False,
                "scopeNote": ("Unverifiable at this desk: the study was withdrawn before enrollment "
                              "and has no results posting; carry an unverifiable note rather than a "
                              "verified answer."),
            })
            return base
        base.update({
            "registrationDate": study.registration_date,
            "registrationDateBasis": study.registration_date_basis,
            "leadSponsor": {"name": study.lead_sponsor_name, "class": study.lead_sponsor_class},
            "currentProtocolVersion": current.protocol_version if current else None,
            "protocolEffectiveDate": current.effective_date if current else None,
            "resultsStanding": self._results_standing(study, postings),
            "currentResultsPosting": (
                {
                    "resultsPostingId": current_posting.results_posting_id,
                    "postingVersion": current_posting.posting_version,
                    "postedDate": current_posting.posted_date,
                    "postingType": current_posting.posting_type,
                    "supersedesPostingId": current_posting.supersedes_posting_id,
                }
                if current_posting else None
            ),
            "supersededPostings": superseded_postings,
            "resultsFirstPostedDate": study.results_first_posted_date,
            "mismatches": self._mismatches(study, held_title, held_year, held_sponsor),
        })
        if study.record_status == "SUPERSEDED":
            base["registrationSupersession"]["citeInstead"] = study.superseded_by_registration_identifier
            base["outcome"] = "SUPERSEDED"
            base["verifiable"] = True
            return base
        base["outcome"] = "VERIFIED"
        base["verifiable"] = True
        return base

    def _draft_out(self, draft: RegistrationDraft) -> dict:
        return {
            "draftId": draft.draft_id,
            "registryCode": draft.registry_code,
            "registrationIdentifier": draft.registration_identifier,
            "registrationDate": draft.registration_date,
            "registrationDateBasis": draft.registration_date_basis,
            "firstSubmittedDate": draft.first_submitted_date,
            "firstPostedDate": draft.first_posted_date,
            "briefTitle": draft.brief_title,
            "officialTitle": draft.official_title,
            "acronym": draft.acronym,
            "conditions": list(draft.conditions),
            "studyType": draft.study_type,
            "overallStatus": draft.overall_status,
            "leadSponsorName": draft.lead_sponsor_name,
            "leadSponsorClass": draft.lead_sponsor_class,
            "collaborators": [{"name": c.name, "class": c.cls} for c in draft.collaborators],
            "secondaryIdentifiers": [
                {"identifier": i.identifier, "type": i.type, "domain": i.domain}
                for i in draft.secondary_identifiers
            ],
            "enrollmentCount": draft.enrollment_count,
            "enrollmentType": draft.enrollment_type,
            "startDate": draft.start_date,
            "startDateType": draft.start_date_type,
            "statusVerifiedDate": draft.status_verified_date,
            "validationErrors": list(draft.validation_errors),
            "updatedAt": draft.updated_at,
        }

    @tool
    def save_registration_draft(
        self,
        draft_id: Optional[str] = None,
        registry_code: Optional[str] = None,
        registration_identifier: Optional[str] = None,
        registration_date: Optional[str] = None,
        registration_date_basis: Optional[str] = None,
        first_submitted_date: Optional[str] = None,
        first_posted_date: Optional[str] = None,
        brief_title: Optional[str] = None,
        official_title: Optional[str] = None,
        acronym: Optional[str] = None,
        conditions: Optional[List[str]] = None,
        study_type: Optional[str] = None,
        overall_status: Optional[str] = None,
        lead_sponsor_name: Optional[str] = None,
        lead_sponsor_class: Optional[str] = None,
        collaborators: Optional[List[Dict[str, str]]] = None,
        secondary_identifiers: Optional[List[Dict[str, str]]] = None,
        enrollment_count: Optional[int] = None,
        enrollment_type: Optional[str] = None,
        start_date: Optional[str] = None,
        start_date_type: Optional[str] = None,
        status_verified_date: Optional[str] = None,
    ) -> dict:
        """Hold a registration's facts unsent so a wrong value is fixed before any identifier is consumed.

        Creates a draft when draft_id is omitted and revises the named draft when supplied, replacing
        only the fields you pass. A value that is not a real calendar date (YYYY-MM-DD) or a real
        YYYY-MM month is refused and the draft is left unchanged; every other doubtful value -
        malformed identifiers, DOI or ISBN values, future or out-of-range dates and missing required
        facts - is listed in validationErrors so the draft can be corrected or discarded. Drafts are
        invisible to search, resolution, study reads and the audit trail.

        Args:
            draft_id: Draft to revise, from a previous save or list_registration_drafts; omit to
                create a new draft.
            registry_code: NCT, ISRCTN, EUCTR, ACTRN, DRKS, ChiCTR, CTRI or UMIN.
            registration_identifier: Identifier recorded from the registrar; omit to have
                register_study mint one in the registry_code pattern.
            registration_date: Date-only YYYY-MM-DD real calendar date, not after today and not
                before start_date.
            registration_date_basis: REGISTRY_REGISTRATION, FIRST_SUBMITTED or FIRST_POSTED.
            first_submitted_date: Date-only first submission date; only for a registry publishing
                submission and posting dates separately.
            first_posted_date: Date-only first public posting date; registration_date may not be later.
            brief_title: Short title as registered.
            official_title: Full scientific title.
            acronym: Study acronym.
            conditions: Condition or disease term strings.
            study_type: INTERVENTIONAL, OBSERVATIONAL or EXPANDED_ACCESS.
            overall_status: Overall status catalogue value.
            lead_sponsor_name: Lead sponsor name.
            lead_sponsor_class: NIH, FED, OTHER_GOV, INDIV, INDUSTRY, NETWORK, AMBIG or OTHER.
            collaborators: Objects with keys name and class (class from the sponsor catalogue).
            secondary_identifiers: Objects with keys identifier, type and domain, for linkage only.
            enrollment_count: Target or actual enrollment count, zero or greater.
            enrollment_type: ACTUAL or ANTICIPATED.
            start_date: Date-only YYYY-MM-DD study start date.
            start_date_type: ACTUAL or ANTICIPATED; required when start_date is given.
            status_verified_date: Real YYYY-MM month the sponsor verified the status, not after this
                month.

        Returns:
            dict: the saved draft with draftId, the proposed facts, validationErrors (empty when
            registrable) and updatedAt. Pass draftId to register_study to consume it.
        """
        for name, value in (
            ("draft_id", draft_id), ("registry_code", registry_code),
            ("registration_identifier", registration_identifier), ("registration_date", registration_date),
            ("registration_date_basis", registration_date_basis),
            ("first_submitted_date", first_submitted_date), ("first_posted_date", first_posted_date),
            ("brief_title", brief_title), ("official_title", official_title), ("acronym", acronym),
            ("study_type", study_type), ("overall_status", overall_status),
            ("lead_sponsor_name", lead_sponsor_name), ("lead_sponsor_class", lead_sponsor_class),
            ("enrollment_type", enrollment_type), ("start_date", start_date),
            ("start_date_type", start_date_type), ("status_verified_date", status_verified_date),
        ):
            _, err = self._str_arg(value, name)
            if err:
                return err
        for name, value in (
            ("registration_date", registration_date),
            ("first_submitted_date", first_submitted_date),
            ("first_posted_date", first_posted_date),
            ("start_date", start_date),
        ):
            if value is not None and _parse_calendar_date(value) is None:
                return self._err("INVALID_DATE",
                                 f"{name} must be a real YYYY-MM-DD calendar date; the draft was not changed.",
                                 name)
        if status_verified_date is not None and _parse_month(status_verified_date) is None:
            return self._err("INVALID_DATE",
                             "status_verified_date must be a real YYYY-MM month; the draft was not changed.",
                             "status_verified_date")
        if enrollment_count is not None:
            if isinstance(enrollment_count, bool) or not isinstance(enrollment_count, int):
                return self._err("INVALID_PARAMETER_TYPE", "enrollment_count must be an integer.", "enrollment_count")
        if conditions is not None:
            if not isinstance(conditions, list) or not all(isinstance(c, str) for c in conditions):
                return self._err("INVALID_PARAMETER_TYPE", "conditions must be an array of strings.", "conditions")
        collab_rows: Optional[List[Collaborator]] = None
        if collaborators is not None:
            if not isinstance(collaborators, list):
                return self._err("INVALID_PARAMETER_TYPE", "collaborators must be an array of objects.", "collaborators")
            collab_rows = []
            for index, row in enumerate(collaborators):
                if not isinstance(row, dict) or not isinstance(row.get("name"), str) or not isinstance(row.get("class"), str):
                    return self._err("INVALID_COLLABORATOR",
                                     f"collaborators[{index}] must be an object with string keys name and class.",
                                     "collaborators")
                collab_rows.append(Collaborator(name=row["name"], cls=row["class"]))
        secondary_rows: Optional[List[SecondaryIdentifier]] = None
        if secondary_identifiers is not None:
            if not isinstance(secondary_identifiers, list):
                return self._err("INVALID_PARAMETER_TYPE", "secondary_identifiers must be an array of objects.",
                                 "secondary_identifiers")
            secondary_rows = []
            for index, row in enumerate(secondary_identifiers):
                if (not isinstance(row, dict) or not isinstance(row.get("identifier"), str)
                        or not isinstance(row.get("type"), str) or not isinstance(row.get("domain"), str)):
                    return self._err("INVALID_SECONDARY_IDENTIFIER",
                                     f"secondary_identifiers[{index}] must be an object with string keys identifier, type and domain.",
                                     "secondary_identifiers")
                secondary_rows.append(SecondaryIdentifier(identifier=row["identifier"], type=row["type"],
                                                          domain=row["domain"]))

        if draft_id is None:
            self.config.draft_seq += 1
            draft = RegistrationDraft(draft_id=f"DRF-{self.config.draft_seq:06d}", updated_at=self._now)
        else:
            draft = self.config.drafts.get(draft_id)
            if draft is None:
                if draft_id in self.config.discarded_drafts:
                    return self._err("DRAFT_NOT_EDITABLE", "This draft was already discarded.", "draft_id")
                return self._err("UNKNOWN_DRAFT", "No editable draft with this identifier exists.", "draft_id")

        if registry_code is not None:
            draft.registry_code = registry_code
        if registration_identifier is not None:
            draft.registration_identifier = registration_identifier
        if registration_date is not None:
            draft.registration_date = registration_date
        if registration_date_basis is not None:
            draft.registration_date_basis = registration_date_basis
        if first_submitted_date is not None:
            draft.first_submitted_date = first_submitted_date
        if first_posted_date is not None:
            draft.first_posted_date = first_posted_date
        if brief_title is not None:
            draft.brief_title = brief_title
        if official_title is not None:
            draft.official_title = official_title
        if acronym is not None:
            draft.acronym = acronym
        if conditions is not None:
            draft.conditions = list(conditions)
        if study_type is not None:
            draft.study_type = study_type
        if overall_status is not None:
            draft.overall_status = overall_status
        if lead_sponsor_name is not None:
            draft.lead_sponsor_name = lead_sponsor_name
        if lead_sponsor_class is not None:
            draft.lead_sponsor_class = lead_sponsor_class
        if collab_rows is not None:
            draft.collaborators = collab_rows
        if secondary_rows is not None:
            draft.secondary_identifiers = secondary_rows
        if enrollment_count is not None:
            draft.enrollment_count = enrollment_count
        if enrollment_type is not None:
            draft.enrollment_type = enrollment_type
        if start_date is not None:
            draft.start_date = start_date
        if start_date_type is not None:
            draft.start_date_type = start_date_type
        if status_verified_date is not None:
            draft.status_verified_date = status_verified_date
        draft.updated_at = self._now
        draft.validation_errors = self._validate_draft(draft)
        self.config.drafts[draft.draft_id] = draft
        return self._draft_out(draft)

    @tool
    def list_registration_drafts(self, registry_code: Optional[str] = None) -> dict:
        """List the unsent drafts still being worked on, newest first.

        Pure read over drafts only; consumed and discarded drafts are excluded. Returns an empty
        array when nothing is pending, never an error.

        Args:
            registry_code: Restrict to drafts proposing this code: NCT, ISRCTN, EUCTR, ACTRN, DRKS,
                ChiCTR, CTRI or UMIN; omit for every code.

        Returns:
            dict: drafts (draftId, registryCode, registrationIdentifier, registrationDate,
            briefTitle, validationErrorCount, updatedAt) and totalCount.
        """
        _, err = self._str_arg(registry_code, "registry_code")
        if err:
            return err
        if registry_code is not None and registry_code not in REGISTRY_CODES:
            return self._err("INVALID_REGISTRY_CODE", "Not one of the eight registry codes; see get_registry_reference.", "registry_code")
        rows = [d for d in self.config.drafts.values()
                if registry_code is None or d.registry_code == registry_code]
        rows.sort(key=lambda d: (-_parse_instant(d.updated_at).timestamp(), d.draft_id))
        return {
            "drafts": [
                {
                    "draftId": d.draft_id,
                    "registryCode": d.registry_code,
                    "registrationIdentifier": d.registration_identifier,
                    "registrationDate": d.registration_date,
                    "briefTitle": d.brief_title,
                    "validationErrorCount": len(d.validation_errors),
                    "updatedAt": d.updated_at,
                }
                for d in rows
            ],
            "totalCount": len(rows),
        }

    @tool
    def discard_registration_draft(self, draft_id: str, reason_code: str, note: Optional[str] = None) -> dict:
        """Throw away an unsent draft carrying a wrong value, consuming no identifier.

        The draft is deleted and its discard recorded. No registration is minted, no event is
        appended and every existing registration is unchanged; a proposed identifier stays available
        for a corrected draft.

        Args:
            draft_id: Draft to discard, from save_registration_draft or list_registration_drafts.
            reason_code: TYPO, WRONG_DATE, WRONG_SPONSOR, WRONG_IDENTIFIER or RECORDED_IN_ERROR.
            note: Free-text explanation retained with the discard.

        Returns:
            dict: draftId, discarded, reasonCode, identifierConsumed (false), recordCreated (false)
            and discardedAt.
        """
        for name, value in (("draft_id", draft_id), ("reason_code", reason_code), ("note", note)):
            _, err = self._str_arg(value, name)
            if err:
                return err
        if reason_code not in DISCARD_REASONS:
            return self._err("INVALID_REASON_CODE", "Not one of the draft discard reasons; see the parameter description.", "reason_code")
        draft = self.config.drafts.get(draft_id)
        if draft is None:
            if draft_id in self.config.discarded_drafts:
                return self._err("DRAFT_NOT_EDITABLE", "This draft was already discarded.", "draft_id")
            return self._err("UNKNOWN_DRAFT", "No editable draft with this identifier exists.", "draft_id")
        del self.config.drafts[draft_id]
        record = DraftDiscard(draft_id=draft_id, reason_code=reason_code, note=note, discarded_at=self._now)
        self.config.discarded_drafts[draft_id] = record
        return {
            "draftId": draft_id,
            "discarded": True,
            "reasonCode": reason_code,
            "identifierConsumed": False,
            "recordCreated": False,
            "discardedAt": record.discarded_at,
        }

    @tool
    def register_study(
        self,
        draft_id: str,
        protocol_primary_outcome_summary: Optional[str] = None,
        protocol_target_enrollment: Optional[int] = None,
        protocol_version_label: Optional[str] = None,
        protocol_document: Optional[Dict[str, str]] = None,
    ) -> dict:
        """Turn a validated draft into the durable registration, minting protocol version 1 in the same call.

        Consumes the draft only on success. Refuses without consuming it when the draft still has
        validation errors, when the identifier is malformed, belongs to another scheme, or already
        exists, and when any date is impossible or in the future. On refusal the draft stays editable.

        Args:
            draft_id: The validated draft to register, from save_registration_draft or
                list_registration_drafts.
            protocol_primary_outcome_summary: Primary outcome summary recorded on version 1.
            protocol_target_enrollment: Target enrollment for version 1; omit to fall back to the
                draft's enrollment count.
            protocol_version_label: Registrar version label for version 1, e.g. v1.0.
            protocol_document: Optional object with keys filename, upload_date (YYYY-MM-DD, not in
                the future) and document_type_code. No checksum is stored here.

        Returns:
            dict: registrationIdentifier, registryCode, recordStatus, registrationDate and basis,
            leadSponsor, currentProtocolVersion (1), protocolEffectiveDate, hasResults,
            resultsStanding, revisionNumber, draftConsumed and createdAt.
        """
        for name, value in (("draft_id", draft_id),
                            ("protocol_primary_outcome_summary", protocol_primary_outcome_summary),
                            ("protocol_version_label", protocol_version_label)):
            _, err = self._str_arg(value, name)
            if err:
                return err
        if protocol_target_enrollment is not None:
            if isinstance(protocol_target_enrollment, bool) or not isinstance(protocol_target_enrollment, int):
                return self._err("INVALID_PARAMETER_TYPE", "protocol_target_enrollment must be an integer.",
                                 "protocol_target_enrollment")
        document = None
        if protocol_document is not None:
            if not isinstance(protocol_document, dict):
                return self._err("INVALID_PARAMETER_TYPE", "protocol_document must be an object.", "protocol_document")
            filename = protocol_document.get("filename")
            upload_date = protocol_document.get("upload_date")
            type_code = protocol_document.get("document_type_code")
            if not isinstance(filename, str) or not filename.strip():
                return self._err("INVALID_PROTOCOL_DOCUMENT", "protocol_document.filename is required.", "protocol_document")
            if not isinstance(type_code, str) or not type_code.strip():
                return self._err("INVALID_PROTOCOL_DOCUMENT", "protocol_document.document_type_code is required.", "protocol_document")
            parsed_upload = _parse_calendar_date(upload_date) if isinstance(upload_date, str) else None
            if parsed_upload is None:
                return self._err("INVALID_PROTOCOL_DOCUMENT",
                                 "protocol_document.upload_date must be a real YYYY-MM-DD calendar date.",
                                 "protocol_document")
            if parsed_upload > self._today:
                return self._err("INVALID_PROTOCOL_DOCUMENT",
                                 "protocol_document.upload_date may not be after the registry reference date.",
                                 "protocol_document")
            document = ProtocolDocument(filename=filename, upload_date=upload_date, document_type_code=type_code)

        draft = self.config.drafts.get(draft_id)
        if draft is None:
            if draft_id in self.config.discarded_drafts:
                return self._err("DRAFT_NOT_EDITABLE", "This draft was already consumed by register_study or discarded.", "draft_id")
            return self._err("UNKNOWN_DRAFT", "No editable draft with this identifier exists.", "draft_id")
        errors = self._validate_draft(draft)
        draft.validation_errors = errors
        if errors:
            return self._err("DRAFT_INVALID",
                             "The draft still has blocking validation errors: " + "; ".join(errors),
                             "draft_id")
        if protocol_target_enrollment is not None and protocol_target_enrollment < 0:
            return self._err("INVALID_PARAMETER_RANGE", "protocol_target_enrollment must be zero or greater.",
                             "protocol_target_enrollment")

        identifier = draft.registration_identifier
        if identifier is None:
            identifier = self._mint_identifier(draft.registry_code, self._today)
        elif identifier in self.config.studies:
            return self._err("DUPLICATE_IDENTIFIER",
                             "A registration with this identifier already exists; use get_study or resolve_registration.",
                             "registration_identifier")

        now = self._now
        last_update = draft.first_posted_date or draft.registration_date
        study = StudyRegistration(
            registration_identifier=identifier,
            registry_code=draft.registry_code,
            registration_date=draft.registration_date,
            registration_date_basis=draft.registration_date_basis,
            first_submitted_date=draft.first_submitted_date,
            first_posted_date=draft.first_posted_date,
            last_update_posted_date=last_update,
            brief_title=draft.brief_title,
            official_title=draft.official_title,
            acronym=draft.acronym,
            conditions=list(draft.conditions),
            study_type=draft.study_type,
            overall_status=draft.overall_status,
            status_verified_date=draft.status_verified_date,
            start_date=draft.start_date,
            start_date_type=draft.start_date_type,
            lead_sponsor_name=draft.lead_sponsor_name,
            lead_sponsor_class=draft.lead_sponsor_class,
            collaborators=list(draft.collaborators),
            secondary_identifiers=list(draft.secondary_identifiers),
            enrollment_count=draft.enrollment_count,
            enrollment_type=draft.enrollment_type,
            has_results=False,
            record_status=("WITHDRAWN_BEFORE_ENROLLMENT" if draft.overall_status == "WITHDRAWN" else "ACTIVE"),
            revision_number=1,
            created_at=now,
            updated_at=now,
        )
        version = ProtocolVersion(
            registration_identifier=identifier,
            protocol_version_id=f"{identifier}#1",
            protocol_version=1,
            effective_date=draft.registration_date,
            version_label=protocol_version_label,
            change_reason_code=None,
            change_summary="Initial registration",
            primary_outcome_summary=protocol_primary_outcome_summary,
            target_enrollment=(
                protocol_target_enrollment if protocol_target_enrollment is not None else draft.enrollment_count
            ),
            protocol_document=document,
            status="CURRENT",
            supersedes_protocol_version=None,
            recorded_at=now,
        )
        study.model_dump()
        version.model_dump()
        self.config.studies[identifier] = study
        self.config.protocol_versions[version.protocol_version_id] = version
        self._event("REGISTERED", identifier, note="Registration recorded with protocol version 1.")
        del self.config.drafts[draft_id]
        return {
            "registrationIdentifier": identifier,
            "registryCode": study.registry_code,
            "recordStatus": study.record_status,
            "registrationDate": study.registration_date,
            "registrationDateBasis": study.registration_date_basis,
            "leadSponsor": {"name": study.lead_sponsor_name, "class": study.lead_sponsor_class},
            "currentProtocolVersion": 1,
            "protocolEffectiveDate": version.effective_date,
            "hasResults": False,
            "resultsStanding": "NONE",
            "revisionNumber": study.revision_number,
            "draftConsumed": True,
            "createdAt": study.created_at,
        }

    def _document_arg(self, value):
        """Validate an optional protocol_document object; returns (document, error)."""
        if value is None:
            return None, None
        if not isinstance(value, dict):
            return None, self._err("INVALID_PARAMETER_TYPE", "protocol_document must be an object.", "protocol_document")
        filename = value.get("filename")
        upload_date = value.get("upload_date")
        type_code = value.get("document_type_code")
        if not isinstance(filename, str) or not filename.strip():
            return None, self._err("INVALID_PROTOCOL_DOCUMENT", "protocol_document.filename is required.", "protocol_document")
        if not isinstance(type_code, str) or not type_code.strip():
            return None, self._err("INVALID_PROTOCOL_DOCUMENT", "protocol_document.document_type_code is required.", "protocol_document")
        parsed_upload = _parse_calendar_date(upload_date) if isinstance(upload_date, str) else None
        if parsed_upload is None:
            return None, self._err("INVALID_PROTOCOL_DOCUMENT",
                                   "protocol_document.upload_date must be a real YYYY-MM-DD calendar date.",
                                   "protocol_document")
        if parsed_upload > self._today:
            return None, self._err("INVALID_PROTOCOL_DOCUMENT",
                                   "protocol_document.upload_date may not be after the registry reference date.",
                                   "protocol_document")
        return ProtocolDocument(filename=filename, upload_date=upload_date, document_type_code=type_code), None

    @tool
    def register_protocol_version(
        self,
        registration_identifier: str,
        effective_date: str,
        change_reason_code: str,
        change_summary: str,
        version_label: Optional[str] = None,
        primary_outcome_summary: Optional[str] = None,
        target_enrollment: Optional[int] = None,
        protocol_document: Optional[Dict[str, str]] = None,
    ) -> dict:
        """Record an amendment as the next numbered protocol version on an ACTIVE registration.

        The new version becomes CURRENT and the previous CURRENT version is marked SUPERSEDED. The
        registration's revision number advances and its last-update-posted date moves to today, so a
        standing read taken earlier no longer describes the amended protocol.

        Args:
            registration_identifier: The ACTIVE registration the version belongs to.
            effective_date: Date-only YYYY-MM-DD the version takes effect; not before
                registration_date, not after today, not before the current version's effective date.
            change_reason_code: AMENDMENT, PROTOCOL_CLARIFICATION, SAMPLE_SIZE_CHANGE,
                OUTCOME_CHANGE, ELIGIBILITY_CHANGE or ADMINISTRATIVE.
            change_summary: Plain statement of what changed; required and retained with the version.
            version_label: Registrar version label such as v2.0.
            primary_outcome_summary: Primary outcome measure summary for this version.
            target_enrollment: Target enrollment stated by this version, zero or greater.
            protocol_document: Optional object with keys filename, upload_date (YYYY-MM-DD, not in
                the future) and document_type_code.

        Returns:
            dict: registrationIdentifier, protocolVersion, status, effectiveDate, changeReasonCode,
            changeSummary, supersedesProtocolVersion, supersededVersion, revisionNumber,
            lastUpdatePostedDate and recordedAt.
        """
        for name, value in (("registration_identifier", registration_identifier),
                            ("effective_date", effective_date),
                            ("change_reason_code", change_reason_code),
                            ("change_summary", change_summary),
                            ("version_label", version_label),
                            ("primary_outcome_summary", primary_outcome_summary)):
            _, err = self._str_arg(value, name)
            if err:
                return err
        if target_enrollment is not None:
            if isinstance(target_enrollment, bool) or not isinstance(target_enrollment, int):
                return self._err("INVALID_PARAMETER_TYPE", "target_enrollment must be an integer.", "target_enrollment")
            if target_enrollment < 0:
                return self._err("INVALID_PARAMETER_RANGE", "target_enrollment must be zero or greater.", "target_enrollment")
        study, err = self._lookup(registration_identifier)
        if err:
            return err
        err = self._writable(study)
        if err:
            return err
        if change_reason_code not in PROTOCOL_CHANGE_REASON:
            return self._err("INVALID_REASON_CODE", "Not one of the protocol change reasons; see get_registry_reference.", "change_reason_code")
        if not change_summary.strip():
            return self._err("MISSING_CHANGE_SUMMARY", "change_summary is required for every version after version 1.", "change_summary")
        parsed_effective = _parse_calendar_date(effective_date)
        if parsed_effective is None:
            return self._err("INVALID_DATE", "effective_date must be a real YYYY-MM-DD calendar date.", "effective_date")
        if parsed_effective > self._today:
            return self._err("EFFECTIVE_DATE_OUT_OF_RANGE", "effective_date may not be after today.", "effective_date")
        if parsed_effective < _parse_calendar_date(study.registration_date):
            return self._err("EFFECTIVE_DATE_OUT_OF_RANGE",
                             "effective_date must be on or after the registration date and no later than today.",
                             "effective_date")
        versions = self._versions(study.registration_identifier)
        live = [v for v in versions if v.status != "VOIDED"]
        previous = live[-1] if live else None
        if previous is not None and parsed_effective < _parse_calendar_date(previous.effective_date):
            return self._err("EFFECTIVE_DATE_OUT_OF_RANGE",
                             f"effective_date may not precede version {previous.protocol_version}'s effective date "
                             f"{previous.effective_date}.",
                             "effective_date")
        document, err = self._document_arg(protocol_document)
        if err:
            return err

        current = self._current_version(study.registration_identifier)
        next_number = max((v.protocol_version for v in versions), default=0) + 1
        now = self._now
        today_iso = self._today.isoformat()
        if current is not None:
            current.status = "SUPERSEDED"
        version = ProtocolVersion(
            registration_identifier=study.registration_identifier,
            protocol_version_id=f"{study.registration_identifier}#{next_number}",
            protocol_version=next_number,
            effective_date=effective_date,
            version_label=version_label,
            change_reason_code=change_reason_code,
            change_summary=change_summary,
            primary_outcome_summary=primary_outcome_summary,
            target_enrollment=target_enrollment,
            protocol_document=document,
            status="CURRENT",
            supersedes_protocol_version=current.protocol_version if current else None,
            recorded_at=now,
        )
        version.model_dump()
        self.config.protocol_versions[version.protocol_version_id] = version
        study.revision_number += 1
        study.last_update_posted_date = today_iso
        study.updated_at = now
        self._event("PROTOCOL_VERSION_RECORDED", study.registration_identifier,
                    reason=change_reason_code, note=change_summary,
                    changed=["protocol_version"], protocol_version=next_number)
        return {
            "registrationIdentifier": study.registration_identifier,
            "protocolVersion": version.protocol_version,
            "status": version.status,
            "effectiveDate": version.effective_date,
            "changeReasonCode": version.change_reason_code,
            "changeSummary": version.change_summary,
            "supersedesProtocolVersion": version.supersedes_protocol_version,
            "supersededVersion": (
                {
                    "protocolVersion": current.protocol_version,
                    "status": current.status,
                    "effectiveDate": current.effective_date,
                }
                if current is not None else None
            ),
            "revisionNumber": study.revision_number,
            "lastUpdatePostedDate": study.last_update_posted_date,
            "recordedAt": version.recorded_at,
        }

    @tool
    def correct_protocol_version(
        self,
        registration_identifier: str,
        protocol_version: int,
        correction_reason_code: str,
        effective_date: Optional[str] = None,
        version_label: Optional[str] = None,
        change_summary: Optional[str] = None,
        primary_outcome_summary: Optional[str] = None,
        target_enrollment: Optional[int] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Fix a wrong date, label, summary or target on a recorded protocol version append-only.

        Replaced values are retained in priorValues, the version is never renumbered and its status
        is untouched. The registration's revision number advances and its last-update-posted date
        moves to today.

        Args:
            registration_identifier: Registration owning the version.
            protocol_version: The version number to correct, 1 or greater.
            correction_reason_code: TYPO, WRONG_DATE, WRONG_SPONSOR, WRONG_IDENTIFIER or
                RECORDED_IN_ERROR.
            effective_date: Corrected date-only YYYY-MM-DD; omit to leave the current value.
            version_label: Corrected registrar version label; omit to leave the current value.
            change_summary: Corrected change summary; omit to leave the current value.
            primary_outcome_summary: Corrected primary outcome summary; omit to leave the current value.
            target_enrollment: Corrected target enrollment, zero or greater; omit to leave it.
            note: Free-text explanation retained on the event.

        Returns:
            dict: registrationIdentifier, protocolVersion, status, effectiveDate, priorValues,
            changedFields, revisionNumber and correctedAt.
        """
        for name, value in (("registration_identifier", registration_identifier),
                            ("correction_reason_code", correction_reason_code),
                            ("effective_date", effective_date), ("version_label", version_label),
                            ("change_summary", change_summary),
                            ("primary_outcome_summary", primary_outcome_summary), ("note", note)):
            _, err = self._str_arg(value, name)
            if err:
                return err
        if isinstance(protocol_version, bool) or not isinstance(protocol_version, int):
            return self._err("INVALID_PARAMETER_TYPE", "protocol_version must be an integer.", "protocol_version")
        if target_enrollment is not None:
            if isinstance(target_enrollment, bool) or not isinstance(target_enrollment, int):
                return self._err("INVALID_PARAMETER_TYPE", "target_enrollment must be an integer.", "target_enrollment")
            if target_enrollment < 0:
                return self._err("INVALID_PARAMETER_RANGE", "target_enrollment must be zero or greater.", "target_enrollment")
        study, err = self._lookup(registration_identifier)
        if err:
            return err
        err = self._frozen(study)
        if err:
            return err
        if correction_reason_code not in CORRECTION_REASON:
            return self._err("INVALID_REASON_CODE", "Not one of the correction reasons; see get_registry_reference.", "correction_reason_code")
        version = self.config.protocol_versions.get(f"{study.registration_identifier}#{protocol_version}")
        if version is None:
            return self._err("UNKNOWN_PROTOCOL_VERSION", "No protocol version with this number exists for the registration.", "protocol_version")
        if version.status == "VOIDED":
            return self._err("VERSION_NOT_CORRECTABLE",
                             "A VOIDED protocol version cannot be corrected; record a new version instead.",
                             "protocol_version")
        supplied = [
            name for name, value in (
                ("effective_date", effective_date), ("version_label", version_label),
                ("change_summary", change_summary),
                ("primary_outcome_summary", primary_outcome_summary),
                ("target_enrollment", target_enrollment),
            ) if value is not None
        ]
        if not supplied:
            return self._err("NO_CHANGE_SUPPLIED", "Supply at least one field to correct.", None)
        if effective_date is not None:
            parsed = _parse_calendar_date(effective_date)
            if parsed is None:
                return self._err("INVALID_DATE", "effective_date must be a real YYYY-MM-DD calendar date.", "effective_date")
            if parsed > self._today:
                return self._err("EFFECTIVE_DATE_OUT_OF_RANGE", "effective_date may not be after today.", "effective_date")
            if parsed < _parse_calendar_date(study.registration_date):
                return self._err("EFFECTIVE_DATE_OUT_OF_RANGE", "effective_date must be on or after the registration date.", "effective_date")
            live = [v for v in self._versions(study.registration_identifier) if v.status != "VOIDED"]
            for other in live:
                if other.protocol_version == version.protocol_version:
                    continue
                other_date = _parse_calendar_date(other.effective_date)
                if other.protocol_version < version.protocol_version and parsed < other_date:
                    return self._err("EFFECTIVE_DATE_OUT_OF_RANGE",
                                     f"effective_date may not precede version {other.protocol_version}'s effective date {other.effective_date}.",
                                     "effective_date")
                if other.protocol_version > version.protocol_version and parsed > other_date:
                    return self._err("EFFECTIVE_DATE_OUT_OF_RANGE",
                                     f"effective_date may not follow version {other.protocol_version}'s effective date {other.effective_date}.",
                                     "effective_date")
        if change_summary is not None and not change_summary.strip():
            return self._err("MISSING_CHANGE_SUMMARY", "change_summary may not be blank.", "change_summary")

        prior: Dict[str, str] = dict(version.prior_values)
        for name in supplied:
            old = getattr(version, name)
            if old is not None:
                prior.setdefault(name, str(old))
        version.prior_values = prior
        if effective_date is not None:
            version.effective_date = effective_date
        if version_label is not None:
            version.version_label = version_label
        if change_summary is not None:
            version.change_summary = change_summary
        if primary_outcome_summary is not None:
            version.primary_outcome_summary = primary_outcome_summary
        if target_enrollment is not None:
            version.target_enrollment = target_enrollment
        version.correction_reason_code = correction_reason_code
        version.correction_note = note
        now = self._now
        study.revision_number += 1
        study.last_update_posted_date = self._today.isoformat()
        study.updated_at = now
        study.last_correction_reason = correction_reason_code
        study.last_corrected_at = now
        self._event("PROTOCOL_VERSION_CORRECTED", study.registration_identifier,
                    reason=correction_reason_code, note=note, changed=supplied,
                    prior=prior, protocol_version=version.protocol_version)
        return {
            "registrationIdentifier": study.registration_identifier,
            "protocolVersion": version.protocol_version,
            "status": version.status,
            "effectiveDate": version.effective_date,
            "priorValues": dict(version.prior_values),
            "changedFields": supplied,
            "revisionNumber": study.revision_number,
            "correctedAt": now,
        }

    @tool
    def void_protocol_version(
        self,
        registration_identifier: str,
        protocol_version: int,
        reason_code: str,
        note: Optional[str] = None,
    ) -> dict:
        """Retire a protocol version recorded in error so it is never cited, keeping it on the record.

        The version is marked VOIDED with its reason retained and the highest remaining non-voided
        version is restored to CURRENT, so the registration always has exactly one current version.
        The registration's revision number advances and its last-update-posted date moves to today.

        Args:
            registration_identifier: Registration owning the version.
            protocol_version: Version number to void, 2 or greater.
            reason_code: RECORDED_IN_ERROR, DUPLICATE_REGISTRATION or TYPO.
            note: Free-text explanation retained on the version and the event.

        Returns:
            dict: registrationIdentifier, voidedProtocolVersion, voidedStatus,
            currentProtocolVersion, currentEffectiveDate, revisionNumber, lastUpdatePostedDate and
            voidedAt.
        """
        for name, value in (("registration_identifier", registration_identifier),
                            ("reason_code", reason_code), ("note", note)):
            _, err = self._str_arg(value, name)
            if err:
                return err
        if isinstance(protocol_version, bool) or not isinstance(protocol_version, int):
            return self._err("INVALID_PARAMETER_TYPE", "protocol_version must be an integer.", "protocol_version")
        if protocol_version < 2:
            return self._err("VERSION_NOT_VOIDABLE",
                             "Protocol version 1 cannot be voided; a registration always has at least one protocol version.",
                             "protocol_version")
        study, err = self._lookup(registration_identifier)
        if err:
            return err
        err = self._frozen(study)
        if err:
            return err
        if reason_code not in WITHDRAWAL_REASONS:
            return self._err("INVALID_REASON_CODE", "RECORDED_IN_ERROR, DUPLICATE_REGISTRATION or TYPO.", "reason_code")
        version = self.config.protocol_versions.get(f"{study.registration_identifier}#{protocol_version}")
        if version is None:
            return self._err("UNKNOWN_PROTOCOL_VERSION", "No protocol version with this number exists for the registration.", "protocol_version")
        if version.status == "VOIDED":
            return self._err("VERSION_ALREADY_VOIDED", "This protocol version is already voided.", "protocol_version")
        now = self._now
        version.status = "VOIDED"
        version.void_reason_code = reason_code
        version.void_note = note
        version.voided_at = now
        live = [v for v in self._versions(study.registration_identifier) if v.status != "VOIDED"]
        if not live:
            return self._err("VERSION_NOT_VOIDABLE",
                             "Voiding this version would leave the registration without a protocol version.",
                             "protocol_version")
        for v in live:
            v.status = "SUPERSEDED"
        restored = live[-1]
        restored.status = "CURRENT"
        study.revision_number += 1
        study.last_update_posted_date = self._today.isoformat()
        study.updated_at = now
        self._event("PROTOCOL_VERSION_VOIDED", study.registration_identifier, reason=reason_code,
                    note=note, changed=["status"], prior={"status": "CURRENT" if protocol_version == restored.protocol_version else "SUPERSEDED"},
                    protocol_version=protocol_version)
        return {
            "registrationIdentifier": study.registration_identifier,
            "voidedProtocolVersion": protocol_version,
            "voidedStatus": "VOIDED",
            "currentProtocolVersion": restored.protocol_version,
            "currentEffectiveDate": restored.effective_date,
            "revisionNumber": study.revision_number,
            "lastUpdatePostedDate": study.last_update_posted_date,
            "voidedAt": now,
        }

    @tool
    def record_results_posting(
        self,
        registration_identifier: str,
        posted_date: str,
        posting_type: str,
        posting_content: List[str],
        supersedes_posting_id: Optional[str] = None,
    ) -> dict:
        """Record results against an ACTIVE registration, superseding the current posting when one exists.

        The new posting becomes current; any predecessor stays readable with its supersession link. The
        first non-withdrawn posting sets the registration's results-first-posted date once; every later
        posting moves only the last-update-posted date. The revision number advances.

        Args:
            registration_identifier: The ACTIVE registration the results belong to.
            posted_date: Date-only YYYY-MM-DD the results were posted; not before registration_date, not
                after today, and not before the predecessor's posted date when superseding.
            posting_type: SUMMARY, TABLES or DOCUMENT.
            posting_content: Non-empty array drawn from participant_flow, baseline_characteristics,
                outcome_measures, adverse_events and more_info.
            supersedes_posting_id: The current posting this one replaces, from get_study or
                get_registration_standing; omit to supersede the current posting automatically or to
                record the first posting.

        Returns:
            dict: resultsPostingId, registrationIdentifier, postingVersion, postedDate, postingType,
            postingContent, isCurrent, supersedesPostingId, supersededPosting, hasResults,
            resultsFirstPostedDate, lastUpdatePostedDate, revisionNumber and recordedAt.
        """
        for name, value in (("registration_identifier", registration_identifier),
                            ("posted_date", posted_date), ("posting_type", posting_type),
                            ("supersedes_posting_id", supersedes_posting_id)):
            _, err = self._str_arg(value, name)
            if err:
                return err
        if not isinstance(posting_content, list) or not all(isinstance(c, str) for c in posting_content):
            return self._err("INVALID_PARAMETER_TYPE", "posting_content must be an array of strings.", "posting_content")
        study, err = self._lookup(registration_identifier)
        if err:
            return err
        err = self._writable(study)
        if err:
            return err
        if posting_type not in POSTING_TYPE:
            return self._err("INVALID_POSTING_TYPE", "Not one of SUMMARY, TABLES or DOCUMENT.", "posting_type")
        if not posting_content:
            return self._err("EMPTY_POSTING_CONTENT", "posting_content must list at least one results module code.", "posting_content")
        unknown = [c for c in posting_content if c not in RESULTS_CONTENT_CODES]
        if unknown:
            return self._err("INVALID_POSTING_CONTENT",
                             "Unknown results content code(s): " + ", ".join(unknown) + ".",
                             "posting_content")
        parsed_posted = _parse_calendar_date(posted_date)
        if parsed_posted is None:
            return self._err("INVALID_DATE", "posted_date must be a real YYYY-MM-DD calendar date.", "posted_date")
        if parsed_posted > self._today:
            return self._err("POSTED_DATE_IN_FUTURE", "posted_date may not be after the registry reference date.", "posted_date")
        if parsed_posted < _parse_calendar_date(study.registration_date):
            return self._err("POSTED_DATE_OUT_OF_RANGE", "posted_date may not precede the registration date.", "posted_date")
        postings = self._postings(study.registration_identifier)
        current_posting = self._current_posting(study.registration_identifier)
        predecessor = None
        if supersedes_posting_id is not None:
            predecessor = self.config.results_postings.get(supersedes_posting_id)
            if predecessor is None or predecessor.registration_identifier != study.registration_identifier:
                return self._err("UNKNOWN_POSTING",
                                 "No posting with this identifier belongs to the registration.",
                                 "supersedes_posting_id")
            if not predecessor.is_current or predecessor.withdrawn_at is not None:
                return self._err("POSTING_NOT_CURRENT",
                                 "Only the registration's current posting may be superseded.",
                                 "supersedes_posting_id")
        else:
            predecessor = current_posting
        if predecessor is not None and parsed_posted < _parse_calendar_date(predecessor.posted_date):
            return self._err("BACKDATED_SUPERSESSION",
                             "A successor posting's posted_date cannot precede the posting it supersedes.",
                             "posted_date")
        next_version = max((p.posting_version for p in postings), default=0) + 1
        posting_id = f"RP-{study.registration_identifier}-{next_version}"
        if posting_id in self.config.results_postings:
            return self._err("POSTING_ID_CONFLICT", "The next posting identifier is already in use.", "registration_identifier")
        now = self._now
        if predecessor is not None:
            predecessor.is_current = False
            predecessor.superseded_by_posting_id = posting_id
        posting = ResultsPosting(
            results_posting_id=posting_id,
            registration_identifier=study.registration_identifier,
            posting_version=next_version,
            posted_date=posted_date,
            posting_type=posting_type,
            posting_content=list(posting_content),
            is_current=True,
            supersedes_posting_id=predecessor.results_posting_id if predecessor else None,
            recorded_at=now,
        )
        posting.model_dump()
        self.config.results_postings[posting_id] = posting
        self._recompute_results(study)
        study.revision_number += 1
        study.last_update_posted_date = self._today.isoformat()
        study.updated_at = now
        self._event("RESULTS_POSTED", study.registration_identifier, note="Results posting recorded.",
                    changed=["results_postings"], results_posting_id=posting_id)
        return {
            "resultsPostingId": posting_id,
            "registrationIdentifier": study.registration_identifier,
            "postingVersion": posting.posting_version,
            "postedDate": posting.posted_date,
            "postingType": posting.posting_type,
            "postingContent": list(posting.posting_content),
            "isCurrent": posting.is_current,
            "supersedesPostingId": posting.supersedes_posting_id,
            "supersededPosting": (
                {
                    "resultsPostingId": predecessor.results_posting_id,
                    "isCurrent": predecessor.is_current,
                    "supersededByPostingId": predecessor.superseded_by_posting_id,
                }
                if predecessor is not None else None
            ),
            "hasResults": study.has_results,
            "resultsFirstPostedDate": study.results_first_posted_date,
            "lastUpdatePostedDate": study.last_update_posted_date,
            "revisionNumber": study.revision_number,
            "recordedAt": posting.recorded_at,
        }

    @tool
    def withdraw_results_posting(
        self,
        registration_identifier: str,
        results_posting_id: str,
        reason_code: str,
        note: Optional[str] = None,
    ) -> dict:
        """Withdraw a results posting recorded in error while keeping the posting and its dates on the record.

        The posting is retained with its withdrawal instant, reason and note, and stops being current;
        when it had a predecessor that predecessor is restored to current. hasResults is recomputed over
        the remaining non-withdrawn postings and the results-first-posted date is never erased.

        Args:
            registration_identifier: Registration owning the posting.
            results_posting_id: The posting to withdraw, e.g. RP-NCT04000165-2, from get_study or
                get_registration_standing.
            reason_code: RECORDED_IN_ERROR, DUPLICATE_REGISTRATION or TYPO.
            note: Free-text explanation of why the posting was recorded in error.

        Returns:
            dict: registrationIdentifier, resultsPostingId, withdrawnAt, withdrawalReasonCode,
            withdrawalNote, restoredCurrentPostingId, hasResults, resultsStanding,
            resultsFirstPostedDate, lastUpdatePostedDate and revisionNumber.
        """
        for name, value in (("registration_identifier", registration_identifier),
                            ("results_posting_id", results_posting_id),
                            ("reason_code", reason_code), ("note", note)):
            _, err = self._str_arg(value, name)
            if err:
                return err
        study, err = self._lookup(registration_identifier)
        if err:
            return err
        err = self._frozen(study)
        if err:
            return err
        if reason_code not in WITHDRAWAL_REASONS:
            return self._err("INVALID_REASON_CODE", "RECORDED_IN_ERROR, DUPLICATE_REGISTRATION or TYPO.", "reason_code")
        posting = self.config.results_postings.get(results_posting_id)
        if posting is None or posting.registration_identifier != study.registration_identifier:
            return self._err("UNKNOWN_POSTING",
                             "No posting with this identifier belongs to the registration.",
                             "results_posting_id")
        if posting.withdrawn_at is not None:
            return self._err("POSTING_ALREADY_WITHDRAWN", "This posting is already withdrawn.", "results_posting_id")
        was_current = posting.is_current
        now = self._now
        posting.is_current = False
        posting.withdrawn_at = now
        posting.withdrawal_reason_code = reason_code
        posting.withdrawal_note = note
        restored = None
        if was_current and posting.supersedes_posting_id is not None:
            candidate = self.config.results_postings.get(posting.supersedes_posting_id)
            if candidate is not None and candidate.withdrawn_at is None:
                candidate.is_current = True
                candidate.superseded_by_posting_id = None
                restored = candidate
        elif was_current:
            live = [p for p in self._postings(study.registration_identifier)
                    if p.withdrawn_at is None and p.results_posting_id != posting.results_posting_id]
            if live:
                restored = live[-1]
                restored.is_current = True
                restored.superseded_by_posting_id = None
        self._recompute_results(study)
        study.revision_number += 1
        study.last_update_posted_date = self._today.isoformat()
        study.updated_at = now
        self._event("RESULTS_POSTING_WITHDRAWN", study.registration_identifier, reason=reason_code,
                    note=note, changed=["results_postings"], results_posting_id=results_posting_id)
        return {
            "registrationIdentifier": study.registration_identifier,
            "resultsPostingId": posting.results_posting_id,
            "withdrawnAt": posting.withdrawn_at,
            "withdrawalReasonCode": posting.withdrawal_reason_code,
            "withdrawalNote": posting.withdrawal_note,
            "restoredCurrentPostingId": restored.results_posting_id if restored else None,
            "hasResults": study.has_results,
            "resultsStanding": self._results_standing(study, self._postings(study.registration_identifier)),
            "resultsFirstPostedDate": study.results_first_posted_date,
            "lastUpdatePostedDate": study.last_update_posted_date,
            "revisionNumber": study.revision_number,
        }

    @tool
    def correct_registration(
        self,
        registration_identifier: str,
        correction_reason_code: str,
        brief_title: Optional[str] = None,
        official_title: Optional[str] = None,
        acronym: Optional[str] = None,
        lead_sponsor_name: Optional[str] = None,
        lead_sponsor_class: Optional[str] = None,
        registration_date: Optional[str] = None,
        study_type: Optional[str] = None,
        enrollment_count: Optional[int] = None,
        enrollment_type: Optional[str] = None,
        conditions: Optional[List[str]] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Repair a wrong registered fact append-only, retaining the replaced value on the event.

        Only the supplied fields change; each replaced value is recorded in priorValues. The identifier
        is never rewritten and protocol versions and results postings are untouched. Correcting a
        registration date does not change its basis.

        Args:
            registration_identifier: The registration to correct.
            correction_reason_code: TYPO, WRONG_DATE, WRONG_SPONSOR, WRONG_IDENTIFIER or
                RECORDED_IN_ERROR.
            brief_title: Corrected short title; omit to leave the current value.
            official_title: Corrected official title; omit to leave the current value.
            acronym: Corrected acronym; omit to leave the current value.
            lead_sponsor_name: Corrected lead sponsor name; omit to leave the current value.
            lead_sponsor_class: NIH, FED, OTHER_GOV, INDIV, INDUSTRY, NETWORK, AMBIG or OTHER.
            registration_date: Corrected date-only YYYY-MM-DD; not in the future, not after
                first_posted_date and not before start_date.
            study_type: INTERVENTIONAL, OBSERVATIONAL or EXPANDED_ACCESS.
            enrollment_count: Corrected enrollment count, zero or greater.
            enrollment_type: ACTUAL or ANTICIPATED.
            conditions: Corrected condition terms, replacing the whole list.
            note: Free-text explanation retained on the event.

        Returns:
            dict: registrationIdentifier, changedFields, priorValues, leadSponsor, registrationDate,
            registrationDateBasis, revisionNumber, lastUpdatePostedDate and correctedAt.
        """
        for name, value in (("registration_identifier", registration_identifier),
                            ("correction_reason_code", correction_reason_code),
                            ("brief_title", brief_title), ("official_title", official_title),
                            ("acronym", acronym), ("lead_sponsor_name", lead_sponsor_name),
                            ("lead_sponsor_class", lead_sponsor_class),
                            ("registration_date", registration_date), ("study_type", study_type),
                            ("enrollment_type", enrollment_type), ("note", note)):
            _, err = self._str_arg(value, name)
            if err:
                return err
        if enrollment_count is not None:
            if isinstance(enrollment_count, bool) or not isinstance(enrollment_count, int):
                return self._err("INVALID_PARAMETER_TYPE", "enrollment_count must be an integer.", "enrollment_count")
            if enrollment_count < 0:
                return self._err("INVALID_PARAMETER_RANGE", "enrollment_count must be zero or greater.", "enrollment_count")
        if conditions is not None:
            if not isinstance(conditions, list) or not all(isinstance(c, str) for c in conditions):
                return self._err("INVALID_PARAMETER_TYPE", "conditions must be an array of strings.", "conditions")
        study, err = self._lookup(registration_identifier)
        if err:
            return err
        err = self._frozen(study)
        if err:
            return err
        if correction_reason_code not in CORRECTION_REASON:
            return self._err("INVALID_REASON_CODE", "Not one of the correction reasons; see get_registry_reference.", "correction_reason_code")
        supplied = [
            name for name, value in (
                ("brief_title", brief_title), ("official_title", official_title),
                ("acronym", acronym), ("lead_sponsor_name", lead_sponsor_name),
                ("lead_sponsor_class", lead_sponsor_class), ("registration_date", registration_date),
                ("study_type", study_type), ("enrollment_count", enrollment_count),
                ("enrollment_type", enrollment_type),
                ("conditions", conditions),
            ) if value is not None
        ]
        if not supplied:
            return self._err("NO_CHANGE_SUPPLIED", "Supply at least one field to correct.", None)
        if lead_sponsor_class is not None and lead_sponsor_class not in SPONSOR_CLASS:
            return self._err("INVALID_SPONSOR_CLASS", "Not one of the sponsor class catalogue values.", "lead_sponsor_class")
        if study_type is not None and study_type not in STUDY_TYPE:
            return self._err("INVALID_STUDY_TYPE", "Not one of INTERVENTIONAL, OBSERVATIONAL or EXPANDED_ACCESS.", "study_type")
        if enrollment_type is not None and enrollment_type not in ENROLLMENT_TYPE:
            return self._err("INVALID_ENROLLMENT_TYPE", "ACTUAL or ANTICIPATED.", "enrollment_type")
        if brief_title is not None and not brief_title.strip():
            return self._err("MISSING_BRIEF_TITLE", "brief_title may not be blank.", "brief_title")
        if lead_sponsor_name is not None and not lead_sponsor_name.strip():
            return self._err("MISSING_SPONSOR", "lead_sponsor_name may not be blank.", "lead_sponsor_name")
        if registration_date is not None:
            parsed = _parse_calendar_date(registration_date)
            if parsed is None:
                return self._err("INVALID_DATE", "registration_date must be a real YYYY-MM-DD calendar date.", "registration_date")
            if parsed > self._today:
                return self._err("REGISTRATION_DATE_IN_FUTURE", "registration_date may not be after the registry reference date.", "registration_date")
            if study.first_posted_date and parsed > _parse_calendar_date(study.first_posted_date):
                return self._err("REGISTRATION_DATE_OUT_OF_RANGE", "registration_date may not be later than first_posted_date.", "registration_date")
            if study.start_date and parsed < _parse_calendar_date(study.start_date):
                return self._err("REGISTRATION_DATE_OUT_OF_RANGE", "registration_date may not precede start_date.", "registration_date")
        prior: Dict[str, str] = {}
        for name in supplied:
            old = getattr(study, name)
            if isinstance(old, list):
                prior[name] = "; ".join(old)
            elif old is not None:
                prior[name] = str(old)
        if brief_title is not None:
            study.brief_title = brief_title
        if official_title is not None:
            study.official_title = official_title
        if acronym is not None:
            study.acronym = acronym
        if lead_sponsor_name is not None:
            study.lead_sponsor_name = lead_sponsor_name
        if lead_sponsor_class is not None:
            study.lead_sponsor_class = lead_sponsor_class
        if registration_date is not None:
            study.registration_date = registration_date
        if study_type is not None:
            study.study_type = study_type
        if enrollment_count is not None:
            study.enrollment_count = enrollment_count
        if enrollment_type is not None:
            study.enrollment_type = enrollment_type
        if conditions is not None:
            study.conditions = list(conditions)
        now = self._now
        study.revision_number += 1
        study.last_update_posted_date = self._today.isoformat()
        study.updated_at = now
        study.last_correction_reason = correction_reason_code
        study.last_corrected_at = now
        self._event("REGISTRATION_CORRECTED", study.registration_identifier,
                    reason=correction_reason_code, note=note, changed=supplied, prior=prior)
        return {
            "registrationIdentifier": study.registration_identifier,
            "changedFields": supplied,
            "priorValues": prior,
            "leadSponsor": {"name": study.lead_sponsor_name, "class": study.lead_sponsor_class},
            "registrationDate": study.registration_date,
            "registrationDateBasis": study.registration_date_basis,
            "revisionNumber": study.revision_number,
            "lastUpdatePostedDate": study.last_update_posted_date,
            "correctedAt": now,
        }

    @tool
    def update_overall_status(
        self,
        registration_identifier: str,
        overall_status: str,
        status_verified_date: str,
        note: Optional[str] = None,
    ) -> dict:
        """Record a change in the study's overall status with the month the sponsor verified it.

        A status of WITHDRAWN with no results posting moves the record to WITHDRAWN_BEFORE_ENROLLMENT;
        moving such a record off WITHDRAWN as a recorded-in-error repair returns it to ACTIVE. The
        revision number advances and the last-update-posted date moves to today.

        Args:
            registration_identifier: The registration whose overall status changes.
            overall_status: ACTIVE_NOT_RECRUITING, COMPLETED, ENROLLING_BY_INVITATION,
                NOT_YET_RECRUITING, RECRUITING, SUSPENDED, TERMINATED, UNKNOWN or WITHDRAWN.
            status_verified_date: YYYY-MM month the sponsor verified the new status; not after this
                month.
            note: Free-text explanation retained on the event.

        Returns:
            dict: registrationIdentifier, overallStatus, statusVerifiedDate, recordStatus,
            revisionNumber, lastUpdatePostedDate and updatedAt.
        """
        for name, value in (("registration_identifier", registration_identifier),
                            ("overall_status", overall_status),
                            ("status_verified_date", status_verified_date), ("note", note)):
            _, err = self._str_arg(value, name)
            if err:
                return err
        study, err = self._lookup(registration_identifier)
        if err:
            return err
        err = self._frozen(study)
        if err:
            return err
        if overall_status not in OVERALL_STATUS:
            return self._err("INVALID_OVERALL_STATUS", "Not one of the overall status catalogue values; see get_registry_reference.", "overall_status")
        month = _parse_month(status_verified_date)
        if month is None:
            return self._err("INVALID_DATE", "status_verified_date must be a real YYYY-MM month.", "status_verified_date")
        if month > self._today.strftime("%Y-%m"):
            return self._err("STATUS_MONTH_IN_FUTURE", "status_verified_date may not be after the current month.", "status_verified_date")
        if overall_status == study.overall_status:
            return self._err("UNCHANGED_STATUS", "The registration already carries this overall status.", "overall_status")
        prior = {"overall_status": study.overall_status}
        if study.status_verified_date:
            prior["status_verified_date"] = study.status_verified_date
        prior["record_status"] = study.record_status
        changed = ["overall_status", "status_verified_date"]
        study.overall_status = overall_status
        study.status_verified_date = month
        if overall_status == "WITHDRAWN" and not study.has_results:
            study.record_status = "WITHDRAWN_BEFORE_ENROLLMENT"
            changed.append("record_status")
        elif study.record_status == "WITHDRAWN_BEFORE_ENROLLMENT":
            study.record_status = "ACTIVE"
            changed.append("record_status")
        now = self._now
        study.revision_number += 1
        study.last_update_posted_date = self._today.isoformat()
        study.updated_at = now
        self._event("OVERALL_STATUS_UPDATED", study.registration_identifier, note=note,
                    changed=changed, prior=prior)
        return {
            "registrationIdentifier": study.registration_identifier,
            "overallStatus": study.overall_status,
            "statusVerifiedDate": study.status_verified_date,
            "recordStatus": study.record_status,
            "revisionNumber": study.revision_number,
            "lastUpdatePostedDate": study.last_update_posted_date,
            "updatedAt": study.updated_at,
        }

    @tool
    def supersede_registration(
        self,
        registration_identifier: str,
        superseded_by_registration_identifier: str,
        effective_date: str,
        note: Optional[str] = None,
    ) -> dict:
        """Mark a duplicate registration as replaced by the surviving identifier, freezing the loser.

        The losing record becomes SUPERSEDED and its standing read then answers citeInstead with the
        survivor; the surviving record stays ACTIVE and gains the supersedes link. Both revision
        numbers advance. Self-supersession and any supersession that would form a cycle are refused.

        Args:
            registration_identifier: The losing duplicate registration, which becomes SUPERSEDED.
            superseded_by_registration_identifier: The surviving registration to cite instead; must be
                an existing ACTIVE identifier.
            effective_date: Date-only YYYY-MM-DD the supersession takes effect; not in the future and
                not before either registration_date.
            note: Free-text explanation, e.g. which registration the sponsor treats as authoritative.

        Returns:
            dict: registrationIdentifier, recordStatus, supersededByRegistrationIdentifier,
            supersessionEffectiveDate, reasonCode, survivor, loserRevisionNumber,
            survivorRevisionNumber and recordedAt.
        """
        for name, value in (("registration_identifier", registration_identifier),
                            ("superseded_by_registration_identifier", superseded_by_registration_identifier),
                            ("effective_date", effective_date), ("note", note)):
            _, err = self._str_arg(value, name)
            if err:
                return err
        loser, err = self._lookup(registration_identifier)
        if err:
            return err
        if loser.record_status in ("SUPERSEDED", "RETIRED"):
            return self._err("ALREADY_TERMINAL",
                             "The registration is already RETIRED or SUPERSEDED.",
                             "registration_identifier")
        survivor, err = self._lookup(superseded_by_registration_identifier)
        if err:
            return err
        if survivor.registration_identifier == loser.registration_identifier:
            return self._err("SELF_SUPERSESSION", "A registration cannot supersede itself.", "superseded_by_registration_identifier")
        if survivor.record_status != "ACTIVE":
            return self._err("SURVIVOR_NOT_ACTIVE",
                             "The surviving registration must be ACTIVE; a SUPERSEDED, RETIRED or withdrawn record cannot survive.",
                             "superseded_by_registration_identifier")
        seen = {loser.registration_identifier}
        cursor = survivor
        while cursor is not None:
            if cursor.registration_identifier in seen:
                return self._err("SUPERSESSION_CYCLE",
                                 "The proposed survivor is already superseded by this registration; supersession must be acyclic.",
                                 "superseded_by_registration_identifier")
            seen.add(cursor.registration_identifier)
            next_id = cursor.superseded_by_registration_identifier
            cursor = self.config.studies.get(next_id) if next_id else None
        parsed = _parse_calendar_date(effective_date)
        if parsed is None:
            return self._err("INVALID_DATE", "effective_date must be a real YYYY-MM-DD calendar date.", "effective_date")
        if parsed > self._today:
            return self._err("EFFECTIVE_DATE_IN_FUTURE", "effective_date may not be after the registry reference date.", "effective_date")
        for record in (loser, survivor):
            if parsed < _parse_calendar_date(record.registration_date):
                return self._err("EFFECTIVE_DATE_OUT_OF_RANGE",
                                 f"effective_date may not precede {record.registration_identifier}'s registration date {record.registration_date}.",
                                 "effective_date")
        now = self._now
        today_iso = self._today.isoformat()
        loser_prior = {
            "record_status": loser.record_status,
            "superseded_by_registration_identifier": loser.superseded_by_registration_identifier or "",
        }
        loser.superseded_by_registration_identifier = survivor.registration_identifier
        loser.supersession_effective_date = effective_date
        loser.record_status = "SUPERSEDED"
        loser.revision_number += 1
        loser.last_update_posted_date = today_iso
        loser.updated_at = now
        survivor_prior = {"supersedes_registration_identifier": survivor.supersedes_registration_identifier or ""}
        survivor.supersedes_registration_identifier = loser.registration_identifier
        survivor.revision_number += 1
        survivor.last_update_posted_date = today_iso
        survivor.updated_at = now
        self._event("SUPERSEDED", loser.registration_identifier, reason="DUPLICATE_REGISTRATION", note=note,
                    changed=["record_status", "superseded_by_registration_identifier"], prior=loser_prior)
        self._event("SUPERSEDED", survivor.registration_identifier, reason="DUPLICATE_REGISTRATION",
                    note=f"Survivor of duplicate {loser.registration_identifier}.",
                    changed=["supersedes_registration_identifier"], prior=survivor_prior)
        return {
            "registrationIdentifier": loser.registration_identifier,
            "recordStatus": loser.record_status,
            "supersededByRegistrationIdentifier": loser.superseded_by_registration_identifier,
            "supersessionEffectiveDate": loser.supersession_effective_date,
            "reasonCode": "DUPLICATE_REGISTRATION",
            "survivor": {
                "registrationIdentifier": survivor.registration_identifier,
                "recordStatus": survivor.record_status,
                "supersedesRegistrationIdentifier": survivor.supersedes_registration_identifier,
            },
            "loserRevisionNumber": loser.revision_number,
            "survivorRevisionNumber": survivor.revision_number,
            "recordedAt": now,
        }

    @tool
    def retire_registration(self, registration_identifier: str, reason_code: str, note: Optional[str] = None) -> dict:
        """Retire a registration created in error so it can never be cited as verified, keeping it readable.

        The record becomes RETIRED and frozen against every further change; its identifier is never
        reused and its protocol versions and results postings are neither consumed nor transferred.
        get_study still returns the full record and the standing read reports it unverifiable.

        Args:
            registration_identifier: The registration to retire.
            reason_code: RECORDED_IN_ERROR, WRONG_IDENTIFIER or DUPLICATE_REGISTRATION.
            note: Free-text explanation retained on the record and the event.

        Returns:
            dict: registrationIdentifier, recordStatus, retirementReasonCode, retirementDate,
            retirementNote, identifierReusable (false), revisionNumber and retiredAt.
        """
        for name, value in (("registration_identifier", registration_identifier),
                            ("reason_code", reason_code), ("note", note)):
            _, err = self._str_arg(value, name)
            if err:
                return err
        study, err = self._lookup(registration_identifier)
        if err:
            return err
        if study.record_status in ("RETIRED", "SUPERSEDED"):
            return self._err("ALREADY_TERMINAL", "The registration is already RETIRED or SUPERSEDED.", "registration_identifier")
        if reason_code not in RETIRE_REASONS:
            return self._err("INVALID_REASON_CODE", "RECORDED_IN_ERROR, WRONG_IDENTIFIER or DUPLICATE_REGISTRATION.", "reason_code")
        prior = {"record_status": study.record_status}
        now = self._now
        study.record_status = "RETIRED"
        study.retirement_reason_code = reason_code
        study.retirement_note = note
        study.retirement_date = self._today.isoformat()
        study.revision_number += 1
        study.last_update_posted_date = self._today.isoformat()
        study.updated_at = now
        self._event("RETIRED", study.registration_identifier, reason=reason_code, note=note,
                    changed=["record_status"], prior=prior)
        return {
            "registrationIdentifier": study.registration_identifier,
            "recordStatus": study.record_status,
            "retirementReasonCode": study.retirement_reason_code,
            "retirementDate": study.retirement_date,
            "retirementNote": study.retirement_note,
            "identifierReusable": False,
            "revisionNumber": study.revision_number,
            "retiredAt": now,
        }

    @tool
    def list_registration_events(
        self,
        registration_identifier: str,
        event_type: Optional[str] = None,
        from_instant: Optional[str] = None,
        to_instant: Optional[str] = None,
        page_size: Optional[int] = None,
        page_token: Optional[str] = None,
    ) -> dict:
        """Read the append-only audit trail for one registration, newest event first.

        Serves ACTIVE, SUPERSEDED and RETIRED registrations alike, so a terminal record stays
        auditable. Bounds are inclusive and compared as instants, not as text.

        Args:
            registration_identifier: Registration whose trail is read; must match a registry pattern.
            event_type: REGISTERED, PROTOCOL_VERSION_RECORDED, PROTOCOL_VERSION_CORRECTED,
                PROTOCOL_VERSION_VOIDED, RESULTS_POSTED, RESULTS_POSTING_WITHDRAWN,
                REGISTRATION_CORRECTED, OVERALL_STATUS_UPDATED, SUPERSEDED or RETIRED.
            from_instant: Inclusive lower bound as a date-time with offset, e.g.
                2026-01-01T00:00:00-06:00.
            to_instant: Inclusive upper bound as a date-time with offset.
            page_size: Rows per page, 1 to 100; defaults to 25.
            page_token: Opaque token from a previous response's nextPageToken; omit to start at the
                newest event.

        Returns:
            dict: registrationIdentifier, events (eventId, eventType, protocolVersion,
            resultsPostingId, at, actor, reasonCode, note, changedFields, priorValues) and
            nextPageToken (null on the last page).
        """
        for name, value in (("registration_identifier", registration_identifier),
                            ("event_type", event_type), ("from_instant", from_instant),
                            ("to_instant", to_instant), ("page_token", page_token)):
            _, err = self._str_arg(value, name)
            if err:
                return err
        page_size, err = self._int_arg(page_size if page_size is not None else 25, "page_size", 1, 100)
        if err:
            return err
        study, err = self._lookup(registration_identifier)
        if err:
            return err
        if event_type is not None and event_type not in EVENT_TYPES:
            return self._err("UNKNOWN_EVENT_TYPE", "Not one of the recorded event types; see the parameter description.", "event_type")
        lower = upper = None
        if from_instant is not None:
            try:
                lower = _parse_instant(from_instant)
            except ValueError:
                return self._err("INVALID_DATE", "from_instant must be a date-time with an offset.", "from_instant")
        if to_instant is not None:
            try:
                upper = _parse_instant(to_instant)
            except ValueError:
                return self._err("INVALID_DATE", "to_instant must be a date-time with an offset.", "to_instant")
        rows = [e for e in self.config.events.values()
                if e.registration_identifier == study.registration_identifier]
        if event_type is not None:
            rows = [e for e in rows if e.event_type == event_type]
        if lower is not None:
            rows = [e for e in rows if _parse_instant(e.at) >= lower]
        if upper is not None:
            rows = [e for e in rows if _parse_instant(e.at) <= upper]
        rows.sort(key=lambda e: (_parse_instant(e.at).timestamp(), e.event_id), reverse=True)
        fingerprint = self._fingerprint([study.registration_identifier, event_type, from_instant, to_instant, page_size])
        offset, err = self._page_offset(page_token, fingerprint)
        if err:
            return err
        page = rows[offset:offset + page_size]
        next_token = self._token(offset + page_size, fingerprint) if offset + page_size < len(rows) else None
        return {
            "registrationIdentifier": study.registration_identifier,
            "events": [self._event_out(e) for e in page],
            "nextPageToken": next_token,
        }

    # -- draft validation -------------------------------------------------- #
    def _validate_draft(self, draft: RegistrationDraft) -> List[str]:
        errors: List[str] = []
        today = self._today
        code = draft.registry_code
        if code is None:
            errors.append("registry_code: required; choose one of the eight registry codes.")
        elif code not in REGISTRY_CODES:
            errors.append("registry_code: not one of the eight registry codes; see get_registry_reference.")
        if draft.registration_identifier:
            parsed, error = self._parse_identifier(draft.registration_identifier)
            if error:
                errors.append(f"registration_identifier: {error['error']['message']}")
            elif code and parsed != code:
                errors.append(
                    f"registration_identifier: does not match the {code} pattern; it matches {parsed}."
                )
            elif draft.registration_identifier in self.config.studies:
                errors.append("registration_identifier: a registration with this identifier already exists.")
        if draft.registration_date is None:
            errors.append("registration_date: required as YYYY-MM-DD.")
        else:
            parsed_date = _parse_calendar_date(draft.registration_date)
            if parsed_date is None:
                errors.append("registration_date: must be a real YYYY-MM-DD calendar date.")
            elif parsed_date > today:
                errors.append("registration_date: may not be after the registry reference date.")
        if draft.registration_date_basis is None:
            errors.append("registration_date_basis: required; choose REGISTRY_REGISTRATION, FIRST_SUBMITTED or FIRST_POSTED.")
        elif draft.registration_date_basis not in REGISTRATION_DATE_BASIS:
            errors.append("registration_date_basis: not a catalogue value.")
        publishes_split = code in REGISTRY_CODES and REGISTRY_CODES[code]["publishesSubmissionAndPostingDates"] == "true"
        for field_name in ("first_submitted_date", "first_posted_date"):
            value = getattr(draft, field_name)
            if value is None:
                continue
            parsed_date = _parse_calendar_date(value)
            if parsed_date is None:
                errors.append(f"{field_name}: must be a real YYYY-MM-DD calendar date.")
            elif parsed_date > today:
                errors.append(f"{field_name}: may not be after the registry reference date.")
            elif not publishes_split:
                errors.append(
                    f"{field_name}: only recorded for a registry that publishes submission and posting dates separately."
                )
        reg_date = _parse_calendar_date(draft.registration_date) if draft.registration_date else None
        first_posted = _parse_calendar_date(draft.first_posted_date) if draft.first_posted_date else None
        if reg_date and first_posted and reg_date > first_posted:
            errors.append("registration_date: may not be later than first_posted_date.")
        if draft.start_date is not None:
            parsed_start = _parse_calendar_date(draft.start_date)
            if parsed_start is None:
                errors.append("start_date: must be a real YYYY-MM-DD calendar date.")
            elif reg_date and reg_date < parsed_start:
                errors.append("registration_date: may not precede start_date.")
        if draft.start_date is None and draft.start_date_type is not None:
            errors.append("start_date_type: requires start_date.")
        if draft.start_date is not None and draft.start_date_type not in START_DATE_TYPE:
            errors.append("start_date_type: required as ACTUAL or ANTICIPATED when start_date is given.")
        if not draft.brief_title or not draft.brief_title.strip():
            errors.append("brief_title: required.")
        if draft.study_type is None:
            errors.append("study_type: required; choose INTERVENTIONAL, OBSERVATIONAL or EXPANDED_ACCESS.")
        elif draft.study_type not in STUDY_TYPE:
            errors.append("study_type: not a catalogue value.")
        if draft.overall_status is None:
            errors.append("overall_status: required; choose an overall status catalogue value.")
        elif draft.overall_status not in OVERALL_STATUS:
            errors.append("overall_status: not a catalogue value.")
        if not draft.lead_sponsor_name or not draft.lead_sponsor_name.strip():
            errors.append("lead_sponsor_name: required.")
        if draft.lead_sponsor_class is None:
            errors.append("lead_sponsor_class: required; choose a sponsor class catalogue value.")
        elif draft.lead_sponsor_class not in SPONSOR_CLASS:
            errors.append("lead_sponsor_class: not a catalogue value.")
        for index, collab in enumerate(draft.collaborators):
            if not collab.name.strip():
                errors.append(f"collaborators[{index}].name: required.")
            if collab.cls not in SPONSOR_CLASS:
                errors.append(f"collaborators[{index}].class: not a catalogue value.")
        for index, ident in enumerate(draft.secondary_identifiers):
            if not ident.identifier.strip():
                errors.append(f"secondary_identifiers[{index}].identifier: required.")
            if not ident.type.strip():
                errors.append(f"secondary_identifiers[{index}].type: required.")
            if not ident.domain.strip():
                errors.append(f"secondary_identifiers[{index}].domain: required.")
        if draft.enrollment_count is not None and draft.enrollment_count < 0:
            errors.append("enrollment_count: must be zero or greater.")
        if draft.enrollment_type is not None and draft.enrollment_type not in ENROLLMENT_TYPE:
            errors.append("enrollment_type: not a catalogue value.")
        if draft.status_verified_date is not None:
            month = _parse_month(draft.status_verified_date)
            if month is None:
                errors.append("status_verified_date: must be a real YYYY-MM month.")
            elif month > today.strftime("%Y-%m"):
                errors.append("status_verified_date: may not be after the current month.")
        return errors


DATABASE_SCHEMA = [
    Collaborator,
    SecondaryIdentifier,
    ProtocolDocument,
    ProtocolVersion,
    ResultsPosting,
    RegistrationEvent,
    StudyRegistration,
    RegistrationDraft,
    DraftDiscard,
    MainModel,
]


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants the host cannot check: identifier schemes, links and supersession."""
    try:
        state = MainModel(**(after or {}))
    except Exception as exc:  # noqa: BLE001 - surfaced as an authoring error
        raise ValueError(f"The authored state does not load: {exc}") from exc

    for key, study in state.studies.items():
        if key != study.registration_identifier:
            raise ValueError(
                f"studies[{key}]: the key must equal registration_identifier "
                f"'{study.registration_identifier}'."
            )
        row = REGISTRY_CODES.get(study.registry_code)
        if row is None:
            raise ValueError(
                f"studies[{key}].registry_code: '{study.registry_code}' is not one of the eight registry codes."
            )
        if not re.fullmatch(row["pattern"], study.registration_identifier):
            raise ValueError(
                f"studies[{key}].registration_identifier: '{study.registration_identifier}' does not match "
                f"the {study.registry_code} pattern {row['pattern']}."
            )
        if study.record_status not in RECORD_STATUS:
            raise ValueError(f"studies[{key}].record_status: '{study.record_status}' is not a catalogue value.")
        survivor = study.superseded_by_registration_identifier
        if survivor is not None:
            target = state.studies.get(survivor)
            if target is None:
                raise ValueError(
                    f"studies[{key}].superseded_by_registration_identifier: '{survivor}' has no registration; "
                    f"accepted values are identifiers present in studies."
                )
            if survivor == key:
                raise ValueError(f"studies[{key}].superseded_by_registration_identifier: a registration cannot supersede itself.")

    for key, version in state.protocol_versions.items():
        if key != version.protocol_version_id:
            raise ValueError(
                f"protocol_versions[{key}]: the key must equal protocol_version_id '{version.protocol_version_id}'."
            )
        if version.registration_identifier not in state.studies:
            raise ValueError(
                f"protocol_versions[{key}].registration_identifier: '{version.registration_identifier}' has no registration."
            )
    for reg in state.studies:
        live = [v for v in state.protocol_versions.values()
                if v.registration_identifier == reg and v.status != "VOIDED"]
        current = [v for v in live if v.status == "CURRENT"]
        if len(current) != 1:
            raise ValueError(
                f"protocol_versions: registration {reg} must have exactly one CURRENT version, found {len(current)}."
            )

    for key, posting in state.results_postings.items():
        if key != posting.results_posting_id:
            raise ValueError(
                f"results_postings[{key}]: the key must equal results_posting_id '{posting.results_posting_id}'."
            )
        if posting.registration_identifier not in state.studies:
            raise ValueError(
                f"results_postings[{key}].registration_identifier: '{posting.registration_identifier}' has no registration."
            )
        if posting.posting_type not in POSTING_TYPE:
            raise ValueError(f"results_postings[{key}].posting_type: '{posting.posting_type}' is not a catalogue value.")
        unknown = [c for c in posting.posting_content if c not in RESULTS_CONTENT_CODES]
        if unknown:
            raise ValueError(f"results_postings[{key}].posting_content: unknown code(s) {unknown}.")
    for reg, study in state.studies.items():
        live = [p for p in state.results_postings.values()
                if p.registration_identifier == reg and p.withdrawn_at is None]
        if study.has_results != bool(live):
            raise ValueError(
                f"studies[{reg}].has_results: must be {bool(live)} for the non-withdrawn postings present."
            )
        current = [p for p in live if p.is_current]
        if len(current) > 1:
            raise ValueError(f"results_postings: registration {reg} has more than one current posting.")

    for key, event in state.events.items():
        if key != event.event_id:
            raise ValueError(f"events[{key}]: the key must equal event_id '{event.event_id}'.")
        if event.event_type not in EVENT_TYPES:
            raise ValueError(f"events[{key}].event_type: '{event.event_type}' is not a recorded event type.")


TOOL_CLASS = StudyRegistry
