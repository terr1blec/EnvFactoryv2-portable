"""BriefReview: independent consistency-review desk for grievance ARB-2026-014.

Penrose Arbitration Services, 400 Byrd Street, Richmond, Virginia, USA.  This
member holds the brief revisions delivered by BriefDigest, the pinned upstream
pictures (testimony, exhibits, hearings) received from the peer members, and the
sealed, immutable consistency-check runs it produces.  It writes no peer record.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # America/New_York; EDT (UTC-4) throughout the opening window.
    from zoneinfo import ZoneInfo

    _EASTERN = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover - fallback keeps civil-date maths working
    _EASTERN = timezone(timedelta(hours=-4), "EDT")

DateTimeStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]
DateStr = Annotated[str, Field(json_schema_extra={"format": "date"})]

CASE_KEY = "ARB-2026-014"
CAP_CODE_POINTS = 3000
OPENING_BRIEF_CODE_POINTS = 2884
OPENING_INSTANT = "2026-07-20T14:00:00Z"
RULES_VERSION = "2026-07-r1"
CORE_WINDOW_FROM = "2026-05-28"
CORE_WINDOW_TO = "2026-06-30"
FILING_WINDOW_FROM = "2026-07-13"
FILING_WINDOW_TO = "2026-07-20"
H2_START_UTC = "2026-07-22T13:30:00Z"
WITNESS_KEYS = ("W-01", "W-02", "W-03", "W-04", "W-05")
EXHIBIT_KEYS = tuple("E-%02d" % n for n in range(1, 13))
HEARING_KEYS = ("H-1", "H-2")
TOPIC_CODES = ("SAFETY", "DISCIPLINE", "POLICY", "RECORDING")
SOURCES = ("TESTIMONY", "EXHIBITS", "HEARINGS")
_SOURCE_PREFIX = {"TESTIMONY": "SNAP-T", "EXHIBITS": "SNAP-E", "HEARINGS": "SNAP-H"}

TIMELINE_ANCHORS = (
    {"anchor_id": "A-14:05", "anchor_local_date": "2026-05-28", "anchor_local_time": "14:05",
     "event_label": "shift handover", "supporting_exhibit_key": "E-12"},
    {"anchor_id": "A-14:12", "anchor_local_date": "2026-05-28", "anchor_local_time": "14:12",
     "event_label": "yard movement", "supporting_exhibit_key": "E-01"},
    {"anchor_id": "A-14:20", "anchor_local_date": "2026-05-28", "anchor_local_time": "14:20",
     "event_label": "supervisor contact", "supporting_exhibit_key": "E-05"},
    {"anchor_id": "A-14:35", "anchor_local_date": "2026-05-28", "anchor_local_time": "14:35",
     "event_label": "work stop", "supporting_exhibit_key": "E-06"},
)

TopicCode = Literal["SAFETY", "DISCIPLINE", "POLICY", "RECORDING"]
WitnessStatus = Literal["CORRECTED", "REVOKED", "UNCHANGED"]
FindingCode = Literal[
    "REVOKED_FACT_PRESENT", "STALE_FACT", "UNCITED_EXHIBIT", "DATE_CONFLICT",
    "CAPACITY_EXCEEDED", "HEARING_NOT_CALENDARED", "REVISION_NOT_CURRENT",
    "CAPACITY_READBACK_MISMATCH",
]
FindingKind = Literal[
    "CITED_WITNESS_WITHDRAWN", "CITED_WITNESS_NO_EFFECTIVE_ENTRY",
    "EFFECTIVE_DATE_MISMATCH", "STATUS_LABEL_MISMATCH", "SUPERSEDED_WORDING",
    "NO_EXHIBIT_CITED", "EXHIBIT_UNKNOWN", "EXHIBIT_NOT_ACTIVE", "ANCHOR_MISSING",
    "ANCHOR_MISMATCH", "HEARING_DATE_MISMATCH", "EXHIBIT_DATE_MISMATCH",
    "FILING_REFERENCE_MISMATCH", "CAPACITY_EXCEEDED", "HEARING_NOT_CALENDARED",
    "REVISION_NOT_CURRENT", "DECLARED_CAPACITY_MISMATCH",
]

FactInput = Dict[str, Union[str, List[str]]]
RecordValue = Union[str, int, float, bool, None, List[str], List[FactInput]]
RecordInput = Dict[str, RecordValue]


# --------------------------------------------------------------------------- #
# instant / digest helpers
# --------------------------------------------------------------------------- #
def _parse_instant(value: str, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("%s must be a non-empty RFC 3339 instant string" % field)
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise ValueError("%s must be an RFC 3339 instant such as 2026-07-20T14:00:00Z" % field)
    if parsed.tzinfo is None:
        raise ValueError("%s must carry a timezone offset, for example 2026-07-20T14:00:00Z" % field)
    return parsed.astimezone(timezone.utc)


def _canon(value: str) -> str:
    return _parse_instant(value, "instant").isoformat().replace("+00:00", "Z")


def _civil_date(instant: str) -> str:
    return _parse_instant(instant, "instant").astimezone(_EASTERN).date().isoformat()


def _local_hhmm(instant: str) -> str:
    return _parse_instant(instant, "instant").astimezone(_EASTERN).strftime("%H:%M")


def _utc_hhmm(instant: str) -> str:
    return _parse_instant(instant, "instant").astimezone(timezone.utc).strftime("%H:%M")


def _exact_date(value: str, field: str) -> str:
    if not isinstance(value, str):
        raise ValueError("%s must be a calendar date string in YYYY-MM-DD form" % field)
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        raise ValueError("%s must be a calendar date in YYYY-MM-DD form, e.g. 2026-05-28" % field)
    if parsed.isoformat() != value:
        raise ValueError("%s must be a calendar date in YYYY-MM-DD form, e.g. 2026-05-28" % field)
    return value


def _sha256_hex(data: bytes) -> str:
    """Lowercase SHA-256 hex string over the exact bytes handed in."""
    return hashlib.sha256(data).digest().hex()


def _digest_text(text: str) -> str:
    return _sha256_hex(text.encode("utf-8"))


def _digest_records(rows: List[dict]) -> str:
    payload = json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return _sha256_hex(payload.encode("utf-8"))


def _refusal(code: str, message: str, field: Optional[str] = None) -> dict:
    error = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"success": False, "error": error}


def _code_points(text: str) -> int:
    return len(text)


# --------------------------------------------------------------------------- #
# state models
# --------------------------------------------------------------------------- #
class ReviewCase(BaseModel):
    case_key: str = CASE_KEY
    provider: str = "Penrose Arbitration Services"
    venue: str = "400 Byrd Street, Richmond, Virginia, USA"
    respondent: str = "Tidewater Transit Authority"
    grievant: str = "Tessa Marlowe, track-equipment operator, Hollis Yard"
    filing_party: str = "Local 218"
    cap_code_points: int = CAP_CODE_POINTS
    core_window_from: str = CORE_WINDOW_FROM
    core_window_to: str = CORE_WINDOW_TO
    filing_window_from: str = FILING_WINDOW_FROM
    filing_window_to: str = FILING_WINDOW_TO
    business_timezone: str = "America/New_York"
    utc_offset_at_opening: str = "-04:00"
    evidentiary_hearing_key: str = "H-2"
    evidentiary_hearing_start_utc: str = H2_START_UTC


class BriefArtifact(BaseModel):
    artifact_id: str
    case_key: str = CASE_KEY
    revision_number: int
    delivery_sequence: int
    text: str
    code_points: int
    remaining_code_points: int
    digest: str
    accepted_at: str
    received_at: str
    delivered_by: str
    declared_used_code_points: int
    declared_remaining_code_points: int
    intake_state: Literal["ACCEPTED", "OVER_CAP_UNACCEPTED"] = "ACCEPTED"
    is_current: bool = False
    redelivery_reason: Optional[str] = None
    supersedes_artifact_id: Optional[str] = None


class TestimonyEntry(BaseModel):
    witness_key: Literal["W-01", "W-02", "W-03", "W-04", "W-05"]
    witness_label: str
    entry_id: str
    statement_date: str
    effective_at: str
    status_label: WitnessStatus
    text: str
    topic_codes: List[TopicCode] = Field(default_factory=list)
    filing_reference: Optional[str] = None
    supersedes_entry_id: Optional[str] = None
    withdrawn_at: Optional[str] = None
    is_effective: bool = False


class ExhibitFact(BaseModel):
    fact_id: str
    statement: str
    related_witness_keys: List[str] = Field(default_factory=list)


class ExhibitRecord(BaseModel):
    exhibit_key: str
    title: str
    exhibit_date: str
    filed_date: str
    filing_reference: Optional[str] = None
    topic_codes: List[TopicCode] = Field(default_factory=list)
    status: Literal["ACTIVE", "WITHDRAWN"] = "ACTIVE"
    anchor_local_date: Optional[str] = None
    anchor_local_time: Optional[str] = None
    supported_facts: List[ExhibitFact] = Field(default_factory=list)
    revision_number: int = 1


class HearingRecord(BaseModel):
    hearing_key: Literal["H-1", "H-2"]
    hearing_type: str
    status: Literal["HELD", "SCHEDULED", "CONTINUED"]
    scheduled_start_utc: str
    scheduled_start_local: str


class DocketRecord(BaseModel):
    filing_reference: str
    event_date: str
    event_type: str
    filing_party: str
    filers: List[str] = Field(default_factory=list)
    subject_refs: List[str] = Field(default_factory=list)
    recorded_at: str
    record_status: Literal["ACTIVE", "CORRECTED"] = "ACTIVE"


class SourceSnapshot(BaseModel):
    snapshot_id: str
    case_key: str = CASE_KEY
    source: Literal["TESTIMONY", "EXHIBITS", "HEARINGS"]
    as_of: str
    received_at: str
    digest: str
    sequence: int
    supersedes_snapshot_id: Optional[str] = None
    testimony: List[TestimonyEntry] = Field(default_factory=list)
    exhibits: List[ExhibitRecord] = Field(default_factory=list)
    hearings: List[HearingRecord] = Field(default_factory=list)
    docket: List[DocketRecord] = Field(default_factory=list)


class Finding(BaseModel):
    finding_id: str = ""
    code: FindingCode
    severity: Literal["BLOCKING", "ADVISORY"]
    kind: FindingKind
    subject_ref: str
    sentence_index: Optional[int] = None
    brief_excerpt: Optional[str] = None
    source_member: Literal["BriefWitnesses", "BriefTags", "BriefHearings", "BriefDigest"]
    source_reference: str
    expected: str
    observed: str
    recovery_hint: str


class CheckRun(BaseModel):
    run_id: str
    case_key: str = CASE_KEY
    revision_number: int
    artifact_digest: str
    as_of: str
    sealed_at: str
    rules_version: str = RULES_VERSION
    verdict: Literal["READY_FOR_HEARING", "NOT_READY_FOR_HEARING"]
    testimony_snapshot_id: str
    testimony_digest: str
    exhibit_snapshot_id: str
    exhibit_digest: str
    hearing_snapshot_id: str
    hearing_digest: str
    used_code_points: int
    remaining_code_points: int
    cap_code_points: int
    finding_count: int
    blocking_count: int
    findings: List[Finding] = Field(default_factory=list)
    note: Optional[str] = None
    status: Literal["SEALED"] = "SEALED"
    replay_key: str = ""


# --------------------------------------------------------------------------- #
# opening fixtures
# --------------------------------------------------------------------------- #
_OPENING_BRIEF_TEXT = ('Brief  for grievance ARB-2026-014: Tessa Marlowe, track-equipment operator at Hollis Yard, '
 'against Tidewater Transit Authority, filed by Local 218. The grievance challenges the discipline '
 'issued on 2026-06-03 for the yard movement of  2026-05-28. Case manager: Noor Haddad, Penrose '
 'Arbitration Services, 400 Byrd Street, Richmond, Virginia.\n'
 '\n'
 'Critical timeline for 2026-05-28. At 14:05 the shift handover at Hollis Yard took place and '
 'Marlowe (W-01) received the  yard radio and the movement authority from the outgoing operator. '
 'At 14:12 Marlowe moved locomotive set 214 from track 6 to track 9 under hand signals from the '
 'yard crew. At  14:20 yard supervisor Renata Silvestri (W-03) contacted Marlowe by radio about '
 'the movement. At 14:35 the yard stopped work after the movement was reported to the dispatcher. '
 'These four anchors are  the spine of this brief.\n'
 '\n'
 'Witness testimony. W-01 (Tessa Marlowe) places the movement instruction at the 14:05 handover. '
 'W-02 (Darnell Pike), the yard dispatcher, reports that the handover and the 14:12 movement call  '
 'were logged on channel two. W-03 (Renata Silvestri), in her statement of 2026-06-10, describes a '
 'steady amber signal at 14:12 and contact with the operator at 14:20. W-04 (Bev Osei, contract  '
 'cleaner) states that the backup alarm on unit 214 was sounding as it reversed at about 14:12. '
 "Her statement is cited as corroboration of the operator's account of the start time.\n"
 '\n'
 'Exhibits  cited. E-02, Notice of discipline to T. Marlowe (2026-06-03, DISCIPLINE). E-04, Yard '
 'operating rule on movement clearance (2026-05-15, POLICY). E-07, Dispatcher shift roster '
 '(2026-05-28, RECORDING). E-09, Yard bulletin 2026-04 on radio  check-in (2026-04-02, POLICY, '
 'SAFETY). The rule and bulletin are background authorities predating the core window.\n'
 '\n'
 'Procedural background. Local 218 contests the discipline. The arbitration docket opened on '
 '2026-06-05. The preliminary hearing H-1  was held on 2026-07-08 at 10:00 EDT before arbitrator '
 'D. Okonkwo. The evidentiary hearing H-2 is calendared for 2026-07-22 at 09:30 EDT. The core '
 'window runs from 2026-05-28 through 2026-06-30 and the  filing window runs from 2026-07-13 '
 'through 2026-07-20.\n'
 '\n'
 'Administrative notes. The clerk confirmed that the hearing room, the interpreter request and the '
 'transcript order for H-2 are in place. Filing fee and transcript  deposit receipts are held in '
 'the case index and are informational only. Copies of each docket entry are distributed to the '
 'parties and to the arbitrator, and no party has objected  to the composition of the panel. The '
 "clerk's scheduling notes and the transcript correspondence are kept in the case index and add no "
 'fact beyond the anchors above. Fee and cost  figures for this matter are informational only and '
 'are stated in United States dollars. Any further filing is entered by the clerk on the docket '
 'before it is folded into this brief.')
_OPENING_BRIEF_USED = _code_points(_OPENING_BRIEF_TEXT)

def _seed_exhibits() -> List[ExhibitRecord]:
    rows = [{'anchor_local_date': '2026-05-28',
      'anchor_local_time': '14:12',
      'exhibit_date': '2026-05-28',
      'exhibit_key': 'E-01',
      'filed_date': '2026-07-06',
      'filing_reference': None,
      'status': 'ACTIVE',
      'supported_facts': [{'fact_id': 'F-01',
                           'statement': 'Incident report records the track-equipment movement beginning at 14:12.',
                           'anchor_local_date': '2026-05-28',
                           'anchor_local_time': '14:12',
                           'related_witness_keys': ['W-02']}],
      'title': 'Yard movement incident report',
      'topic_codes': ['SAFETY', 'DISCIPLINE']},
     {'anchor_local_date': None,
      'anchor_local_time': None,
      'exhibit_date': '2026-06-03',
      'exhibit_key': 'E-02',
      'filed_date': '2026-07-06',
      'filing_reference': None,
      'status': 'ACTIVE',
      'supported_facts': [{'fact_id': 'F-01',
                           'statement': 'Notice records discipline issued to T. Marlowe on 2026-06-03.',
                           'anchor_local_date': '2026-06-03',
                           'anchor_local_time': None,
                           'related_witness_keys': ['W-01']}],
      'title': 'Notice of discipline to T. Marlowe',
      'topic_codes': ['DISCIPLINE']},
     {'anchor_local_date': '2026-06-10',
      'anchor_local_time': None,
      'exhibit_date': '2026-06-10',
      'exhibit_key': 'E-03',
      'filed_date': '2026-07-06',
      'filing_reference': None,
      'status': 'ACTIVE',
      'supported_facts': [{'fact_id': 'F-01',
                           'statement': 'Grievance filing contests the 2026-06-03 discipline of T. Marlowe.',
                           'anchor_local_date': '2026-06-10',
                           'anchor_local_time': None,
                           'related_witness_keys': ['W-01']}],
      'title': 'Local 218 grievance filing',
      'topic_codes': ['DISCIPLINE']},
     {'anchor_local_date': None,
      'anchor_local_time': None,
      'exhibit_date': '2026-05-15',
      'exhibit_key': 'E-04',
      'filed_date': '2026-07-06',
      'filing_reference': None,
      'status': 'ACTIVE',
      'supported_facts': [{'fact_id': 'F-01',
                           'statement': 'Rule requires dispatcher clearance before any track-equipment movement.',
                           'anchor_local_date': None,
                           'anchor_local_time': None,
                           'related_witness_keys': []}],
      'title': 'Yard operating rule on movement clearance',
      'topic_codes': ['POLICY']},
     {'anchor_local_date': '2026-05-28',
      'anchor_local_time': '14:20',
      'exhibit_date': '2026-05-28',
      'exhibit_key': 'E-05',
      'filed_date': '2026-07-13',
      'filing_reference': None,
      'status': 'ACTIVE',
      'supported_facts': [{'fact_id': 'F-01',
                           'statement': 'Radio log records supervisor contact at 14:20 on 2026-05-28.',
                           'anchor_local_date': '2026-05-28',
                           'anchor_local_time': '14:20',
                           'related_witness_keys': ['W-03']}],
      'title': 'Hollis Yard radio log',
      'topic_codes': ['SAFETY']},
     {'anchor_local_date': '2026-05-28',
      'anchor_local_time': '14:35',
      'exhibit_date': '2026-05-28',
      'exhibit_key': 'E-06',
      'filed_date': '2026-07-13',
      'filing_reference': None,
      'status': 'ACTIVE',
      'supported_facts': [{'fact_id': 'F-01',
                           'statement': 'Work-stop authorization records work stopped at 14:35 pending review.',
                           'anchor_local_date': '2026-05-28',
                           'anchor_local_time': '14:35',
                           'related_witness_keys': ['W-01']}],
      'title': 'Work-stop authorization',
      'topic_codes': ['SAFETY', 'POLICY']},
     {'anchor_local_date': None,
      'anchor_local_time': None,
      'exhibit_date': '2026-05-28',
      'exhibit_key': 'E-07',
      'filed_date': '2026-07-14',
      'filing_reference': None,
      'status': 'ACTIVE',
      'supported_facts': [{'fact_id': 'F-01',
                           'statement': 'Roster shows the Hollis Yard dispatcher on duty for the 14:00-22:00 shift '
                                        'on 2026-05-28.',
                           'anchor_local_date': '2026-05-28',
                           'anchor_local_time': None,
                           'related_witness_keys': ['W-02']}],
      'title': 'Dispatcher shift roster',
      'topic_codes': ['RECORDING']},
     {'anchor_local_date': '2026-02-11',
      'anchor_local_time': None,
      'exhibit_date': '2026-02-11',
      'exhibit_key': 'E-08',
      'filed_date': '2026-07-06',
      'filing_reference': None,
      'status': 'ACTIVE',
      'supported_facts': [{'fact_id': 'F-01',
                           'statement': 'Certification record shows T. Marlowe certified on track equipment for '
                                        '2026.',
                           'anchor_local_date': '2026-02-11',
                           'anchor_local_time': None,
                           'related_witness_keys': ['W-01']}],
      'title': 'Track-equipment certification record',
      'topic_codes': ['POLICY']},
     {'anchor_local_date': None,
      'anchor_local_time': None,
      'exhibit_date': '2026-04-02',
      'exhibit_key': 'E-09',
      'filed_date': '2026-07-07',
      'filing_reference': None,
      'status': 'ACTIVE',
      'supported_facts': [{'fact_id': 'F-01',
                           'statement': 'Yard bulletin requires radio check-in on entering the yard.',
                           'anchor_local_date': None,
                           'anchor_local_time': None,
                           'related_witness_keys': []}],
      'title': 'Yard bulletin 2026-04 on radio check-in',
      'topic_codes': ['POLICY', 'SAFETY']},
     {'anchor_local_date': '2026-05-28',
      'anchor_local_time': '13:58',
      'exhibit_date': '2026-05-28',
      'exhibit_key': 'E-10',
      'filed_date': '2026-07-14',
      'filing_reference': None,
      'status': 'ACTIVE',
      'supported_facts': [{'fact_id': 'F-01',
                           'statement': 'Timekeeping extract records T. Marlowe clocked in at 13:58 on 2026-05-28.',
                           'anchor_local_date': '2026-05-28',
                           'anchor_local_time': '13:58',
                           'related_witness_keys': ['W-01']}],
      'title': 'Timekeeping extract, Hollis Yard',
      'topic_codes': ['RECORDING']},
     {'anchor_local_date': '2026-05-28',
      'anchor_local_time': None,
      'exhibit_date': '2026-05-28',
      'exhibit_key': 'E-11',
      'filed_date': '2026-07-14',
      'filing_reference': None,
      'status': 'ACTIVE',
      'supported_facts': [{'fact_id': 'F-01',
                           'statement': 'Audio capture holds yard radio channel 2 traffic between 14:00 and 14:40 '
                                        'on 2026-05-28.',
                           'anchor_local_date': '2026-05-28',
                           'anchor_local_time': None,
                           'related_witness_keys': ['W-02', 'W-03']}],
      'title': 'Audio capture of yard radio channel 2',
      'topic_codes': ['RECORDING', 'SAFETY']},
     {'anchor_local_date': '2026-05-28',
      'anchor_local_time': '14:05',
      'exhibit_date': '2026-05-28',
      'exhibit_key': 'E-12',
      'filed_date': '2026-07-17',
      'filing_reference': 'DKT-0008',
      'status': 'ACTIVE',
      'supported_facts': [{'fact_id': 'F-01',
                           'statement': 'Yard log records the shift-handover entry at 14:05.',
                           'anchor_local_date': '2026-05-28',
                           'anchor_local_time': '14:05',
                           'related_witness_keys': ['W-01']}],
      'title': 'Yard-log extract, Hollis Yard, 2026-05-28 14:05',
      'topic_codes': ['SAFETY', 'RECORDING']}]
    return [ExhibitRecord(**row) for row in rows]


def _seed_testimony() -> List[TestimonyEntry]:
    rows = [{'effective_at': '2026-07-08T17:00:00Z',
      'entry_id': 'WSE-0001',
      'filing_reference': None,
      'is_effective': True,
      'statement_date': '2026-07-08',
      'status_label': 'UNCHANGED',
      'supersedes_entry_id': None,
      'text': 'At the 14:05 handover on 28 May the dispatcher gave me the movement instruction; I moved unit 214 '
              'at 14:12, the supervisor reached me at 14:20, and I stopped work at 14:35.',
      'topic_codes': ['SAFETY', 'DISCIPLINE'],
      'witness_key': 'W-01',
      'witness_label': 'Tessa Marlowe, track-equipment operator, Hollis Yard',
      'withdrawn_at': None},
     {'effective_at': '2026-07-08T17:30:00Z',
      'entry_id': 'WSE-0002',
      'filing_reference': None,
      'is_effective': True,
      'statement_date': '2026-07-08',
      'status_label': 'UNCHANGED',
      'supersedes_entry_id': None,
      'text': 'The 14:05 handover is logged on channel two and the 14:12 movement of unit 214 was called on the '
              'same channel before the supervisor came up at 14:20.',
      'topic_codes': ['SAFETY', 'RECORDING'],
      'witness_key': 'W-02',
      'witness_label': 'Darnell Pike, yard dispatcher',
      'withdrawn_at': None},
     {'effective_at': '2026-07-17T18:30:00Z',
      'entry_id': 'WSE-0004',
      'filing_reference': 'DKT-0006',
      'is_effective': True,
      'statement_date': '2026-07-17',
      'status_label': 'CORRECTED',
      'supersedes_entry_id': 'WSE-0003',
      'text': 'I re-read the 28 May yard log before filing: the yard-throat signal was showing a steady amber '
              'aspect, not a flashing one, as unit 214 began the movement at 14:12.',
      'topic_codes': ['SAFETY', 'POLICY'],
      'witness_key': 'W-03',
      'witness_label': 'Renata Silvestri, yard supervisor',
      'withdrawn_at': None},
     {'effective_at': '2026-06-24T20:00:00Z',
      'entry_id': 'WSE-0005',
      'filing_reference': 'DKT-0007',
      'is_effective': True,
      'statement_date': '2026-06-24',
      'status_label': 'REVOKED',
      'supersedes_entry_id': None,
      'text': 'Statement withdrawn on 2026-07-17 and out of active use for the witness; the wording is retained '
              "only in the witness coordinator's amendment history and is not quoted downstream.",
      'topic_codes': ['SAFETY', 'RECORDING'],
      'witness_key': 'W-04',
      'witness_label': 'Bev Osei, contract cleaner',
      'withdrawn_at': '2026-07-17T21:15:00Z'},
     {'effective_at': '2026-07-15T16:00:00Z',
      'entry_id': 'WSE-0006',
      'filing_reference': None,
      'is_effective': True,
      'statement_date': '2026-07-15',
      'status_label': 'UNCHANGED',
      'supersedes_entry_id': None,
      'text': 'The yard-throat lamp head was serviced on 30 May and nothing was reported on it during the week of '
              '28 May.',
      'topic_codes': ['SAFETY', 'RECORDING'],
      'witness_key': 'W-05',
      'witness_label': 'Priya Raman, signal maintainer',
      'withdrawn_at': None}]
    return [TestimonyEntry(**row) for row in rows]


def _seed_hearings() -> List[HearingRecord]:
    rows = [{'hearing_key': 'H-1',
      'hearing_type': 'PRELIMINARY',
      'status': 'HELD',
      'scheduled_start_utc': '2026-07-08T14:00:00Z',
      'scheduled_start_local': '2026-07-08 10:00 EDT',
      'held_on': '2026-07-08',
      'location': 'Hearing Room 1, 400 Byrd Street, Richmond, VA',
      'presiding_arbitrator': 'Arbitrator D. Okonkwo',
      'original_start_utc': '2026-07-08T14:00:00Z',
      'disposition_filing_reference': 'DKT-0003'},
     {'hearing_key': 'H-2',
      'hearing_type': 'EVIDENTIARY',
      'status': 'SCHEDULED',
      'scheduled_start_utc': '2026-07-22T13:30:00Z',
      'scheduled_start_local': '2026-07-22 09:30 EDT',
      'held_on': None,
      'location': 'Hearing Room 2, 400 Byrd Street, Richmond, VA',
      'presiding_arbitrator': 'Arbitrator D. Okonkwo',
      'original_start_utc': '2026-07-22T13:30:00Z',
      'disposition_filing_reference': None}]
    return [HearingRecord(**row) for row in rows]


def _seed_docket() -> List[DocketRecord]:
    rows = [{'filing_reference': 'DKT-0001',
      'event_type': 'CASE_DOCKETED',
      'event_date': '2026-06-05',
      'recorded_at': '2026-06-05T14:20:00Z',
      'late_lodged': False,
      'filing_party': 'LOCAL_218',
      'filers': ['P. Okonjo, counsel for Local 218'],
      'document_title': 'Grievance ARB-2026-014 docketed, Local 218 v. Tidewater Transit Authority',
      'subject_refs': [],
      'record_status': 'ACTIVE',
      'superseded_by': None},
     {'filing_reference': 'DKT-0002',
      'event_type': 'HEARING_SCHEDULED',
      'event_date': '2026-06-26',
      'recorded_at': '2026-06-26T18:10:00Z',
      'late_lodged': False,
      'filing_party': 'TRIBUNAL',
      'filers': ['hearing clerk, Penrose Arbitration Services'],
      'document_title': 'Notice of preliminary hearing H-1',
      'subject_refs': ['H-1'],
      'record_status': 'ACTIVE',
      'superseded_by': None},
     {'filing_reference': 'DKT-0003',
      'event_type': 'HEARING_RULING',
      'event_date': '2026-07-08',
      'recorded_at': '2026-07-08T19:45:00Z',
      'late_lodged': False,
      'filing_party': 'TRIBUNAL',
      'filers': ['Arbitrator D. Okonkwo'],
      'document_title': 'Preliminary order, hearing H-1',
      'subject_refs': ['H-1'],
      'record_status': 'ACTIVE',
      'superseded_by': None},
     {'filing_reference': 'DKT-0004',
      'event_type': 'HEARING_SCHEDULED',
      'event_date': '2026-07-09',
      'recorded_at': '2026-07-09T13:05:00Z',
      'late_lodged': False,
      'filing_party': 'TRIBUNAL',
      'filers': ['hearing clerk, Penrose Arbitration Services'],
      'document_title': 'Notice of evidentiary hearing H-2',
      'subject_refs': ['H-2'],
      'record_status': 'ACTIVE',
      'superseded_by': None},
     {'filing_reference': 'DKT-0005',
      'event_type': 'NOTICE',
      'event_date': '2026-07-13',
      'recorded_at': '2026-07-13T15:30:00Z',
      'late_lodged': False,
      'filing_party': 'AUTHORITY',
      'filers': ['D. Whitfield, counsel for Tidewater Transit Authority'],
      'document_title': 'Notice confirming the exhibition and filing window',
      'subject_refs': [],
      'record_status': 'ACTIVE',
      'superseded_by': None},
     {'filing_reference': 'DKT-0006',
      'event_type': 'WITNESS_AMENDMENT',
      'event_date': '2026-07-17',
      'recorded_at': '2026-07-17T15:42:00Z',
      'late_lodged': False,
      'filing_party': 'AUTHORITY',
      'filers': ['D. Whitfield, counsel for Tidewater Transit Authority'],
      'document_title': 'Corrected statement of Renata Silvestri (W-03)',
      'subject_refs': ['W-03'],
      'record_status': 'ACTIVE',
      'superseded_by': None},
     {'filing_reference': 'DKT-0007',
      'event_type': 'WITNESS_WITHDRAWAL',
      'event_date': '2026-07-17',
      'recorded_at': '2026-07-17T19:05:00Z',
      'late_lodged': False,
      'filing_party': 'AUTHORITY',
      'filers': ['D. Whitfield, counsel for Tidewater Transit Authority'],
      'document_title': 'Notice of withdrawal of statement of Bev Osei (W-04)',
      'subject_refs': ['W-04'],
      'record_status': 'ACTIVE',
      'superseded_by': None},
     {'filing_reference': 'DKT-0008',
      'event_type': 'EXHIBIT_FILED',
      'event_date': '2026-07-17',
      'recorded_at': '2026-07-17T20:20:00Z',
      'late_lodged': False,
      'filing_party': 'JOINT',
      'filers': ['D. Whitfield, counsel for Tidewater Transit Authority', 'P. Okonjo, counsel for Local 218'],
      'document_title': 'Yard-log extract, 2026-05-28 14:05',
      'subject_refs': ['E-12'],
      'record_status': 'ACTIVE',
      'superseded_by': None}]
    return [DocketRecord(**row) for row in rows]


def _seed_snapshots() -> Dict[str, SourceSnapshot]:
    testimony = SourceSnapshot(
        snapshot_id="SNAP-T-0001", source="TESTIMONY", as_of=OPENING_INSTANT,
        received_at=OPENING_INSTANT, sequence=1, testimony=_seed_testimony(),
        digest=_digest_records([e.model_dump() for e in _seed_testimony()]))
    exhibits = SourceSnapshot(
        snapshot_id="SNAP-E-0001", source="EXHIBITS", as_of=OPENING_INSTANT,
        received_at=OPENING_INSTANT, sequence=1, exhibits=_seed_exhibits(),
        digest=_digest_records([x.model_dump() for x in _seed_exhibits()]))
    hearings = SourceSnapshot(
        snapshot_id="SNAP-H-0001", source="HEARINGS", as_of=OPENING_INSTANT,
        received_at=OPENING_INSTANT, sequence=1, hearings=_seed_hearings(), docket=_seed_docket(),
        digest=_digest_records([h.model_dump() for h in _seed_hearings()]
                               + [d.model_dump() for d in _seed_docket()]))
    return {s.snapshot_id: s for s in (testimony, exhibits, hearings)}


def _seed_artifacts() -> Dict[str, BriefArtifact]:
    artifact = BriefArtifact(
        artifact_id="ART-0001", revision_number=1, delivery_sequence=1, text=_OPENING_BRIEF_TEXT,
        code_points=_OPENING_BRIEF_USED,
        remaining_code_points=max(0, CAP_CODE_POINTS - _OPENING_BRIEF_USED),
        digest=_digest_text(_OPENING_BRIEF_TEXT), accepted_at="2026-07-16T19:40:00Z",
        received_at=OPENING_INSTANT, delivered_by="Noor Haddad, case manager",
        declared_used_code_points=_OPENING_BRIEF_USED,
        declared_remaining_code_points=max(0, CAP_CODE_POINTS - _OPENING_BRIEF_USED),
        intake_state="ACCEPTED", is_current=True)
    return {artifact.artifact_id: artifact}


def _seed_runs() -> Dict[str, CheckRun]:
    # No review has been conducted on the opening brief yet.
    return {}


class MainModel(BaseModel):
    current_time: str = OPENING_INSTANT
    case: ReviewCase = Field(default_factory=ReviewCase)
    artifact_seq: int = 1
    snapshot_sequence: int = 1
    run_seq: int = 1
    testimony_snapshot_seq: int = 1
    exhibit_snapshot_seq: int = 1
    hearing_snapshot_seq: int = 1
    artifacts: Dict[str, BriefArtifact] = Field(default_factory=_seed_artifacts)
    snapshots: Dict[str, SourceSnapshot] = Field(default_factory=_seed_snapshots)
    runs: Dict[str, CheckRun] = Field(default_factory=_seed_runs)


AUTHORING_POLICY = {
    "seed": ["/artifacts", "/snapshots", "/runs"],
    "advance": ["/snapshots"],
    "protected": ["/case", "/runs/*/run_id", "/runs/*/sealed_at", "/runs/*/verdict",
                  "/runs/*/findings", "/runs/*/status"],
    "collections": {
        "/artifacts": {"key": "artifact_id", "counter": "/artifact_seq", "counter_prefix": "ART-"},
        "/snapshots": {"key": "snapshot_id"},
        "/runs": {"key": "run_id", "counter": "/run_seq", "counter_prefix": "RUN-"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits of the review ledger."""
    after_state = MainModel(**after)
    if before:
        before_state = MainModel(**before)
        for run_id, run in before_state.runs.items():
            kept = after_state.runs.get(run_id)
            if kept is None or kept.model_dump() != run.model_dump():
                raise ValueError(
                    "run %s is sealed and immutable; accepted change is a new run_id from "
                    "run_consistency_check, not an edit to a sealed run" % run_id)
        for artifact_id, artifact in before_state.artifacts.items():
            kept = after_state.artifacts.get(artifact_id)
            if kept is None or kept.model_dump() != artifact.model_dump():
                raise ValueError(
                    "artifact %s is immutable; accepted change is a new artifact_id delivered "
                    "through intake_brief_revision, not an edit to delivered text" % artifact_id)
        for snapshot_id, snapshot in before_state.snapshots.items():
            kept = after_state.snapshots.get(snapshot_id)
            if kept is None or kept.model_dump() != snapshot.model_dump():
                raise ValueError(
                    "snapshot %s is immutable; a corrected peer picture must arrive as a later "
                    "snapshot with its own snapshot_id" % snapshot_id)
    current = [a.artifact_id for a in after_state.artifacts.values() if a.is_current]
    if len(current) > 1:
        raise ValueError("artifacts %s all claim is_current; exactly one accepted revision may be "
                         "current" % ", ".join(sorted(current)))
    for artifact in after_state.artifacts.values():
        used = _code_points(artifact.text)
        if artifact.code_points != used:
            raise ValueError(
                "artifact %s field code_points is %d but the text holds %d Unicode code points; "
                "accepted value is the untrimmed recount %d"
                % (artifact.artifact_id, artifact.code_points, used, used))
        if artifact.digest != _digest_text(artifact.text):
            raise ValueError(
                "artifact %s field digest does not match the SHA-256 of its exact text; accepted "
                "value is %s" % (artifact.artifact_id, _digest_text(artifact.text)))
        if artifact.intake_state == "ACCEPTED" and used > CAP_CODE_POINTS:
            raise ValueError(
                "artifact %s is ACCEPTED at %d code points but the cap is %d; an over-cap delivery "
                "must be stored with intake_state OVER_CAP_UNACCEPTED"
                % (artifact.artifact_id, used, CAP_CODE_POINTS))
        if artifact.remaining_code_points != max(0, CAP_CODE_POINTS - used):
            raise ValueError(
                "artifact %s field remaining_code_points is %d; accepted value is %d"
                % (artifact.artifact_id, artifact.remaining_code_points,
                   max(0, CAP_CODE_POINTS - used)))
    for snapshot in after_state.snapshots.values():
        if snapshot.source == "TESTIMONY":
            effective = [e.witness_key for e in snapshot.testimony if e.is_effective]
            for witness_key in WITNESS_KEYS:
                count = effective.count(witness_key)
                if count != 1:
                    raise ValueError(
                        "snapshot %s testimony carries %d effective entries for %s; accepted value "
                        "is exactly one effective entry per witness W-01..W-05"
                        % (snapshot.snapshot_id, count, witness_key))
        if snapshot.source == "EXHIBITS":
            keys = [x.exhibit_key for x in snapshot.exhibits]
            if len(keys) != len(set(keys)):
                raise ValueError("snapshot %s repeats an exhibit_key in exhibits; accepted value is "
                                 "one row per exhibit key" % snapshot.snapshot_id)
        if snapshot.source == "HEARINGS":
            keys = [h.hearing_key for h in snapshot.hearings]
            if len(keys) != len(set(keys)):
                raise ValueError("snapshot %s repeats a hearing_key in hearings; accepted value is "
                                 "one row per hearing key" % snapshot.snapshot_id)


# --------------------------------------------------------------------------- #
# environment
# --------------------------------------------------------------------------- #
class BriefReview:
    """Consistency-review desk for grievance ARB-2026-014."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------
    def _candidate(self) -> MainModel:
        return self.config.model_copy(deep=True)

    def _install(self, candidate: MainModel) -> None:
        self.config = MainModel(**candidate.model_dump())

    def _now(self, value: Optional[str]) -> str:
        if value is None:
            return _canon(self.config.current_time)
        return _canon(value)

    def _current_artifact(self, as_of: Optional[str] = None) -> Optional[BriefArtifact]:
        limit = _parse_instant(as_of, "as_of") if as_of is not None else None
        accepted = [a for a in self.config.artifacts.values() if a.intake_state == "ACCEPTED"]
        if limit is not None:
            accepted = [a for a in accepted
                        if _parse_instant(a.accepted_at, "accepted_at") <= limit]
        if not accepted:
            return None
        flagged = [a for a in accepted if a.is_current]
        pool = flagged or accepted
        return max(pool, key=lambda a: a.delivery_sequence)

    def _artifact_for_revision(self, revision_number: int,
                               delivery_sequence: Optional[int] = None) -> Optional[BriefArtifact]:
        rows = [a for a in self.config.artifacts.values() if a.revision_number == revision_number]
        if delivery_sequence is not None:
            rows = [a for a in rows if a.delivery_sequence == delivery_sequence]
        if not rows:
            return None
        return max(rows, key=lambda a: a.delivery_sequence)

    def _head(self, source: str) -> Optional[SourceSnapshot]:
        rows = [s for s in self.config.snapshots.values() if s.source == source]
        if not rows:
            return None
        return max(rows, key=lambda s: (_parse_instant(s.as_of, "as_of"), s.sequence))

    def _resolve_snapshot(self, source: str, as_of: str) -> Optional[SourceSnapshot]:
        limit = _parse_instant(as_of, "as_of")
        rows = [s for s in self.config.snapshots.values()
                if s.source == source and _parse_instant(s.as_of, "as_of") <= limit]
        if not rows:
            return None
        return max(rows, key=lambda s: (_parse_instant(s.as_of, "as_of"), s.sequence))

    def _record_count(self, snapshot: SourceSnapshot) -> int:
        if snapshot.source == "TESTIMONY":
            return sum(1 for e in snapshot.testimony if e.is_effective)
        if snapshot.source == "EXHIBITS":
            return len(snapshot.exhibits)
        return len(snapshot.hearings) + len(snapshot.docket)

    def _snapshot_view(self, snapshot: SourceSnapshot, include_head: bool = True) -> dict:
        head = self._head(snapshot.source)
        view = {
            "snapshot_id": snapshot.snapshot_id,
            "case_key": snapshot.case_key,
            "source": snapshot.source,
            "as_of": snapshot.as_of,
            "received_at": snapshot.received_at,
            "digest": snapshot.digest,
            "record_count": self._record_count(snapshot),
            "supersedes_snapshot_id": snapshot.supersedes_snapshot_id,
        }
        if include_head:
            view["is_head"] = head is not None and head.snapshot_id == snapshot.snapshot_id
        return view

    def _artifact_view(self, artifact: BriefArtifact, with_text: bool = False) -> dict:
        current = self._current_artifact()
        view = {
            "artifact_id": artifact.artifact_id,
            "case_key": artifact.case_key,
            "revision_number": artifact.revision_number,
            "delivery_sequence": artifact.delivery_sequence,
            "code_points": artifact.code_points,
            "remaining_code_points": artifact.remaining_code_points,
            "cap_code_points": self.config.case.cap_code_points,
            "digest": artifact.digest,
            "accepted_at": artifact.accepted_at,
            "received_at": artifact.received_at,
            "delivered_by": artifact.delivered_by,
            "declared_used_code_points": artifact.declared_used_code_points,
            "declared_remaining_code_points": artifact.declared_remaining_code_points,
            "intake_state": artifact.intake_state,
            "is_current": current is not None and current.artifact_id == artifact.artifact_id,
            "redelivery_reason": artifact.redelivery_reason,
            "supersedes_artifact_id": artifact.supersedes_artifact_id,
        }
        if with_text:
            view["text"] = artifact.text
        return view

    def _run_view(self, run: CheckRun) -> dict:
        return {
            "run_id": run.run_id,
            "case_key": run.case_key,
            "revision_number": run.revision_number,
            "artifact_digest": run.artifact_digest,
            "as_of": run.as_of,
            "sealed_at": run.sealed_at,
            "rules_version": run.rules_version,
            "verdict": run.verdict,
            "basis": {
                "testimony_snapshot_id": run.testimony_snapshot_id,
                "testimony_digest": run.testimony_digest,
                "exhibit_snapshot_id": run.exhibit_snapshot_id,
                "exhibit_digest": run.exhibit_digest,
                "hearing_snapshot_id": run.hearing_snapshot_id,
                "hearing_digest": run.hearing_digest,
            },
            "capacity_at_seal": {
                "used_code_points": run.used_code_points,
                "remaining_code_points": run.remaining_code_points,
                "cap_code_points": run.cap_code_points,
            },
            "finding_count": run.finding_count,
            "blocking_count": run.blocking_count,
            "findings": [f.model_dump() for f in run.findings],
            "note": run.note,
            "status": run.status,
        }

    def _currency(self, run: CheckRun) -> dict:
        current = self._current_artifact()
        bound = current is not None and current.digest == run.artifact_digest
        superseded = not bound
        judged = [a for a in self.config.artifacts.values() if a.digest == run.artifact_digest]
        for artifact in judged:
            for other in self.config.artifacts.values():
                if (other.revision_number == artifact.revision_number
                        and other.intake_state == "ACCEPTED"
                        and other.delivery_sequence > artifact.delivery_sequence):
                    superseded = True
        basis = {
            "TESTIMONY": run.testimony_snapshot_id,
            "EXHIBITS": run.exhibit_snapshot_id,
            "HEARINGS": run.hearing_snapshot_id,
        }
        sources_superseded = False
        for source, snapshot_id in basis.items():
            head = self._head(source)
            if head is None or head.snapshot_id != snapshot_id:
                sources_superseded = True
        return {
            "bound_to_current_revision": bound,
            "artifact_superseded": superseded,
            "sources_superseded": sources_superseded,
        }

    def _gate(self) -> dict:
        current = self._current_artifact()
        if current is None:
            return {"state": "BLOCKED", "reason_code": "NO_SEALED_RUN_FOR_CURRENT_REVISION",
                    "bound_run_id": None}
        bound = [r for r in self.config.runs.values() if r.artifact_digest == current.digest]
        if not bound:
            return {"state": "BLOCKED", "reason_code": "NO_SEALED_RUN_FOR_CURRENT_REVISION",
                    "bound_run_id": None}
        run = max(bound, key=lambda r: (_parse_instant(r.sealed_at, "sealed_at"), r.run_id))
        if run.blocking_count > 0 or run.verdict != "READY_FOR_HEARING":
            return {"state": "BLOCKED", "reason_code": "RUN_VERDICT_NOT_READY",
                    "bound_run_id": run.run_id}
        if self._currency(run)["sources_superseded"]:
            return {"state": "BLOCKED", "reason_code": "SOURCES_SUPERSEDED_SINCE_SEAL",
                    "bound_run_id": run.run_id}
        return {"state": "CLEARED", "reason_code": None, "bound_run_id": run.run_id}

    # -- tools --------------------------------------------------------------
    @tool
    def open_case(self, case_key: str, current_time: Optional[DateTimeStr] = None) -> dict:
        """Cold-session entry point for the ARB-2026-014 review desk.

        Reads the case card, the current delivered brief revision with an independent
        code-point recount and digest, the three pinned source heads, the sealed run bound to
        the current revision (or None), prior runs and the derived H-2 release gate.

        Args:
            case_key: Case identifier; must be ARB-2026-014.
            current_time: Optional RFC 3339 UTC instant used only to label the read; defaults
                to the environment clock.

        Returns:
            Case card, current_brief (no text; use read_brief_revision), source_heads,
            current_revision_run, prior_runs ascending by sealed_at, and release_gate with
            state CLEARED or BLOCKED, reason_code and bound_run_id.
        """
        if not isinstance(case_key, str) or case_key != CASE_KEY:
            return _refusal("UNKNOWN_CASE",
                            "No review case exists for the supplied case key; the only case on "
                            "this desk is ARB-2026-014.", "case_key")
        try:
            now = self._now(current_time)
        except ValueError as exc:
            return _refusal("INVALID_INSTANT", str(exc), "current_time")
        case = self.config.case
        current = self._current_artifact()
        heads = {source: (self._snapshot_view(self._head(source)) if self._head(source) else None)
                 for source in SOURCES}
        current_run = None
        if current is not None:
            bound = [r for r in self.config.runs.values() if r.artifact_digest == current.digest]
            if bound:
                current_run = self._run_view(
                    max(bound, key=lambda r: (_parse_instant(r.sealed_at, "sealed_at"), r.run_id)))
        prior = sorted(self.config.runs.values(),
                       key=lambda r: (_parse_instant(r.sealed_at, "sealed_at"), r.run_id))
        prior_runs = []
        for run in prior:
            prior_runs.append({
                "run_id": run.run_id,
                "revision_number": run.revision_number,
                "verdict": run.verdict,
                "sealed_at": run.sealed_at,
                "blocking_count": run.blocking_count,
                "bound_to_current_revision": bool(
                    current is not None and current.digest == run.artifact_digest),
            })
        return {
            "success": True,
            "read_at": now,
            "case": {
                "case_key": case.case_key,
                "provider": case.provider,
                "venue": case.venue,
                "respondent": case.respondent,
                "grievant": case.grievant,
                "filing_party": case.filing_party,
                "cap_code_points": case.cap_code_points,
                "core_window": {"from": case.core_window_from, "to": case.core_window_to},
                "filing_window": {"from": case.filing_window_from, "to": case.filing_window_to},
                "business_timezone": case.business_timezone,
                "utc_offset_at_opening": case.utc_offset_at_opening,
                "evidentiary_hearing_key": case.evidentiary_hearing_key,
                "evidentiary_hearing_start_utc": case.evidentiary_hearing_start_utc,
            },
            "current_brief": (self._artifact_view(current) if current is not None else None),
            "source_heads": heads,
            "current_revision_run": current_run,
            "prior_runs": prior_runs,
            "release_gate": self._gate(),
        }

    @tool
    def intake_brief_revision(self, case_key: str, revision_number: int, text: str,
                              accepted_at: DateTimeStr, declared_used_code_points: int,
                              declared_remaining_code_points: int, delivered_by: str,
                              redelivery_reason: Optional[str] = None,
                              current_time: Optional[DateTimeStr] = None) -> dict:
        """File one brief revision exactly as delivered by BriefDigest.

        Recounts Unicode code points (untrimmed, unnormalized; an astral character counts 1)
        and hashes the exact UTF-8 bytes independently of the editor's report. An identical
        re-delivery replays the stored artifact; different text under the same revision needs
        redelivery_reason and supersedes the earlier copy. Text over the 3,000-point cap is
        stored as OVER_CAP_UNACCEPTED, never becomes current and leaves the last accepted
        revision untouched.

        Args:
            case_key: Case identifier; must be ARB-2026-014.
            revision_number: BriefDigest's revision number for the delivered text.
            text: Full brief text exactly as delivered, untrimmed and unnormalized.
            accepted_at: RFC 3339 UTC instant BriefDigest accepted the revision; it must not
                be later than the environment clock and bounds every later check as_of.
            declared_used_code_points: The editor's reported used count, kept only for the
                advisory capacity-readback comparison.
            declared_remaining_code_points: The editor's reported remaining count.
            delivered_by: Who handed the revision over.
            redelivery_reason: Required only to replace an existing delivery of the same
                revision number with different text.
            current_time: Optional RFC 3339 UTC instant used for the future guard and the
                received_at stamp; defaults to the environment clock.

        Returns:
            The stored artifact (digest, code_points, remaining_code_points, intake_state,
            is_current), its capacity object and replayed; refusals change no state.
        """
        if not isinstance(case_key, str) or case_key != CASE_KEY:
            return _refusal("UNKNOWN_CASE",
                            "No review case exists for the supplied case key; the only case on "
                            "this desk is ARB-2026-014.", "case_key")
        try:
            revision = _req_int(revision_number, "revision_number", 1)
            used_declared = _req_int(declared_used_code_points, "declared_used_code_points", 0)
            remaining_declared = _req_int(declared_remaining_code_points,
                                          "declared_remaining_code_points", 0)
        except ValueError as exc:
            return _refusal("INVALID_ARGUMENT", str(exc), "revision_number")
        if not isinstance(text, str):
            return _refusal("INVALID_TEXT", "text must be a string holding the full brief.", "text")
        if len(text) == 0:
            return _refusal("EMPTY_TEXT", "text is empty; a delivered brief revision must hold at "
                            "least one Unicode code point.", "text")
        try:
            text.encode("utf-8")
        except UnicodeEncodeError:
            return _refusal("ILL_FORMED_TEXT", "text contains a lone surrogate and is not "
                            "well-formed Unicode; re-deliver the exact text from BriefDigest.",
                            "text")
        if not isinstance(delivered_by, str) or not delivered_by.strip():
            return _refusal("INVALID_DELIVERED_BY", "delivered_by must name who handed the "
                            "revision over, e.g. \"Noor Haddad, case manager\".", "delivered_by")
        if redelivery_reason is not None and not isinstance(redelivery_reason, str):
            return _refusal("INVALID_ARGUMENT", "redelivery_reason must be a string when "
                            "supplied.", "redelivery_reason")
        reason = redelivery_reason.strip() if isinstance(redelivery_reason, str) else None
        if not reason:
            reason = None
        try:
            now = self._now(current_time)
            accepted_canon = _canon(accepted_at)
        except ValueError as exc:
            return _refusal("INVALID_INSTANT", str(exc), "accepted_at")
        if _parse_instant(accepted_canon, "accepted_at") > _parse_instant(now, "current_time"):
            return _refusal("ACCEPTED_AT_IN_FUTURE", "accepted_at %s is later than the review "
                            "clock %s; a revision cannot be accepted after it was delivered."
                            % (accepted_canon, now), "accepted_at")
        used = _code_points(text)
        existing = sorted([a for a in self.config.artifacts.values()
                           if a.revision_number == revision],
                          key=lambda a: a.delivery_sequence)
        for row in existing:
            if row.text == text:
                return {"success": True, "artifact": self._artifact_view(row),
                        "capacity": {"cap_code_points": self.config.case.cap_code_points,
                                     "used_code_points": row.code_points,
                                     "remaining_code_points": row.remaining_code_points},
                        "replayed": True}
        if existing and reason is None:
            return _refusal("REDELIVERY_REASON_REQUIRED",
                            "Revision %d is already filed with different text; supply "
                            "redelivery_reason to replace it." % revision, "redelivery_reason")
        candidate = self._candidate()
        previous = existing[-1] if existing else None
        sequence = max([a.delivery_sequence for a in candidate.artifacts.values()] or [0]) + 1
        number = max(candidate.artifact_seq, sequence - 1)
        artifact_id = "ART-%04d" % (number + 1)
        while artifact_id in candidate.artifacts:
            number += 1
            artifact_id = "ART-%04d" % (number + 1)
        candidate.artifact_seq = number + 1
        state = "ACCEPTED" if used <= self.config.case.cap_code_points else "OVER_CAP_UNACCEPTED"
        becomes_current = state == "ACCEPTED" and (previous is None or previous.is_current)
        if becomes_current:
            for row in candidate.artifacts.values():
                row.is_current = False
        artifact = BriefArtifact(
            artifact_id=artifact_id, revision_number=revision, delivery_sequence=sequence,
            text=text, code_points=used,
            remaining_code_points=max(0, self.config.case.cap_code_points - used),
            digest=_digest_text(text), accepted_at=accepted_canon, received_at=now,
            delivered_by=delivered_by.strip(), declared_used_code_points=used_declared,
            declared_remaining_code_points=remaining_declared, intake_state=state,
            is_current=becomes_current, redelivery_reason=reason,
            supersedes_artifact_id=(previous.artifact_id if previous is not None else None))
        candidate.artifacts[artifact_id] = artifact
        self._install(candidate)
        stored = self.config.artifacts[artifact_id]
        return {"success": True, "artifact": self._artifact_view(stored),
                "capacity": {"cap_code_points": self.config.case.cap_code_points,
                             "used_code_points": stored.code_points,
                             "remaining_code_points": stored.remaining_code_points},
                "replayed": False}

    @tool
    def read_brief_revision(self, case_key: str, revision_number: Optional[int] = None,
                            delivery_sequence: Optional[int] = None,
                            include_history: Optional[bool] = None) -> dict:
        """Independent readback of a delivered brief revision.

        Returns the exact stored text, the recounted used and remaining code points, the
        digest, the editor's declared readback, the delivery history and the sealed runs bound
        to that artifact, so a later session can verify capacity without prior dialogue.

        Args:
            case_key: Case identifier; must be ARB-2026-014.
            revision_number: Revision to read; omit to read the current accepted revision.
            delivery_sequence: Specific 1-based delivery copy of that revision; omit for the
                newest copy.
            include_history: When true, also list the other delivery copies stored for the
                same revision number. Default false.

        Returns:
            artifact with text, code_points, remaining_code_points, digest, intake_state and
            is_current; delivery_history; sealed_runs bound to this artifact digest.
        """
        if not isinstance(case_key, str) or case_key != CASE_KEY:
            return _refusal("UNKNOWN_CASE",
                            "No review case exists for the supplied case key; the only case on "
                            "this desk is ARB-2026-014.", "case_key")
        if include_history is not None and not isinstance(include_history, bool):
            return _refusal("INVALID_ARGUMENT", "include_history must be a boolean when "
                            "supplied.", "include_history")
        if revision_number is None:
            artifact = self._current_artifact()
            if artifact is None:
                return _refusal("UNKNOWN_BRIEF_REVISION", "No accepted brief revision is on file "
                                "for this case.", "revision_number")
        else:
            try:
                revision = _req_int(revision_number, "revision_number", 1)
                sequence = (None if delivery_sequence is None
                            else _req_int(delivery_sequence, "delivery_sequence", 1))
            except ValueError as exc:
                return _refusal("INVALID_ARGUMENT", str(exc), "revision_number")
            artifact = self._artifact_for_revision(revision, sequence)
            if artifact is None:
                if sequence is not None:
                    return _refusal("UNKNOWN_DELIVERY_SEQUENCE",
                                    "No delivery %d is filed for revision %d."
                                    % (sequence, revision), "delivery_sequence")
                return _refusal("UNKNOWN_BRIEF_REVISION", "No brief revision has been delivered "
                                "under that revision number.", "revision_number")
        history = []
        if include_history:
            for row in sorted([a for a in self.config.artifacts.values()
                               if a.revision_number == artifact.revision_number],
                              key=lambda a: a.delivery_sequence):
                if row.artifact_id == artifact.artifact_id:
                    continue
                history.append({"artifact_id": row.artifact_id, "delivery_sequence": row.delivery_sequence,
                                "digest": row.digest, "code_points": row.code_points,
                                "remaining_code_points": row.remaining_code_points,
                                "intake_state": row.intake_state,
                                "supersedes_artifact_id": row.supersedes_artifact_id,
                                "redelivery_reason": row.redelivery_reason})
        runs = sorted([r for r in self.config.runs.values() if r.artifact_digest == artifact.digest],
                      key=lambda r: (_parse_instant(r.sealed_at, "sealed_at"), r.run_id))
        sealed_runs = []
        for run in runs:
            sealed_runs.append({"run_id": run.run_id, "revision_number": run.revision_number,
                                "as_of": run.as_of, "verdict": run.verdict,
                                "sealed_at": run.sealed_at, "blocking_count": run.blocking_count,
                                "sources_superseded": self._currency(run)["sources_superseded"]})
        view = self._artifact_view(artifact, with_text=True)
        return {"success": True, "artifact": view,
                "capacity": {"cap_code_points": self.config.case.cap_code_points,
                             "used_code_points": artifact.code_points,
                             "remaining_code_points": artifact.remaining_code_points},
                "delivery_history": history, "sealed_runs": sealed_runs}

    @tool
    def file_source_snapshot(self, case_key: str,
                             source: Literal["TESTIMONY", "EXHIBITS", "HEARINGS"],
                             as_of: DateTimeStr, records: List[RecordInput],
                             current_time: Optional[DateTimeStr] = None) -> dict:
        """File one pinned upstream picture as an immutable dated snapshot.

        Stores the peer rows the reviewer received (BriefWitnesses' effective testimony,
        BriefTags' exhibit index or BriefHearings' hearings and docket) after validating them
        against the closed key and topic sets. A rejected snapshot writes nothing; a corrected
        picture must arrive as a later snapshot that supersedes by pointer.

        Args:
            case_key: Case identifier; must be ARB-2026-014.
            source: Which peer picture this is: TESTIMONY, EXHIBITS or HEARINGS.
            as_of: RFC 3339 UTC instant at which the peer state was read; it may not be later
                than the environment clock nor earlier than the newest snapshot for the source.
            records: Pinned peer rows. TESTIMONY needs all of W-01..W-05 with exactly one
                is_effective entry each (witness_key, witness_label, entry_id, statement_date,
                effective_at, status_label, text, topic_codes, filing_reference,
                supersedes_entry_id, withdrawn_at, is_effective). EXHIBITS rows carry
                exhibit_key, title, exhibit_date, filed_date, filing_reference, topic_codes,
                status, anchor_local_date, anchor_local_time and supported_facts. HEARINGS rows
                carry record_type HEARING (hearing_key, hearing_type, status,
                scheduled_start_utc, scheduled_start_local) or DOCKET (filing_reference,
                event_date, event_type, filing_party, filers, subject_refs, recorded_at,
                record_status).
            current_time: Optional RFC 3339 UTC instant for the future guard and the
                received_at stamp; defaults to the environment clock.

        Returns:
            The stored snapshot envelope (snapshot_id, source, as_of, digest, record_count,
            supersedes_snapshot_id, is_head); run_consistency_check resolves it by as_of.
        """
        if not isinstance(case_key, str) or case_key != CASE_KEY:
            return _refusal("UNKNOWN_CASE",
                            "No review case exists for the supplied case key; the only case on "
                            "this desk is ARB-2026-014.", "case_key")
        if source not in SOURCES:
            return _refusal("INVALID_SOURCE", "source must be TESTIMONY, EXHIBITS or HEARINGS.",
                            "source")
        try:
            now = self._now(current_time)
            as_of_canon = _canon(as_of)
        except ValueError as exc:
            return _refusal("INVALID_INSTANT", str(exc), "as_of")
        if _parse_instant(as_of_canon, "as_of") > _parse_instant(now, "current_time"):
            return _refusal("SOURCE_AS_OF_IN_FUTURE", "as_of %s is later than the review clock "
                            "%s; a picture cannot be read before it exists." % (as_of_canon, now),
                            "as_of")
        if not isinstance(records, list) or not records:
            return _refusal("EMPTY_RECORDS", "records must be a non-empty list of peer rows for "
                            "source %s." % source, "records")
        head = self._head(source)
        if head is not None and _parse_instant(as_of_canon, "as_of") < _parse_instant(head.as_of, "as_of"):
            return _refusal("SNAPSHOT_OUT_OF_ORDER", "A snapshot for source %s is already filed as "
                            "of %s; a corrected picture must arrive at a later as_of."
                            % (source, head.as_of), "as_of")
        as_of_civil = _civil_date(as_of_canon)
        try:
            if source == "TESTIMONY":
                rows = _parse_testimony_rows(records, as_of_canon, as_of_civil)
                payload = [row.model_dump() for row in rows]
            elif source == "EXHIBITS":
                rows = _parse_exhibit_rows(records, as_of_civil)
                payload = [row.model_dump() for row in rows]
            else:
                hearings, docket = _parse_hearing_rows(records, as_of_canon)
                rows = None
                payload = ([row.model_dump() for row in hearings]
                           + [row.model_dump() for row in docket])
        except _RecordError as exc:
            return _refusal(exc.code, exc.message, exc.field)
        candidate = self._candidate()
        seq_attr = {"TESTIMONY": "testimony_snapshot_seq", "EXHIBITS": "exhibit_snapshot_seq",
                    "HEARINGS": "hearing_snapshot_seq"}[source]
        next_seq = max(getattr(candidate, seq_attr), 1)
        snapshot_id = "%s-%04d" % (_SOURCE_PREFIX[source], next_seq + 1)
        while snapshot_id in candidate.snapshots:
            next_seq += 1
            snapshot_id = "%s-%04d" % (_SOURCE_PREFIX[source], next_seq + 1)
        setattr(candidate, seq_attr, next_seq + 1)
        sequence = candidate.snapshot_sequence + 1
        candidate.snapshot_sequence = sequence
        snapshot = SourceSnapshot(
            snapshot_id=snapshot_id, source=source, as_of=as_of_canon, received_at=now,
            digest=_digest_records(payload), sequence=sequence,
            supersedes_snapshot_id=(head.snapshot_id if head is not None else None))
        if source == "TESTIMONY":
            snapshot.testimony = rows
        elif source == "EXHIBITS":
            snapshot.exhibits = rows
        else:
            snapshot.hearings = hearings
            snapshot.docket = docket
        candidate.snapshots[snapshot_id] = snapshot
        self._install(candidate)
        return {"success": True, "snapshot": self._snapshot_view(self.config.snapshots[snapshot_id])}

    @tool
    def read_review_sources(self, case_key: str,
                            source: Literal["TESTIMONY", "EXHIBITS", "HEARINGS"],
                            as_of: Optional[DateTimeStr] = None,
                            witness_keys: Optional[List[str]] = None,
                            topic_codes: Optional[List[str]] = None,
                            date_from: Optional[DateStr] = None,
                            date_to: Optional[DateStr] = None,
                            hearing_key: Optional[str] = None,
                            include_retired: Optional[bool] = None) -> dict:
        """Re-derivation read of the snapshot a check would resolve at a stated instant.

        Shows which snapshot version is used and the rows inside it, so a finding can be
        substantiated against upstream truth: effective witness entries with status and
        effective dates, tagged exhibits with dates and anchored facts, hearings, docket events
        and the four 2026-05-28 timeline anchors.

        Args:
            case_key: Case identifier; must be ARB-2026-014.
            source: Snapshot source to read: TESTIMONY, EXHIBITS or HEARINGS.
            as_of: Resolve the newest snapshot at or before this RFC 3339 instant; defaults to
                the environment clock.
            witness_keys: TESTIMONY only: restrict to these witness keys, e.g. ["W-03","W-04"].
            topic_codes: TESTIMONY and EXHIBITS topic filter; items are SAFETY, DISCIPLINE,
                POLICY or RECORDING.
            date_from: Inclusive lower civil date for exhibit_date (EXHIBITS) or event_date
                (HEARINGS), e.g. 2026-05-28.
            date_to: Inclusive upper civil date for exhibit_date or event_date.
            hearing_key: HEARINGS only: restrict hearing rows and docket rows whose subject_refs
                name H-1 or H-2.
            include_retired: TESTIMONY only: when true, also return withdrawn and superseded
                wording in retired_testimony, labelled out of active use. Default false.

        Returns:
            resolution (snapshot_id, as_of, digest, record_count, is_head) plus
            effective_testimony, retired_testimony, exhibits, hearings, docket and
            timeline_anchors; fields of other sources are empty arrays.
        """
        if not isinstance(case_key, str) or case_key != CASE_KEY:
            return _refusal("UNKNOWN_CASE",
                            "No review case exists for the supplied case key; the only case on "
                            "this desk is ARB-2026-014.", "case_key")
        if source not in SOURCES:
            return _refusal("INVALID_SOURCE", "source must be TESTIMONY, EXHIBITS or HEARINGS.",
                            "source")
        try:
            instant = self._now(as_of)
        except ValueError as exc:
            return _refusal("INVALID_INSTANT", str(exc), "as_of")
        if witness_keys is not None:
            if not isinstance(witness_keys, list) or any(not isinstance(w, str) for w in witness_keys):
                return _refusal("INVALID_ARGUMENT", "witness_keys must be a list of witness key "
                                "strings W-01 through W-05.", "witness_keys")
            for witness_key in witness_keys:
                if witness_key not in WITNESS_KEYS:
                    return _refusal("UNKNOWN_WITNESS_KEY", "%s is not one of W-01 through W-05."
                                    % witness_key, "witness_keys")
        if topic_codes is not None:
            if not isinstance(topic_codes, list) or any(not isinstance(t, str) for t in topic_codes):
                return _refusal("INVALID_ARGUMENT", "topic_codes must be a list of topic code "
                                "strings.", "topic_codes")
            for code in topic_codes:
                if code not in TOPIC_CODES:
                    return _refusal("UNKNOWN_TOPIC_CODE", "%s is not one of SAFETY, DISCIPLINE, "
                                    "POLICY, RECORDING." % code, "topic_codes")
        bounds = []
        for value, field in ((date_from, "date_from"), (date_to, "date_to")):
            if value is None:
                bounds.append(None)
                continue
            try:
                bounds.append(_exact_date(value, field))
            except ValueError as exc:
                return _refusal("INVALID_DATE", str(exc), field)
        low, high = bounds
        if low is not None and high is not None and low > high:
            return _refusal("INVALID_DATE", "date_from %s is later than date_to %s." % (low, high),
                            "date_from")
        if hearing_key is not None and hearing_key not in HEARING_KEYS:
            return _refusal("UNKNOWN_HEARING_KEY", "hearing_key must be H-1 or H-2.", "hearing_key")
        if include_retired is not None and not isinstance(include_retired, bool):
            return _refusal("INVALID_ARGUMENT", "include_retired must be a boolean when supplied.",
                            "include_retired")
        snapshot = self._resolve_snapshot(source, instant)
        if snapshot is None:
            return _refusal("SOURCE_SNAPSHOT_MISSING", "No %s snapshot is filed at or before %s."
                            % (source, instant), "source")
        wants_topics = topic_codes if topic_codes else None
        effective, retired = [], []
        if source == "TESTIMONY":
            for entry in snapshot.testimony:
                if witness_keys is not None and entry.witness_key not in witness_keys:
                    continue
                if wants_topics and not set(wants_topics) & set(entry.topic_codes):
                    continue
                active = entry.status_label != "REVOKED" and entry.withdrawn_at is None
                row = {"witness_key": entry.witness_key, "witness_label": entry.witness_label,
                       "entry_id": entry.entry_id, "statement_date": entry.statement_date,
                       "effective_at": entry.effective_at, "status_label": entry.status_label,
                       "topic_codes": list(entry.topic_codes),
                       "filing_reference": entry.filing_reference,
                       "supersedes_entry_id": entry.supersedes_entry_id,
                       "withdrawn_at": entry.withdrawn_at, "is_effective": entry.is_effective,
                       "active": active}
                if entry.is_effective:
                    row["text"] = entry.text if active else None
                    effective.append(row)
                if include_retired and (not entry.is_effective or not active):
                    history_row = dict(row)
                    history_row["text"] = entry.text
                    history_row["use"] = "OUT_OF_ACTIVE_USE"
                    retired.append(history_row)
        exhibits, hearings, docket, anchors = [], [], [], []
        if source == "EXHIBITS":
            for row in snapshot.exhibits:
                if wants_topics and not set(wants_topics) & set(row.topic_codes):
                    continue
                if low is not None and row.exhibit_date < low:
                    continue
                if high is not None and row.exhibit_date > high:
                    continue
                exhibits.append(row.model_dump())
        if source == "HEARINGS":
            for row in snapshot.hearings:
                if hearing_key is not None and row.hearing_key != hearing_key:
                    continue
                hearings.append(row.model_dump())
            for row in snapshot.docket:
                if hearing_key is not None and hearing_key not in row.subject_refs:
                    continue
                if low is not None and row.event_date < low:
                    continue
                if high is not None and row.event_date > high:
                    continue
                docket.append(row.model_dump())
            anchors = [dict(anchor) for anchor in TIMELINE_ANCHORS]
        return {"success": True, "case_key": CASE_KEY, "source": source,
                "resolved_at": instant, "resolution": self._snapshot_view(snapshot),
                "effective_testimony": effective, "retired_testimony": retired,
                "exhibits": exhibits, "hearings": hearings, "docket": docket,
                "timeline_anchors": anchors}

    @tool
    def run_consistency_check(self, case_key: str, revision_number: int, as_of: DateTimeStr,
                              expected_source_heads: Optional[Dict[str, str]] = None,
                              note: Optional[str] = None,
                              current_time: Optional[DateTimeStr] = None) -> dict:
        """Seal one dated, immutable consistency check of one named brief revision.

        All-or-nothing: the artifact and the three snapshots resolved at or before as_of are
        re-derived into sourced findings, capacity is recounted, the verdict is computed and a
        single CheckRun is sealed, or nothing is written. The verdict is READY_FOR_HEARING only
        when no finding is BLOCKING; no parameter can set it. An identical replay returns the
        existing sealed run.

        Args:
            case_key: Case identifier; must be ARB-2026-014.
            revision_number: The delivered revision to judge (newest delivery of that number).
            as_of: RFC 3339 UTC instant the check is dated at; each source resolves to its newest
                snapshot at or before it, it must be at or after the artifact's accepted_at and
                may not be later than the environment clock.
            expected_source_heads: Optional pins such as {"TESTIMONY":"SNAP-T-0001"}; a pin that
                is no longer the resolved head refuses the seal.
            note: Optional reviewer note stored with the seal; it never affects the verdict.
            current_time: Optional RFC 3339 UTC instant used as sealed_at and the future guard;
                defaults to the environment clock.

        Returns:
            run with run_id, verdict, basis snapshot ids and digests, capacity_at_seal,
            finding_count, blocking_count and every finding; replayed flags a repeat seal.
        """
        if not isinstance(case_key, str) or case_key != CASE_KEY:
            return _refusal("UNKNOWN_CASE",
                            "No review case exists for the supplied case key; the only case on "
                            "this desk is ARB-2026-014.", "case_key")
        try:
            revision = _req_int(revision_number, "revision_number", 1)
        except ValueError as exc:
            return _refusal("INVALID_ARGUMENT", str(exc), "revision_number")
        if note is not None and not isinstance(note, str):
            return _refusal("INVALID_ARGUMENT", "note must be a string when supplied.", "note")
        if expected_source_heads is not None:
            if not isinstance(expected_source_heads, dict):
                return _refusal("INVALID_ARGUMENT", "expected_source_heads must be an object "
                                "mapping TESTIMONY, EXHIBITS and HEARINGS to snapshot ids.",
                                "expected_source_heads")
            for key, value in expected_source_heads.items():
                if key not in SOURCES or not isinstance(value, str):
                    return _refusal("INVALID_ARGUMENT", "expected_source_heads keys must be "
                                    "TESTIMONY, EXHIBITS or HEARINGS and values must be snapshot "
                                    "id strings.", "expected_source_heads")
        try:
            now = self._now(current_time)
            as_of_canon = _canon(as_of)
        except ValueError as exc:
            return _refusal("INVALID_INSTANT", str(exc), "as_of")
        if _parse_instant(as_of_canon, "as_of") > _parse_instant(now, "current_time"):
            return _refusal("AS_OF_IN_FUTURE", "as_of %s is later than the review clock %s; a check "
                            "cannot be dated in the future." % (as_of_canon, now), "as_of")
        artifact = self._artifact_for_revision(revision)
        if artifact is None:
            return _refusal("UNKNOWN_BRIEF_REVISION", "No brief revision has been delivered "
                            "under that revision number; file it through "
                            "intake_brief_revision first.", "revision_number")
        if _parse_instant(as_of_canon, "as_of") < _parse_instant(artifact.accepted_at, "accepted_at"):
            return _refusal("AS_OF_BEFORE_REVISION_ACCEPTED",
                            "as_of %s precedes revision %d accepted_at %s; a check is dated at or "
                            "after the artifact it judges."
                            % (as_of_canon, revision, artifact.accepted_at), "as_of")
        resolved = {}
        for source in SOURCES:
            snapshot = self._resolve_snapshot(source, as_of_canon)
            if snapshot is None:
                return _refusal("SOURCE_SNAPSHOT_MISSING", "No %s snapshot is filed at or before "
                                "%s; checking against nothing is meaningless."
                                % (source, as_of_canon), source)
            resolved[source] = snapshot
        if expected_source_heads is not None:
            for source in SOURCES:
                pin = expected_source_heads.get(source)
                if pin is not None and pin != resolved[source].snapshot_id:
                    return _refusal("SNAPSHOT_HEAD_MISMATCH",
                                    "The %s snapshot pin %s is no longer the resolved head %s; "
                                    "re-read the source before sealing."
                                    % (source, pin, resolved[source].snapshot_id),
                                    "expected_source_heads")
        testimony_snap = resolved["TESTIMONY"]
        exhibit_snap = resolved["EXHIBITS"]
        hearing_snap = resolved["HEARINGS"]
        replay_key = "|".join([str(revision), artifact.digest, as_of_canon,
                               testimony_snap.snapshot_id, testimony_snap.digest,
                               exhibit_snap.snapshot_id, exhibit_snap.digest,
                               hearing_snap.snapshot_id, hearing_snap.digest, RULES_VERSION])
        for existing_run in sorted(self.config.runs.values(),
                                   key=lambda r: (_parse_instant(r.sealed_at, "sealed_at"), r.run_id)):
            if existing_run.replay_key == replay_key:
                return {"success": True, "run": self._run_view(existing_run), "replayed": True}
        current_artifact = self._current_artifact(as_of_canon)
        findings = _derive_findings(self.config.case, artifact, testimony_snap, exhibit_snap,
                                    hearing_snap, current_artifact)
        blocking = sum(1 for finding in findings if finding.severity == "BLOCKING")
        verdict = "READY_FOR_HEARING" if blocking == 0 else "NOT_READY_FOR_HEARING"
        candidate = self._candidate()
        number = max(candidate.run_seq, 1)
        run_id = "RUN-%04d" % (number + 1)
        while run_id in candidate.runs:
            number += 1
            run_id = "RUN-%04d" % (number + 1)
        candidate.run_seq = number + 1
        run = CheckRun(
            run_id=run_id, revision_number=revision, artifact_digest=artifact.digest,
            as_of=as_of_canon, sealed_at=now, verdict=verdict,
            testimony_snapshot_id=testimony_snap.snapshot_id,
            testimony_digest=testimony_snap.digest,
            exhibit_snapshot_id=exhibit_snap.snapshot_id, exhibit_digest=exhibit_snap.digest,
            hearing_snapshot_id=hearing_snap.snapshot_id, hearing_digest=hearing_snap.digest,
            used_code_points=artifact.code_points,
            remaining_code_points=artifact.remaining_code_points,
            cap_code_points=self.config.case.cap_code_points, finding_count=len(findings),
            blocking_count=blocking, findings=findings,
            note=(note.strip() if isinstance(note, str) and note.strip() else None),
            replay_key=replay_key)
        candidate.runs[run_id] = run
        self._install(candidate)
        return {"success": True, "run": self._run_view(self.config.runs[run_id]),
                "replayed": False}

    @tool
    def read_check_run(self, case_key: str, run_id: Optional[str] = None,
                       revision_number: Optional[int] = None) -> dict:
        """Immutable readback of one sealed check run.

        A colleague with no prior conversation opens this to see the same verdict, findings,
        basis heads and capacity at seal, plus read-time currency flags showing whether that run
        still clears the current brief.

        Args:
            case_key: Case identifier; must be ARB-2026-014.
            run_id: Specific sealed run, e.g. RUN-0002; omit to read the latest run for the
                revision.
            revision_number: Read the latest sealed run for this revision; omit to use the
                current brief revision.

        Returns:
            run (verdict, as_of, sealed_at, artifact_digest, basis, capacity_at_seal, findings,
            note, status SEALED) plus currency flags bound_to_current_revision,
            artifact_superseded and sources_superseded.
        """
        if not isinstance(case_key, str) or case_key != CASE_KEY:
            return _refusal("UNKNOWN_CASE",
                            "No review case exists for the supplied case key; the only case on "
                            "this desk is ARB-2026-014.", "case_key")
        if run_id is not None:
            if not isinstance(run_id, str):
                return _refusal("INVALID_ARGUMENT", "run_id must be a string such as RUN-0002.",
                                "run_id")
            run = self.config.runs.get(run_id)
            if run is None:
                return _refusal("UNKNOWN_RUN", "No sealed check run exists with that run_id.",
                                "run_id")
        else:
            if revision_number is not None:
                try:
                    revision = _req_int(revision_number, "revision_number", 1)
                except ValueError as exc:
                    return _refusal("INVALID_ARGUMENT", str(exc), "revision_number")
            else:
                current = self._current_artifact()
                if current is None:
                    return _refusal("NO_SEALED_RUN_FOR_REVISION", "No accepted brief revision is "
                                    "on file, so no sealed run can be resolved.",
                                    "revision_number")
                revision = current.revision_number
            rows = [r for r in self.config.runs.values() if r.revision_number == revision]
            if not rows:
                return _refusal("NO_SEALED_RUN_FOR_REVISION", "No sealed run exists for the "
                                "requested revision.", "revision_number")
            run = max(rows, key=lambda r: (_parse_instant(r.sealed_at, "sealed_at"), r.run_id))
        return {"success": True, "run": self._run_view(run), "currency": self._currency(run)}


DATABASE_SCHEMA = [ReviewCase, BriefArtifact, TestimonyEntry, ExhibitFact, ExhibitRecord,
                   HearingRecord, DocketRecord, SourceSnapshot, Finding, CheckRun, MainModel]

TOOL_CLASS = BriefReview


def _req_int(value: object, field: str, minimum: int) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError("%s must be an integer" % field)
    if value < minimum:
        raise ValueError("%s must be at least %d" % (field, minimum))
    return int(value)


class _RecordError(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


def _str_field(record: dict, key: str, where: str) -> str:
    value = record.get(key)
    if not isinstance(value, str) or not value.strip():
        raise _RecordError("INVALID_RECORD_FIELD",
                           "%s: field %s must be a non-blank string" % (where, key), key)
    return value


def _opt_str_field(record: dict, key: str, where: str) -> Optional[str]:
    value = record.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise _RecordError("INVALID_RECORD_FIELD",
                           "%s: field %s must be a string or null" % (where, key), key)
    return value


def _instant_field(record: dict, key: str, where: str) -> str:
    value = _str_field(record, key, where)
    try:
        return _canon(value)
    except ValueError:
        raise _RecordError("INVALID_INSTANT",
                           "%s: field %s must be an RFC 3339 instant such as "
                           "2026-07-20T14:00:00Z" % (where, key), key)


def _date_field(record: dict, key: str, where: str) -> str:
    value = _str_field(record, key, where)
    try:
        return _exact_date(value, key)
    except ValueError:
        raise _RecordError("INVALID_DATE",
                           "%s: field %s must be a calendar date in YYYY-MM-DD form, e.g. "
                           "2026-05-28" % (where, key), key)


def _bool_field(record: dict, key: str, where: str) -> bool:
    value = record.get(key)
    if not isinstance(value, bool):
        raise _RecordError("INVALID_RECORD_FIELD",
                           "%s: field %s must be a boolean" % (where, key), key)
    return value


def _int_field(record: dict, key: str, where: str, minimum: int, default: int = 0) -> int:
    value = record.get(key, default)
    if not isinstance(value, int) or isinstance(value, bool):
        raise _RecordError("INVALID_RECORD_FIELD",
                           "%s: field %s must be an integer" % (where, key), key)
    if value < minimum:
        raise _RecordError("INVALID_RECORD_FIELD",
                           "%s: field %s must be at least %d" % (where, key, minimum), key)
    return value


def _str_list_field(record: dict, key: str, where: str) -> List[str]:
    value = record.get(key, [])
    if value is None:
        return []
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise _RecordError("INVALID_RECORD_FIELD",
                           "%s: field %s must be a list of strings" % (where, key), key)
    return list(value)


def _topics_field(record: dict, where: str) -> List[str]:
    value = record.get("topic_codes", [])
    if value is None:
        return []
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise _RecordError("INVALID_RECORD_FIELD",
                           "%s: field topic_codes must be a list of topic code strings" % where,
                           "topic_codes")
    codes: List[str] = []
    for code in value:
        if code not in TOPIC_CODES:
            raise _RecordError("UNKNOWN_TOPIC_CODE",
                               "%s: topic code %s is not one of SAFETY, DISCIPLINE, POLICY, "
                               "RECORDING" % (where, code), "topic_codes")
        if code not in codes:
            codes.append(code)
    return codes


def _parse_testimony_rows(records: List[dict], as_of_canon: str,
                          as_of_civil: str) -> List[TestimonyEntry]:
    rows: List[TestimonyEntry] = []
    seen: List[str] = []
    limit = _parse_instant(as_of_canon, "as_of")
    for index, record in enumerate(records):
        where = "records[%d]" % index
        if not isinstance(record, dict):
            raise _RecordError("INVALID_RECORD",
                               "%s must be an object describing one witness entry" % where,
                               "records")
        witness_key = _str_field(record, "witness_key", where)
        if witness_key not in WITNESS_KEYS:
            raise _RecordError("UNKNOWN_WITNESS_KEY",
                               "%s: witness_key %s is not in the closed roster W-01 through W-05"
                               % (where, witness_key), "witness_key")
        status = _str_field(record, "status_label", where)
        if status == "CORROBORATED":
            raise _RecordError("INVALID_STATUS_LABEL",
                               "%s (%s): CORROBORATED is an exhibit-side status word and is not a "
                               "witness status; accepted values are CORRECTED, REVOKED, UNCHANGED"
                               % (where, witness_key), "status_label")
        if status not in ("CORRECTED", "REVOKED", "UNCHANGED"):
            raise _RecordError("INVALID_STATUS_LABEL",
                               "%s (%s): status_label %s is not CORRECTED, REVOKED or UNCHANGED"
                               % (where, witness_key, status), "status_label")
        entry_id = _str_field(record, "entry_id", where)
        if entry_id in seen:
            raise _RecordError("INVALID_RECORD_FIELD",
                               "%s: entry_id %s is repeated in this snapshot"
                               % (where, entry_id), "entry_id")
        seen.append(entry_id)
        statement_date = _date_field(record, "statement_date", where)
        if statement_date > as_of_civil:
            raise _RecordError("RECORD_AFTER_SNAPSHOT",
                               "%s (%s): statement_date %s is later than the snapshot civil date "
                               "%s" % (where, witness_key, statement_date, as_of_civil),
                               "statement_date")
        effective_at = _instant_field(record, "effective_at", where)
        if _parse_instant(effective_at, "effective_at") > limit:
            raise _RecordError("EFFECTIVE_AT_AFTER_SNAPSHOT",
                               "%s (%s): effective_at %s is later than the snapshot as_of %s"
                               % (where, witness_key, effective_at, as_of_canon), "effective_at")
        withdrawn_at = (None if record.get("withdrawn_at") is None
                        else _instant_field(record, "withdrawn_at", where))
        rows.append(TestimonyEntry(
            witness_key=witness_key, witness_label=_str_field(record, "witness_label", where),
            entry_id=entry_id, statement_date=statement_date, effective_at=effective_at,
            status_label=status, text=_str_field(record, "text", where),
            topic_codes=_topics_field(record, where),
            filing_reference=_opt_str_field(record, "filing_reference", where),
            supersedes_entry_id=_opt_str_field(record, "supersedes_entry_id", where),
            withdrawn_at=withdrawn_at, is_effective=_bool_field(record, "is_effective", where)))
    counts: Dict[str, int] = {}
    for row in rows:
        if row.is_effective:
            counts[row.witness_key] = counts.get(row.witness_key, 0) + 1
    for witness_key in WITNESS_KEYS:
        count = counts.get(witness_key, 0)
        if count == 0:
            raise _RecordError("TESTIMONY_ROSTER_INCOMPLETE",
                               "the TESTIMONY picture must carry every witness W-01 through W-05 "
                               "with exactly one effective entry; %s has none" % witness_key,
                               "records")
        if count > 1:
            raise _RecordError("MULTIPLE_EFFECTIVE_ENTRIES",
                               "the TESTIMONY picture carries %d effective entries for %s; accepted "
                               "value is exactly one effective entry per witness"
                               % (count, witness_key), "records")
    return rows


def _parse_exhibit_rows(records: List[dict], as_of_civil: str) -> List[ExhibitRecord]:
    rows: List[ExhibitRecord] = []
    seen: List[str] = []
    for index, record in enumerate(records):
        where = "records[%d]" % index
        if not isinstance(record, dict):
            raise _RecordError("INVALID_RECORD",
                               "%s must be an object describing one exhibit row" % where, "records")
        exhibit_key = _str_field(record, "exhibit_key", where)
        if exhibit_key not in EXHIBIT_KEYS:
            raise _RecordError("UNKNOWN_EXHIBIT_KEY",
                               "%s: exhibit_key %s is not in the closed index E-01 through E-12"
                               % (where, exhibit_key), "exhibit_key")
        if exhibit_key in seen:
            raise _RecordError("INVALID_RECORD_FIELD",
                               "%s: exhibit_key %s is repeated in this snapshot"
                               % (where, exhibit_key), "exhibit_key")
        seen.append(exhibit_key)
        exhibit_date = _date_field(record, "exhibit_date", where)
        filed_date = _date_field(record, "filed_date", where)
        if filed_date > as_of_civil:
            raise _RecordError("RECORD_AFTER_SNAPSHOT",
                               "%s (%s): filed_date %s is later than the snapshot civil date %s"
                               % (where, exhibit_key, filed_date, as_of_civil), "filed_date")
        status = _str_field(record, "status", where)
        if status not in ("ACTIVE", "WITHDRAWN"):
            raise _RecordError("INVALID_RECORD_FIELD",
                               "%s (%s): status %s is not ACTIVE or WITHDRAWN"
                               % (where, exhibit_key, status), "status")
        reference = _opt_str_field(record, "filing_reference", where)
        if reference is not None and not _RE_DOCKET_REF.fullmatch(reference):
            raise _RecordError("INVALID_RECORD_FIELD",
                               "%s (%s): filing_reference %s must look like DKT-0008"
                               % (where, exhibit_key, reference), "filing_reference")
        anchor_date = (None if record.get("anchor_local_date") is None
                       else _date_field(record, "anchor_local_date", where))
        anchor_time = _opt_str_field(record, "anchor_local_time", where)
        if anchor_time is not None and not _RE_HHMM.fullmatch(anchor_time):
            raise _RecordError("INVALID_RECORD_FIELD",
                               "%s (%s): anchor_local_time %s must be HH:MM 24-hour local time"
                               % (where, exhibit_key, anchor_time), "anchor_local_time")
        raw_facts = record.get("supported_facts", [])
        if raw_facts is None:
            raw_facts = []
        if not isinstance(raw_facts, list):
            raise _RecordError("INVALID_RECORD_FIELD",
                               "%s (%s): supported_facts must be a list" % (where, exhibit_key),
                               "supported_facts")
        facts: List[ExhibitFact] = []
        for fact_index, fact in enumerate(raw_facts):
            fact_where = "%s.supported_facts[%d]" % (where, fact_index)
            if not isinstance(fact, dict):
                raise _RecordError("INVALID_RECORD_FIELD",
                                   "%s must be an object with fact_id, statement and "
                                   "related_witness_keys" % fact_where, "supported_facts")
            related = _str_list_field(fact, "related_witness_keys", fact_where)
            for witness_key in related:
                if witness_key not in WITNESS_KEYS:
                    raise _RecordError("UNKNOWN_WITNESS_KEY",
                                       "%s: related witness key %s is not in the closed roster "
                                       "W-01 through W-05" % (fact_where, witness_key),
                                       "related_witness_keys")
            facts.append(ExhibitFact(fact_id=_str_field(fact, "fact_id", fact_where),
                                     statement=_str_field(fact, "statement", fact_where),
                                     related_witness_keys=related))
        rows.append(ExhibitRecord(
            exhibit_key=exhibit_key, title=_str_field(record, "title", where),
            exhibit_date=exhibit_date, filed_date=filed_date, filing_reference=reference,
            topic_codes=_topics_field(record, where), status=status,
            anchor_local_date=anchor_date, anchor_local_time=anchor_time,
            supported_facts=facts, revision_number=_int_field(record, "revision_number", where, 1, 1)))
    return rows


def _parse_hearing_rows(records: List[dict], as_of_canon: str):
    hearings: List[HearingRecord] = []
    docket: List[DocketRecord] = []
    seen_hearings: List[str] = []
    seen_docket: List[str] = []
    limit = _parse_instant(as_of_canon, "as_of")
    for index, record in enumerate(records):
        where = "records[%d]" % index
        if not isinstance(record, dict):
            raise _RecordError("INVALID_RECORD",
                               "%s must be an object describing a HEARING or DOCKET row" % where,
                               "records")
        record_type = _str_field(record, "record_type", where)
        if record_type == "HEARING":
            hearing_key = _str_field(record, "hearing_key", where)
            if hearing_key not in HEARING_KEYS:
                raise _RecordError("UNKNOWN_HEARING_KEY",
                                   "%s: hearing_key %s is not H-1 or H-2"
                                   % (where, hearing_key), "hearing_key")
            if hearing_key in seen_hearings:
                raise _RecordError("INVALID_RECORD_FIELD",
                                   "%s: hearing_key %s is repeated in this snapshot"
                                   % (where, hearing_key), "hearing_key")
            seen_hearings.append(hearing_key)
            status = _str_field(record, "status", where)
            if status not in ("HELD", "SCHEDULED", "CONTINUED"):
                raise _RecordError("INVALID_RECORD_FIELD",
                                   "%s (%s): status %s is not HELD, SCHEDULED or CONTINUED"
                                   % (where, hearing_key, status), "status")
            hearings.append(HearingRecord(
                hearing_key=hearing_key,
                hearing_type=_str_field(record, "hearing_type", where), status=status,
                scheduled_start_utc=_instant_field(record, "scheduled_start_utc", where),
                scheduled_start_local=_str_field(record, "scheduled_start_local", where)))
        elif record_type == "DOCKET":
            reference = _str_field(record, "filing_reference", where)
            if not _RE_DOCKET_REF.fullmatch(reference):
                raise _RecordError("INVALID_RECORD_FIELD",
                                   "%s: filing_reference %s must look like DKT-0008"
                                   % (where, reference), "filing_reference")
            if reference in seen_docket:
                raise _RecordError("INVALID_RECORD_FIELD",
                                   "%s: filing_reference %s is repeated in this snapshot"
                                   % (where, reference), "filing_reference")
            seen_docket.append(reference)
            recorded_at = _instant_field(record, "recorded_at", where)
            if _parse_instant(recorded_at, "recorded_at") > limit:
                raise _RecordError("RECORD_AFTER_SNAPSHOT",
                                   "%s (%s): recorded_at %s is later than the snapshot as_of %s"
                                   % (where, reference, recorded_at, as_of_canon), "recorded_at")
            event_status = _str_field(record, "record_status", where)
            if event_status not in ("ACTIVE", "CORRECTED"):
                raise _RecordError("INVALID_RECORD_FIELD",
                                   "%s (%s): record_status %s is not ACTIVE or CORRECTED"
                                   % (where, reference, event_status), "record_status")
            docket.append(DocketRecord(
                filing_reference=reference, event_date=_date_field(record, "event_date", where),
                event_type=_str_field(record, "event_type", where),
                filing_party=_str_field(record, "filing_party", where),
                filers=_str_list_field(record, "filers", where),
                subject_refs=_str_list_field(record, "subject_refs", where),
                recorded_at=recorded_at, record_status=event_status))
        else:
            raise _RecordError("INVALID_RECORD_FIELD",
                               "%s: record_type %s is not HEARING or DOCKET"
                               % (where, record_type), "record_type")
    if not hearings and not docket:
        raise _RecordError("EMPTY_RECORDS",
                           "the HEARINGS picture must carry at least one hearing or docket row",
                           "records")
    return hearings, docket


_RE_DOCKET_REF = re.compile(r"DKT-[0-9]{4}")
_RE_HHMM = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]")
_RE_SPLIT = re.compile(r"[.!?;\n]")
_RE_WITNESS = re.compile(r"\bW-0[1-5]\b")
_RE_EXHIBIT = re.compile(r"\bE-(?:0[1-9]|1[0-2])\b")
_RE_HEARING = re.compile(r"\bH-[12]\b")
_RE_DOCKET = re.compile(r"\bDKT-[0-9]{4}\b")
_RE_DATE = re.compile(r"\b[0-9]{4}-[0-9]{2}-[0-9]{2}\b")
_RE_TIME = re.compile(r"\b(?:[01][0-9]|2[0-3]):[0-5][0-9]\b")
_RE_STATUS = re.compile(r"\b(?:CORROBORATED|CORRECTED|REVOKED|UNCHANGED)\b")
_RE_EFFECTIVE_DATE = re.compile(r"effective\s+(?:date\s+)?([0-9]{4}-[0-9]{2}-[0-9]{2})")
_RE_QUOTE = re.compile(r'"([^"]*)"')


def _tokens(sentence: str) -> dict:
    return {
        "witness": _RE_WITNESS.findall(sentence),
        "exhibit": _RE_EXHIBIT.findall(sentence),
        "hearing": _RE_HEARING.findall(sentence),
        "docket": _RE_DOCKET.findall(sentence),
        "dates": _RE_DATE.findall(sentence),
        "times": _RE_TIME.findall(sentence),
        "status": _RE_STATUS.findall(sentence),
        "quotes": _RE_QUOTE.findall(sentence),
    }


def _finding_tokens(code: str, kind: str, severity: str, subject: str, index: Optional[int],
                    excerpt: Optional[str], member: str, reference: str, expected: str,
                    observed: str, recovery: str) -> Finding:
    return Finding(code=code, kind=kind, severity=severity, subject_ref=subject,
                   sentence_index=index, brief_excerpt=excerpt, source_member=member,
                   source_reference=reference, expected=expected, observed=observed,
                   recovery_hint=recovery)


def _derive_findings(case: ReviewCase, artifact: BriefArtifact, testimony_snap: SourceSnapshot,
                     exhibit_snap: SourceSnapshot, hearing_snap: SourceSnapshot,
                     current_artifact: Optional[BriefArtifact]) -> List[Finding]:
    findings: List[Finding] = []
    entries: Dict[str, TestimonyEntry] = {}
    for entry in testimony_snap.testimony:
        if entry.is_effective:
            entries[entry.witness_key] = entry
    exhibits: Dict[str, ExhibitRecord] = {row.exhibit_key: row for row in exhibit_snap.exhibits}
    hearings: Dict[str, HearingRecord] = {row.hearing_key: row for row in hearing_snap.hearings}
    docket: Dict[str, DocketRecord] = {row.filing_reference: row for row in hearing_snap.docket}
    t_ref = "TESTIMONY snapshot %s" % testimony_snap.snapshot_id
    e_ref = "EXHIBITS snapshot %s" % exhibit_snap.snapshot_id
    h_ref = "HEARINGS snapshot %s" % hearing_snap.snapshot_id
    sentences = _RE_SPLIT.split(artifact.text)
    for index, sentence in enumerate(sentences):
        tokens = _tokens(sentence)
        excerpt = sentence.strip()[:240]
        witness_derived = bool(tokens["witness"]) and (bool(tokens["status"])
                                                       or bool(tokens["dates"]))
        exhibit_backed = bool(tokens["exhibit"]) or "CORROBORATED" in tokens["status"]
        if witness_derived:
            for witness_key in tokens["witness"]:
                entry = entries.get(witness_key)
                if entry is None:
                    findings.append(_finding_tokens(
                        "REVOKED_FACT_PRESENT", "CITED_WITNESS_NO_EFFECTIVE_ENTRY", "BLOCKING",
                        witness_key, index, excerpt, "BriefWitnesses", t_ref,
                        "an effective entry for %s in the pinned testimony" % witness_key,
                        "no effective entry is on file for %s" % witness_key,
                        "Ask the witness coordinator to file %s's effective entry, then rewrite the "
                        "sentence and seal a fresh run." % witness_key))
                    continue
                if entry.status_label == "REVOKED" or entry.withdrawn_at is not None:
                    findings.append(_finding_tokens(
                        "REVOKED_FACT_PRESENT", "CITED_WITNESS_WITHDRAWN", "BLOCKING",
                        witness_key, index, excerpt, "BriefWitnesses", entry.entry_id,
                        "%s has no standing statement; the effective entry is %s"
                        % (witness_key, entry.status_label),
                        "the brief credits %s as usable testimony" % witness_key,
                        "Remove the %s sentence in BriefDigest and re-deliver a measured candidate; "
                        "the withdrawn wording stays in the amendment history." % witness_key))
                    continue
                stated = tokens["status"][0] if tokens["status"] else None
                if stated in ("CORRECTED", "UNCHANGED"):
                    if stated != entry.status_label:
                        findings.append(_finding_tokens(
                            "STALE_FACT", "STATUS_LABEL_MISMATCH", "BLOCKING", witness_key, index,
                            excerpt, "BriefWitnesses", entry.entry_id,
                            "%s is %s in the effective entry" % (witness_key, entry.status_label),
                            "the brief states %s" % stated,
                            "Rewrite the sentence with the effective status, then seal a fresh run."))
                    match = _RE_EFFECTIVE_DATE.search(sentence)
                    civil = _civil_date(entry.effective_at)
                    if match is not None and match.group(1) != civil:
                        findings.append(_finding_tokens(
                            "STALE_FACT", "EFFECTIVE_DATE_MISMATCH", "BLOCKING", witness_key,
                            index, excerpt, "BriefWitnesses", entry.entry_id,
                            "effective %s (%s)" % (civil, entry.entry_id),
                            "the brief states effective %s" % match.group(1),
                            "Rewrite the sentence against the effective entry, then seal a fresh "
                            "run."))
                    for quote in tokens["quotes"]:
                        if quote not in entry.text:
                            findings.append(_finding_tokens(
                                "STALE_FACT", "SUPERSEDED_WORDING", "BLOCKING", witness_key, index,
                                excerpt, "BriefWitnesses", entry.entry_id,
                                "the quoted wording of the effective entry %s" % entry.entry_id,
                                "the quoted fragment is absent from the effective entry",
                                "Replace the quoted fragment with the effective wording, then seal a "
                                "fresh run."))
                            break
        if exhibit_backed:
            if not tokens["exhibit"] and "CORROBORATED" in tokens["status"]:
                findings.append(_finding_tokens(
                    "UNCITED_EXHIBIT", "NO_EXHIBIT_CITED", "BLOCKING", "CORROBORATED", index,
                    excerpt, "BriefDigest", "revision %d" % artifact.revision_number,
                    "a CORROBORATED claim that cites an ACTIVE exhibit key",
                    "no exhibit key appears in the sentence",
                    "Cite the supporting exhibit key and its filing reference in BriefDigest, or "
                    "drop the CORROBORATED label."))
            for exhibit_key in tokens["exhibit"]:
                row = exhibits.get(exhibit_key)
                if row is None:
                    findings.append(_finding_tokens(
                        "UNCITED_EXHIBIT", "EXHIBIT_UNKNOWN", "BLOCKING", exhibit_key, index,
                        excerpt, "BriefTags", e_ref, "an exhibit row for %s in the pinned index"
                        % exhibit_key, "%s is not in the pinned exhibit index" % exhibit_key,
                        "Re-read the exhibit index in BriefTags and cite a filed key."))
                    continue
                if row.status != "ACTIVE":
                    findings.append(_finding_tokens(
                        "UNCITED_EXHIBIT", "EXHIBIT_NOT_ACTIVE", "BLOCKING", exhibit_key, index,
                        excerpt, "BriefTags", "%s revision %d" % (exhibit_key, row.revision_number),
                        "%s is ACTIVE" % exhibit_key, "%s is %s" % (exhibit_key, row.status),
                        "Drop the citation in BriefDigest or cite an active exhibit."))
                    continue
                if (row.exhibit_date < case.core_window_from
                        or row.exhibit_date > case.core_window_to):
                    findings.append(_finding_tokens(
                        "DATE_CONFLICT", "EXHIBIT_DATE_MISMATCH", "BLOCKING", exhibit_key, index,
                        excerpt, "BriefTags", "%s revision %d" % (exhibit_key, row.revision_number),
                        "exhibit_date inside %s through %s" % (case.core_window_from,
                                                               case.core_window_to),
                        "exhibit_date %s" % row.exhibit_date,
                        "Re-check the exhibit date in BriefTags before citing it."))
                elif tokens["dates"] and row.anchor_local_date and row.anchor_local_date not in tokens["dates"]:
                    findings.append(_finding_tokens(
                        "DATE_CONFLICT", "EXHIBIT_DATE_MISMATCH", "BLOCKING", exhibit_key, index,
                        excerpt, "BriefTags", "%s revision %d" % (exhibit_key, row.revision_number),
                        "anchor date %s for %s" % (row.anchor_local_date, exhibit_key),
                        "the sentence carries %s" % ", ".join(tokens["dates"]),
                        "Correct the sentence dates in BriefDigest against the exhibit row."))
                if tokens["times"] and row.anchor_local_time and row.anchor_local_time not in tokens["times"]:
                    findings.append(_finding_tokens(
                        "DATE_CONFLICT", "EXHIBIT_DATE_MISMATCH", "BLOCKING", exhibit_key, index,
                        excerpt, "BriefTags", "%s revision %d" % (exhibit_key, row.revision_number),
                        "anchor time %s for %s" % (row.anchor_local_time, exhibit_key),
                        "the sentence carries %s" % ", ".join(tokens["times"]),
                        "Correct the sentence time in BriefDigest against the exhibit row."))
                for reference in tokens["docket"]:
                    row_ref = docket.get(reference)
                    if (row_ref is None or row_ref.record_status != "ACTIVE"
                            or row.filing_reference != reference):
                        findings.append(_finding_tokens(
                            "DATE_CONFLICT", "FILING_REFERENCE_MISMATCH", "BLOCKING", exhibit_key,
                            index, excerpt, "BriefHearings", h_ref,
                            "%s is filed under %s" % (exhibit_key, row.filing_reference),
                            "the sentence cites %s" % reference,
                            "Cite the filing reference recorded on the docket, or read the docket "
                            "again in BriefHearings."))
        for hearing_key in tokens["hearing"]:
            row = hearings.get(hearing_key)
            if row is None:
                findings.append(_finding_tokens(
                    "DATE_CONFLICT", "HEARING_DATE_MISMATCH", "BLOCKING", hearing_key, index,
                    excerpt, "BriefHearings", h_ref, "a hearing row for %s" % hearing_key,
                    "%s is not in the pinned hearing picture" % hearing_key,
                    "Re-read the docket in BriefHearings and correct the sentence."))
                continue
            civil = _civil_date(row.scheduled_start_utc)
            acceptable = {_local_hhmm(row.scheduled_start_utc), _utc_hhmm(row.scheduled_start_utc)}
            if tokens["dates"] and civil not in tokens["dates"]:
                findings.append(_finding_tokens(
                    "DATE_CONFLICT", "HEARING_DATE_MISMATCH", "BLOCKING", hearing_key, index,
                    excerpt, "BriefHearings", h_ref, "%s on %s" % (hearing_key, civil),
                    "the sentence carries %s" % ", ".join(tokens["dates"]),
                    "Correct the hearing date in BriefDigest against the docket."))
            elif tokens["times"] and not set(tokens["times"]) & acceptable:
                findings.append(_finding_tokens(
                    "DATE_CONFLICT", "HEARING_DATE_MISMATCH", "BLOCKING", hearing_key, index,
                    excerpt, "BriefHearings", h_ref,
                    "%s starting %s local" % (hearing_key, row.scheduled_start_local),
                    "the sentence carries %s" % ", ".join(tokens["times"]),
                    "Correct the hearing start time in BriefDigest against the docket."))
    for anchor in TIMELINE_ANCHORS:
        timed = [i for i, sentence in enumerate(sentences)
                 if anchor["anchor_local_time"] in sentence]
        complete = [i for i in timed if anchor["anchor_local_date"] in sentences[i]]
        if complete:
            continue
        if timed:
            findings.append(_finding_tokens(
                "DATE_CONFLICT", "ANCHOR_MISMATCH", "BLOCKING", anchor["anchor_id"], timed[0],
                sentences[timed[0]].strip()[:240], "BriefDigest",
                "supporting exhibit %s" % anchor["supporting_exhibit_key"],
                "%s %s on %s" % (anchor["event_label"], anchor["anchor_local_time"],
                                  anchor["anchor_local_date"]),
                "the time token appears under another date",
                "Restore the anchor date with its time token in BriefDigest, then seal a fresh "
                "run."))
        else:
            findings.append(_finding_tokens(
                "DATE_CONFLICT", "ANCHOR_MISSING", "BLOCKING", anchor["anchor_id"], None, None,
                "BriefDigest", "supporting exhibit %s" % anchor["supporting_exhibit_key"],
                "%s %s on %s" % (anchor["event_label"], anchor["anchor_local_time"],
                                  anchor["anchor_local_date"]),
                "the anchor date and time token are absent from the brief",
                "Restore the anchor in the compressed text of BriefDigest, then seal a fresh "
                "run."))
    hearing_row = hearings.get(case.evidentiary_hearing_key)
    expected_start = "%s SCHEDULED for %s" % (case.evidentiary_hearing_key,
                                               case.evidentiary_hearing_start_utc)
    if hearing_row is None:
        findings.append(_finding_tokens(
            "HEARING_NOT_CALENDARED", "HEARING_NOT_CALENDARED", "BLOCKING",
            case.evidentiary_hearing_key, None, None, "BriefHearings", h_ref, expected_start,
            "no row for %s" % case.evidentiary_hearing_key,
            "Ask the hearing clerk to calendar the evidentiary hearing, then seal a fresh run."))
    elif (hearing_row.status != "SCHEDULED"
          or _parse_instant(hearing_row.scheduled_start_utc, "scheduled_start_utc")
          != _parse_instant(case.evidentiary_hearing_start_utc, "hearing start")):
        findings.append(_finding_tokens(
            "HEARING_NOT_CALENDARED", "HEARING_NOT_CALENDARED", "BLOCKING",
            case.evidentiary_hearing_key, None, None, "BriefHearings", h_ref, expected_start,
            "%s is %s starting %s" % (hearing_row.hearing_key, hearing_row.status,
                                       hearing_row.scheduled_start_local),
            "The packet may not be released until the hearing clerk has the evidentiary hearing "
            "calendared for its stated instant."))
    if artifact.code_points > case.cap_code_points:
        findings.append(_finding_tokens(
            "CAPACITY_EXCEEDED", "CAPACITY_EXCEEDED", "BLOCKING", "revision %d"
            % artifact.revision_number, None, None, "BriefDigest", artifact.artifact_id,
            "at most %d Unicode code points" % case.cap_code_points,
            "%d Unicode code points" % artifact.code_points,
            "Re-measure the text in BriefDigest and re-deliver a compressed candidate; an over-cap "
            "delivery is never truncated here."))
    if artifact.intake_state != "ACCEPTED":
        findings.append(_finding_tokens(
            "REVISION_NOT_CURRENT", "REVISION_NOT_CURRENT", "BLOCKING",
            "revision %d" % artifact.revision_number, None, None, "BriefDigest",
            artifact.artifact_id, "the current ACCEPTED revision",
            "delivery %d is %s" % (artifact.delivery_sequence, artifact.intake_state),
            "BriefDigest must land a candidate inside the cap; the last accepted revision stays "
            "active and can be certified instead."))
    elif current_artifact is None or current_artifact.artifact_id != artifact.artifact_id:
        observed = ("no accepted revision is on file" if current_artifact is None
                    else "superseded by revision %d delivery %d"
                         % (current_artifact.revision_number, current_artifact.delivery_sequence))
        findings.append(_finding_tokens(
            "REVISION_NOT_CURRENT", "REVISION_NOT_CURRENT", "BLOCKING",
            "revision %d" % artifact.revision_number, None, None, "BriefDigest",
            artifact.artifact_id, "the current ACCEPTED revision", observed,
            "Seal the run against the current revision; an older verdict never clears a newer "
            "brief."))
    if (artifact.declared_used_code_points != artifact.code_points
            or artifact.declared_remaining_code_points != artifact.remaining_code_points):
        findings.append(_finding_tokens(
            "CAPACITY_READBACK_MISMATCH", "DECLARED_CAPACITY_MISMATCH", "ADVISORY",
            "revision %d" % artifact.revision_number, None, None, "BriefDigest",
            artifact.artifact_id, "declared used %d and remaining %d"
            % (artifact.code_points, artifact.remaining_code_points),
            "declared used %d and remaining %d"
            % (artifact.declared_used_code_points, artifact.declared_remaining_code_points),
            "The recount governs; ask BriefDigest to report the measured capacity on its next "
            "write."))
    for position, finding in enumerate(findings, 1):
        finding.finding_id = "F-%02d" % position
    return findings
