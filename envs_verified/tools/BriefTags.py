"""BriefTags - tagged exhibit index for arbitration case ARB-2026-014.

Evidence-indexer workspace at Penrose Arbitration Services (400 Byrd Street,
Richmond, Virginia): owns the closed SAFETY/DISCIPLINE/POLICY/RECORDING topic
catalog and the tagged exhibit index E-01 through E-12 for grievance
ARB-2026-014, answers topic, date-window and witness-attribution searches with
the facts each exhibit supports, and keeps every amendment, withdrawal and
reinstatement as a dated revision with earlier revisions readable.
"""

import base64
import binascii
import hashlib
import json
import re
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Any, Dict, List, Literal, Optional, Union
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

CASE_KEY = "ARB-2026-014"
OPENING_INSTANT = "2026-07-20T14:00:00+00:00"
ACTOR = "evidence indexer, Penrose Arbitration Services"
LOCAL_ZONE_NAME = "America/New_York"


def _local_zone():
    """Return the America/New_York zone, falling back to the opening EDT offset if no tzdata ships."""
    try:
        return ZoneInfo(LOCAL_ZONE_NAME)
    except Exception:
        return timezone(timedelta(hours=-4))

TOPIC_CATALOG: List[Dict[str, str]] = [
    {
        "code": "SAFETY",
        "label": "Yard safety",
        "definition": "Clearances, movement authority, supervisor contact and work-stop events bearing on yard movement safety.",
    },
    {
        "code": "DISCIPLINE",
        "label": "Discipline",
        "definition": "The 2026-06-03 discipline, its stated basis, and the grievance contesting it.",
    },
    {
        "code": "POLICY",
        "label": "Governing policy",
        "definition": "Standing rules, yard bulletins, certification and training requirements.",
    },
    {
        "code": "RECORDING",
        "label": "Recordings and logs",
        "definition": "Time-stamped logs, radio/audio captures, screen recordings, rosters and timekeeping extracts.",
    },
]
TOPIC_CODES: List[str] = [row["code"] for row in TOPIC_CATALOG]
TOPIC_CODE_SET = set(TOPIC_CODES)

WITNESS_KEYS: List[str] = ["W-01", "W-02", "W-03", "W-04", "W-05"]
WITNESS_KEY_SET = set(WITNESS_KEYS)
WITNESS_ROSTER: Dict[str, str] = {
    "W-01": "Tessa Marlowe, track-equipment operator, Hollis Yard",
    "W-02": "Hollis Yard dispatcher",
    "W-03": "Renata Silvestri, yard supervisor",
    "W-04": "Bev Osei, contract cleaner",
    "W-05": "key reserved on the shared roster; role not set by this member",
}

DateStr = Annotated[str, Field(json_schema_extra={"format": "date"})]
DateTimeStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class _Refusal(Exception):
    """Internal controlled refusal carrying a native error envelope payload."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


def _refusal(exc: _Refusal) -> Dict[str, Any]:
    error: Dict[str, Any] = {"code": exc.code, "message": exc.message}
    if exc.field is not None:
        error["field"] = exc.field
    return {"success": False, "error": error}


def _require_str(value: Any, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("INVALID_ARGUMENT", field + " must be a string.", field)
    return value


def _require_nonblank(value: Any, field: str) -> str:
    text = _require_str(value, field)
    if not text.strip():
        raise _Refusal("INVALID_ARGUMENT", field + " must be a non-blank string.", field)
    return text


def _require_int(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_ARGUMENT", field + " must be an integer.", field)
    return value


def _require_bool(value: Any, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("INVALID_ARGUMENT", field + " must be a boolean.", field)
    return value


def _require_str_list(value: Any, field: str) -> List[str]:
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise _Refusal("INVALID_ARGUMENT", field + " must be an array of strings.", field)
    return list(value)


def _is_strict_date(value: Any) -> bool:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        return False
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def _norm_date(value: Any, field: str) -> str:
    if not _is_strict_date(value):
        raise _Refusal(
            "INVALID_DATE",
            field + " must be an ISO calendar date YYYY-MM-DD, e.g. 2026-05-28.",
            field,
        )
    return value


def _parse_instant(value: Any, field: str = "current_time") -> datetime:
    if not isinstance(value, str):
        raise _Refusal("INVALID_INSTANT", field + " must be an ISO 8601 instant with a Z or offset, e.g. 2026-07-16T00:00:00Z.", field)
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal("INVALID_INSTANT", field + " must be an ISO 8601 instant with a Z or offset, e.g. 2026-07-16T00:00:00Z.", field)
    if parsed.tzinfo is None:
        raise _Refusal("INVALID_INSTANT", field + " must carry a UTC Z or an explicit offset.", field)
    return parsed.astimezone(timezone.utc)


def _stamp(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _fingerprint(payload: Dict[str, Any]) -> str:
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def _encode_cursor(offset: int, fingerprint: str) -> str:
    raw = json.dumps({"o": offset, "f": fingerprint}, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode_cursor(cursor: Any, fingerprint: str) -> int:
    text = _require_str(cursor, "cursor")
    try:
        padded = text + "=" * (-len(text) % 4)
        raw = base64.b64decode(padded.encode("ascii"), altchars=b"-_", validate=True)
        data = json.loads(raw.decode("utf-8"))
        offset = data["o"]
        tag = data["f"]
    except (ValueError, KeyError, TypeError, binascii.Error, UnicodeError):
        raise _Refusal("INVALID_CURSOR", "The cursor is not recognised; omit it to start from the first page.", "cursor")
    if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0 or tag != fingerprint:
        raise _Refusal("INVALID_CURSOR", "The cursor does not match these filters; omit it to start from the first page.", "cursor")
    return offset


def _canon(value: Any) -> str:
    return json.dumps(value, sort_keys=True, default=str)


class SupportedFact(BaseModel):
    fact_id: str = Field(min_length=1, description="Stable fact identifier within the exhibit; reworded facts keep it, dropped ids are retired.")
    statement: str = Field(min_length=1, description="What the exhibit itself records, exhibit-centric and safe to quote.")
    anchor_local_date: Optional[str] = Field(default=None, description="America/New_York civil date the fact is anchored to, or null when genuinely undated.")
    anchor_local_time: Optional[str] = Field(default=None, description="HH:MM 24-hour local time of the anchored event, or null; never set without a date.")
    related_witness_keys: Optional[List[str]] = Field(default=None, description="Index-side attribution of which witness accounts the fact bears on; not a corroboration verdict.")


class ExhibitSnapshot(BaseModel):
    title: str = Field(min_length=1, description="Short English description taken from the filing description; descriptive only.")
    exhibit_date: str = Field(description="ISO civil date of the underlying document (America/New_York), not of its filing.")
    filed_date: str = Field(description="ISO civil date the exhibit was filed with the tribunal, as recorded on the hearing docket.")
    filing_reference: str = Field(min_length=1, description="Opaque hearing-event reference supplied by the docket when the exhibit was filed.")
    filed_by: str = Field(min_length=1, description="Informational copy of the docket's filer string.")
    topic_codes: List[str] = Field(description="Non-empty subset of SAFETY, DISCIPLINE, POLICY, RECORDING.")
    supported_facts: List[SupportedFact] = Field(description="Ordered facts the exhibit supports; the units a brief sentence cites.")
    status: Literal["ACTIVE", "WITHDRAWN"] = Field(default="ACTIVE", description="Index-side effectiveness downstream reads.")


class Exhibit(BaseModel):
    exhibit_key: str = Field(description="Closed key E-01 through E-12, zero-padded.")
    case_key: str = Field(default=CASE_KEY, description="Always ARB-2026-014; this member indexes one case only.")
    title: str = Field(min_length=1)
    exhibit_date: str
    filed_date: str
    filing_reference: str = Field(min_length=1)
    filed_by: str = Field(min_length=1)
    topic_codes: List[str]
    supported_facts: List[SupportedFact]
    status: Literal["ACTIVE", "WITHDRAWN"] = "ACTIVE"
    revision_number: int = Field(default=1, ge=1)
    recorded_at: str


class ExhibitRevision(BaseModel):
    exhibit_key: str
    revision_number: int = Field(ge=1)
    change_type: Literal[
        "INDEXED",
        "TAGS_AMENDED",
        "FACTS_AMENDED",
        "DATES_CORRECTED",
        "REFERENCE_CORRECTED",
        "WITHDRAWN",
        "REINSTATED",
    ]
    reason: Optional[str] = None
    recorded_at: str
    effective_from: str
    effective_to: Optional[str] = None
    superseded_by_revision_number: Optional[int] = None
    actor: str = ACTOR
    snapshot: ExhibitSnapshot


_OPENING_ROWS: List[Dict[str, Any]] = [
    {
        "exhibit_key": "E-01",
        "title": "Yard movement incident report",
        "exhibit_date": "2026-05-28",
        "filed_date": "2026-07-06",
        "filing_reference": "EV-2026-07-06-001",
        "filed_by": "Tidewater Transit Authority",
        "topic_codes": ["SAFETY", "DISCIPLINE"],
        "facts": [("F-01", "Incident report records the track-equipment movement beginning at 14:12.", "2026-05-28", "14:12", ["W-02"])],
    },
    {
        "exhibit_key": "E-02",
        "title": "Notice of discipline to T. Marlowe",
        "exhibit_date": "2026-06-03",
        "filed_date": "2026-07-06",
        "filing_reference": "EV-2026-07-06-002",
        "filed_by": "Tidewater Transit Authority",
        "topic_codes": ["DISCIPLINE"],
        "facts": [("F-01", "Notice records discipline issued to T. Marlowe on 2026-06-03.", "2026-06-03", None, ["W-01"])],
    },
    {
        "exhibit_key": "E-03",
        "title": "Local 218 grievance filing",
        "exhibit_date": "2026-06-10",
        "filed_date": "2026-07-06",
        "filing_reference": "EV-2026-07-06-003",
        "filed_by": "Local 218",
        "topic_codes": ["DISCIPLINE"],
        "facts": [("F-01", "Grievance filing contests the 2026-06-03 discipline of T. Marlowe.", "2026-06-10", None, ["W-01"])],
    },
    {
        "exhibit_key": "E-04",
        "title": "Yard operating rule on movement clearance",
        "exhibit_date": "2026-05-15",
        "filed_date": "2026-07-06",
        "filing_reference": "EV-2026-07-06-004",
        "filed_by": "Tidewater Transit Authority",
        "topic_codes": ["POLICY"],
        "facts": [("F-01", "Rule requires dispatcher clearance before any track-equipment movement.", None, None, None)],
    },
    {
        "exhibit_key": "E-05",
        "title": "Hollis Yard radio log",
        "exhibit_date": "2026-05-28",
        "filed_date": "2026-07-13",
        "filing_reference": "EV-2026-07-13-002",
        "filed_by": "Tidewater Transit Authority",
        "topic_codes": ["SAFETY"],
        "facts": [("F-01", "Radio log records supervisor contact at 14:20 on 2026-05-28.", "2026-05-28", "14:20", ["W-03"])],
    },
    {
        "exhibit_key": "E-06",
        "title": "Work-stop authorization",
        "exhibit_date": "2026-05-28",
        "filed_date": "2026-07-13",
        "filing_reference": "EV-2026-07-13-003",
        "filed_by": "Tidewater Transit Authority",
        "topic_codes": ["SAFETY", "POLICY"],
        "facts": [("F-01", "Work-stop authorization records work stopped at 14:35 pending review.", "2026-05-28", "14:35", ["W-01"])],
    },
    {
        "exhibit_key": "E-07",
        "title": "Dispatcher shift roster",
        "exhibit_date": "2026-05-28",
        "filed_date": "2026-07-14",
        "filing_reference": "EV-2026-07-14-001",
        "filed_by": "Tidewater Transit Authority",
        "topic_codes": ["RECORDING"],
        "facts": [("F-01", "Roster shows the Hollis Yard dispatcher on duty for the 14:00-22:00 shift on 2026-05-28.", "2026-05-28", None, ["W-02"])],
    },
    {
        "exhibit_key": "E-08",
        "title": "Track-equipment certification record",
        "exhibit_date": "2026-02-11",
        "filed_date": "2026-07-06",
        "filing_reference": "EV-2026-07-06-005",
        "filed_by": "Tidewater Transit Authority",
        "topic_codes": ["POLICY"],
        "facts": [("F-01", "Certification record shows T. Marlowe certified on track equipment for 2026.", "2026-02-11", None, ["W-01"])],
    },
    {
        "exhibit_key": "E-09",
        "title": "Yard bulletin 2026-04 on radio check-in",
        "exhibit_date": "2026-04-02",
        "filed_date": "2026-07-07",
        "filing_reference": "EV-2026-07-07-001",
        "filed_by": "Tidewater Transit Authority",
        "topic_codes": ["POLICY", "SAFETY"],
        "facts": [("F-01", "Yard bulletin requires radio check-in on entering the yard.", None, None, None)],
    },
    {
        "exhibit_key": "E-10",
        "title": "Timekeeping extract, Hollis Yard",
        "exhibit_date": "2026-05-28",
        "filed_date": "2026-07-14",
        "filing_reference": "EV-2026-07-14-002",
        "filed_by": "Local 218",
        "topic_codes": ["RECORDING"],
        "facts": [("F-01", "Timekeeping extract records T. Marlowe clocked in at 13:58 on 2026-05-28.", "2026-05-28", "13:58", ["W-01"])],
    },
    {
        "exhibit_key": "E-11",
        "title": "Audio capture of yard radio channel 2",
        "exhibit_date": "2026-05-28",
        "filed_date": "2026-07-14",
        "filing_reference": "EV-2026-07-14-003",
        "filed_by": "Local 218",
        "topic_codes": ["RECORDING", "SAFETY"],
        "facts": [("F-01", "Audio capture holds yard radio channel 2 traffic between 14:00 and 14:40 on 2026-05-28.", "2026-05-28", None, ["W-02", "W-03"])],
    },
    {
        "exhibit_key": "E-12",
        "title": "Yard-log extract, Hollis Yard, 2026-05-28 14:05",
        "exhibit_date": "2026-05-28",
        "filed_date": "2026-07-17",
        "filing_reference": "EV-2026-07-17-003",
        "filed_by": "Local 218",
        "topic_codes": ["SAFETY", "RECORDING"],
        "facts": [("F-01", "Yard log records the shift-handover entry at 14:05.", "2026-05-28", "14:05", ["W-01"])],
    },
]

EXHIBIT_KEYS: List[str] = [row["exhibit_key"] for row in _OPENING_ROWS]
EXHIBIT_KEY_SET = set(EXHIBIT_KEYS)


def _opening_recorded_at(row: Dict[str, Any]) -> str:
    return row["filed_date"] + "T18:00:00Z"


def _opening_snapshot(row: Dict[str, Any]) -> ExhibitSnapshot:
    facts: List[SupportedFact] = []
    for fact_id, statement, anchor_date, anchor_time, witness_keys in row["facts"]:
        facts.append(
            SupportedFact(
                fact_id=fact_id,
                statement=statement,
                anchor_local_date=anchor_date,
                anchor_local_time=anchor_time,
                related_witness_keys=(list(witness_keys) if witness_keys is not None else None),
            )
        )
    return ExhibitSnapshot(
        title=row["title"],
        exhibit_date=row["exhibit_date"],
        filed_date=row["filed_date"],
        filing_reference=row["filing_reference"],
        filed_by=row["filed_by"],
        topic_codes=list(row["topic_codes"]),
        supported_facts=facts,
        status="ACTIVE",
    )


def _exhibit_row(key: str, snap: ExhibitSnapshot, revision_number: int, recorded_at: str) -> Exhibit:
    return Exhibit(
        exhibit_key=key,
        case_key=CASE_KEY,
        title=snap.title,
        exhibit_date=snap.exhibit_date,
        filed_date=snap.filed_date,
        filing_reference=snap.filing_reference,
        filed_by=snap.filed_by,
        topic_codes=list(snap.topic_codes),
        supported_facts=[fact.model_copy(deep=True) for fact in snap.supported_facts],
        status=snap.status,
        revision_number=revision_number,
        recorded_at=recorded_at,
    )


def _default_exhibits() -> Dict[str, Exhibit]:
    out: Dict[str, Exhibit] = {}
    for row in _OPENING_ROWS:
        snap = _opening_snapshot(row)
        out[row["exhibit_key"]] = _exhibit_row(row["exhibit_key"], snap, 1, _opening_recorded_at(row))
    return out


def _default_revisions() -> Dict[str, List[ExhibitRevision]]:
    out: Dict[str, List[ExhibitRevision]] = {}
    for row in _OPENING_ROWS:
        snap = _opening_snapshot(row)
        stamp = _opening_recorded_at(row)
        out[row["exhibit_key"]] = [
            ExhibitRevision(
                exhibit_key=row["exhibit_key"],
                revision_number=1,
                change_type="INDEXED",
                reason=None,
                recorded_at=stamp,
                effective_from=stamp,
                effective_to=None,
                superseded_by_revision_number=None,
                actor=ACTOR,
                snapshot=snap,
            )
        ]
    return out


class MainModel(BaseModel):
    case_key: str = Field(default=CASE_KEY, description="The single arbitration case this index serves.")
    current_time: str = Field(default=OPENING_INSTANT, description="Runtime-owned UTC instant tools stamp new revisions with; never a second stored date.")
    exhibits: Dict[str, Exhibit] = Field(default_factory=_default_exhibits, description="Tagged exhibit index keyed by exhibit_key, mirroring each exhibit's current revision.")
    revisions: Dict[str, List[ExhibitRevision]] = Field(default_factory=_default_revisions, description="Append-only revision history per exhibit_key; exactly one revision per exhibit has effective_to null.")


def _snapshot_ok(key: str, row: Dict[str, Any]) -> None:
    codes = row.get("topic_codes")
    if not isinstance(codes, list) or not codes:
        raise ValueError("BriefTags: exhibit '" + key + "' topic_codes must be a non-empty array drawn from SAFETY, DISCIPLINE, POLICY, RECORDING.")
    for code in codes:
        if code not in TOPIC_CODE_SET:
            raise ValueError("BriefTags: exhibit '" + key + "' carries topic code '" + str(code) + "', which is not in the closed catalog SAFETY, DISCIPLINE, POLICY, RECORDING.")
    if row.get("status") not in ("ACTIVE", "WITHDRAWN"):
        raise ValueError("BriefTags: exhibit '" + key + "' status must be ACTIVE or WITHDRAWN, not '" + str(row.get("status")) + "'.")
    if not _is_strict_date(row.get("exhibit_date")) or not _is_strict_date(row.get("filed_date")):
        raise ValueError("BriefTags: exhibit '" + key + "' exhibit_date and filed_date must be ISO YYYY-MM-DD civil dates; got '" + str(row.get("exhibit_date")) + "' and '" + str(row.get("filed_date")) + "'.")
    if row["exhibit_date"] > row["filed_date"]:
        raise ValueError("BriefTags: exhibit '" + key + "' exhibit_date " + row["exhibit_date"] + " is later than filed_date " + row["filed_date"] + "; the document cannot postdate its filing.")
    facts = row.get("supported_facts")
    if not isinstance(facts, list) or not facts:
        raise ValueError("BriefTags: exhibit '" + key + "' supported_facts must be a non-empty array of fact objects.")
    seen: List[str] = []
    for fact in facts:
        fact_id = fact.get("fact_id")
        if not isinstance(fact_id, str) or not fact_id.strip():
            raise ValueError("BriefTags: exhibit '" + key + "' has a supported fact with a blank fact_id; give each fact a stable non-blank fact_id.")
        if fact_id in seen:
            raise ValueError("BriefTags: exhibit '" + key + "' repeats fact_id '" + fact_id + "'; fact_id must be unique within an exhibit revision.")
        seen.append(fact_id)
        anchor_date = fact.get("anchor_local_date")
        anchor_time = fact.get("anchor_local_time")
        if anchor_date is not None and not _is_strict_date(anchor_date):
            raise ValueError("BriefTags: exhibit '" + key + "' fact '" + fact_id + "' anchor_local_date must be an ISO YYYY-MM-DD date or null.")
        if anchor_time is not None and not _TIME_RE.match(str(anchor_time)):
            raise ValueError("BriefTags: exhibit '" + key + "' fact '" + fact_id + "' anchor_local_time must be HH:MM 24-hour local time or null.")
        if anchor_time is not None and anchor_date is None:
            raise ValueError("BriefTags: exhibit '" + key + "' fact '" + fact_id + "' sets anchor_local_time without anchor_local_date.")
        witness_keys = fact.get("related_witness_keys")
        if witness_keys is not None:
            if not isinstance(witness_keys, list):
                raise ValueError("BriefTags: exhibit '" + key + "' fact '" + fact_id + "' related_witness_keys must be an array of W-01..W-05 or null.")
            for witness in witness_keys:
                if witness not in WITNESS_KEY_SET:
                    raise ValueError("BriefTags: exhibit '" + key + "' fact '" + fact_id + "' references witness key '" + str(witness) + "'; only W-01 through W-05 exist.")


AUTHORING_POLICY = {
    "seed": ["/exhibits", "/revisions"],
    "advance": [],
    "protected": ["/exhibits/*/exhibit_key", "/exhibits/*/case_key"],
    "collections": {"/exhibits": {"key": "exhibit_key"}},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for operator-authored Seed and Advance edits of this member."""
    exhibits = after.get("exhibits") or {}
    revisions = after.get("revisions") or {}
    if set(exhibits) != set(revisions):
        raise ValueError("BriefTags: '/exhibits' and '/revisions' must cover the same exhibit keys; every exhibit needs a matching revision history keyed by exhibit_key.")
    before_exhibits = before.get("exhibits") or {}
    before_revisions = before.get("revisions") or {}
    for key in sorted(exhibits):
        row = exhibits[key]
        if key not in EXHIBIT_KEY_SET:
            raise ValueError("BriefTags: exhibit '" + key + "' is outside the closed key set E-01 through E-12.")
        if row.get("exhibit_key") != key:
            raise ValueError("BriefTags: exhibit '" + key + "' stores exhibit_key '" + str(row.get("exhibit_key")) + "'; the dictionary key and exhibit_key must match.")
        if row.get("case_key") != CASE_KEY:
            raise ValueError("BriefTags: exhibit '" + key + "' has case_key '" + str(row.get("case_key")) + "'; only " + CASE_KEY + " is indexed here.")
        _snapshot_ok(key, row)
        revs = revisions.get(key) or []
        if not revs:
            raise ValueError("BriefTags: exhibit '" + key + "' has no revision rows; revision 1 must exist and stay readable.")
        numbers = [rev.get("revision_number") for rev in revs]
        if numbers != list(range(1, len(revs) + 1)):
            raise ValueError("BriefTags: exhibit '" + key + "' revision numbers " + str(numbers) + " must run 1..n without gaps.")
        current: Optional[int] = None
        for rev in revs:
            if rev.get("exhibit_key") != key:
                raise ValueError("BriefTags: a revision under exhibit '" + key + "' stores exhibit_key '" + str(rev.get("exhibit_key")) + "'.")
            if rev.get("effective_to") is None:
                if current is not None:
                    raise ValueError("BriefTags: exhibit '" + key + "' has more than one revision with effective_to null (revisions " + str(current) + " and " + str(rev.get("revision_number")) + "); exactly one revision is current.")
                current = rev.get("revision_number")
        if current != row.get("revision_number"):
            raise ValueError("BriefTags: exhibit '" + key + "' revision_number " + str(row.get("revision_number")) + " must equal the current revision with effective_to null (" + str(current) + ").")
        current_snap = {}
        for rev in revs:
            if rev.get("revision_number") == current:
                current_snap = rev.get("snapshot") or {}
        for field in ("title", "exhibit_date", "filed_date", "filing_reference", "filed_by", "topic_codes", "supported_facts", "status"):
            if _canon(current_snap.get(field)) != _canon(row.get(field)):
                raise ValueError("BriefTags: exhibit '" + key + "' field '" + field + "' does not match its current revision " + str(current) + " snapshot; append a revision rather than editing the exhibit row.")
        for old in before_revisions.get(key, []) or []:
            match = None
            for rev in revs:
                if rev.get("revision_number") == old.get("revision_number"):
                    match = rev
            if match is None:
                raise ValueError("BriefTags: exhibit '" + key + "' revision " + str(old.get("revision_number")) + " was removed; revision history is append-only.")
            old_cmp, new_cmp = dict(old), dict(match)
            if old.get("effective_to") is None:
                for side in (old_cmp, new_cmp):
                    side.pop("effective_to", None)
                    side.pop("superseded_by_revision_number", None)
            if _canon(old_cmp) != _canon(new_cmp):
                raise ValueError("BriefTags: exhibit '" + key + "' revision " + str(old.get("revision_number")) + " was edited; retired revisions are immutable, append a new revision instead.")
        if key in before_exhibits and before_exhibits[key].get("case_key") != row.get("case_key"):
            raise ValueError("BriefTags: exhibit '" + key + "' case_key is immutable.")


def _current_rev_of(revs: List[ExhibitRevision]) -> Optional[ExhibitRevision]:
    for rev in revs:
        if rev.effective_to is None:
            return rev
    return None


def _sorted_revisions(config: MainModel, key: str) -> List[ExhibitRevision]:
    return sorted(config.revisions.get(key, []), key=lambda rev: rev.revision_number)


def _current_revision(config: MainModel, key: str) -> ExhibitRevision:
    rev = _current_rev_of(_sorted_revisions(config, key))
    if rev is None:
        raise _Refusal("NO_CURRENT_REVISION", "Exhibit '" + key + "' has no current revision (every revision is closed); reseed its history.", "exhibit_key")
    return rev


def _current_revisions(config: MainModel) -> List[ExhibitRevision]:
    out: List[ExhibitRevision] = []
    for key in sorted(config.revisions):
        rev = _current_rev_of(_sorted_revisions(config, key))
        if rev is not None:
            out.append(rev)
    return out


def _check_exhibit_key(config: MainModel, key: str) -> None:
    if key not in EXHIBIT_KEY_SET:
        raise _Refusal("UNKNOWN_EXHIBIT_KEY", "Unknown exhibit key '" + key + "'. Valid keys: E-01 through E-12.", "exhibit_key")
    if not config.revisions.get(key):
        raise _Refusal("UNKNOWN_EXHIBIT_KEY", "Exhibit '" + key + "' is not indexed in " + CASE_KEY + ".", "exhibit_key")


def _revision_view(rev: ExhibitRevision, is_current: bool) -> Dict[str, Any]:
    snap = rev.snapshot
    return {
        "exhibit_key": rev.exhibit_key,
        "title": snap.title,
        "exhibit_date": snap.exhibit_date,
        "filed_date": snap.filed_date,
        "filing_reference": snap.filing_reference,
        "filed_by": snap.filed_by,
        "topic_codes": list(snap.topic_codes),
        "supported_facts": [fact.model_dump() for fact in snap.supported_facts],
        "status": snap.status,
        "revision_number": rev.revision_number,
        "recorded_at": rev.recorded_at,
        "change_type": rev.change_type,
        "reason": rev.reason,
        "effective_from": rev.effective_from,
        "effective_to": rev.effective_to,
        "superseded_by_revision_number": rev.superseded_by_revision_number,
        "is_current": is_current,
    }


def _history_row(rev: ExhibitRevision) -> Dict[str, Any]:
    return {
        "revision_number": rev.revision_number,
        "change_type": rev.change_type,
        "recorded_at": rev.recorded_at,
        "effective_from": rev.effective_from,
        "effective_to": rev.effective_to,
        "superseded_by_revision_number": rev.superseded_by_revision_number,
        "status": rev.snapshot.status,
        "reason": rev.reason,
        "filing_reference": rev.snapshot.filing_reference,
    }


def _search_item(rev: ExhibitRevision) -> Dict[str, Any]:
    snap = rev.snapshot
    return {
        "exhibit_key": rev.exhibit_key,
        "title": snap.title,
        "exhibit_date": snap.exhibit_date,
        "filed_date": snap.filed_date,
        "filing_reference": snap.filing_reference,
        "filed_by": snap.filed_by,
        "status": snap.status,
        "revision_number": rev.revision_number,
        "recorded_at": rev.recorded_at,
        "topic_codes": list(snap.topic_codes),
        "supported_facts": [fact.model_dump() for fact in snap.supported_facts],
    }


def _validate_facts(config: MainModel, key: str, raw: Any) -> List[SupportedFact]:
    if not isinstance(raw, list):
        raise _Refusal("INVALID_ARGUMENT", "supported_facts must be an array of fact objects.", "supported_facts")
    if not raw:
        raise _Refusal("EMPTY_FACT_LIST", "supported_facts must contain at least one fact; omit the parameter to keep the current list.", "supported_facts")
    revs = _sorted_revisions(config, key)
    current = _current_rev_of(revs)
    current_ids = set(fact.fact_id for fact in current.snapshot.supported_facts) if current else set()
    retired = set()
    for rev in revs:
        for fact in rev.snapshot.supported_facts:
            if fact.fact_id not in current_ids:
                retired.add(fact.fact_id)
    out: List[SupportedFact] = []
    seen: List[str] = []
    for item in raw:
        if not isinstance(item, dict):
            raise _Refusal("INVALID_ARGUMENT", "Each supported fact must be an object.", "supported_facts")
        fact_id = _require_nonblank(item.get("fact_id"), "supported_facts.fact_id")
        if fact_id in seen:
            raise _Refusal("DUPLICATE_FACT_ID", "fact_id '" + fact_id + "' appears more than once in supported_facts.", "supported_facts")
        seen.append(fact_id)
        if fact_id not in current_ids and fact_id in retired:
            raise _Refusal("RETIRED_FACT_ID", "fact_id '" + fact_id + "' was dropped in an earlier revision and may not be revived; use a new fact_id for new evidence.", "supported_facts")
        statement = _require_nonblank(item.get("statement"), "supported_facts.statement")
        anchor_date = item.get("anchor_local_date")
        anchor_date = None if anchor_date is None else _norm_date(anchor_date, "supported_facts.anchor_local_date")
        anchor_time = item.get("anchor_local_time")
        if anchor_time is not None:
            anchor_time = _require_str(anchor_time, "supported_facts.anchor_local_time").strip()
            if not _TIME_RE.match(anchor_time):
                raise _Refusal("INVALID_ANCHOR_TIME", "anchor_local_time '" + anchor_time + "' must be HH:MM 24-hour local time.", "supported_facts.anchor_local_time")
            if anchor_date is None:
                raise _Refusal("FACT_TIME_WITHOUT_DATE", "Fact '" + fact_id + "' sets anchor_local_time without anchor_local_date; a time anchor needs its date.", "supported_facts")
        witness_keys = item.get("related_witness_keys")
        if witness_keys is None:
            witness_list: Optional[List[str]] = None
        else:
            witness_list = _require_str_list(witness_keys, "supported_facts.related_witness_keys")
            for witness in witness_list:
                if witness not in WITNESS_KEY_SET:
                    raise _Refusal("UNKNOWN_WITNESS_KEY", "Unknown witness key '" + witness + "'. Valid keys: W-01, W-02, W-03, W-04, W-05.", "supported_facts.related_witness_keys")
            witness_list = list(dict.fromkeys(witness_list))
        out.append(
            SupportedFact(
                fact_id=fact_id,
                statement=statement,
                anchor_local_date=anchor_date,
                anchor_local_time=anchor_time,
                related_witness_keys=witness_list,
            )
        )
    return out


def _now_stamp(config: MainModel) -> str:
    return _stamp(_parse_instant(config.current_time))


def _ny_today(config: MainModel) -> str:
    return _parse_instant(config.current_time).astimezone(_local_zone()).date().isoformat()


def _install(env: "BriefTags", candidate: MainModel) -> None:
    env.config = MainModel.model_validate(candidate.model_dump())


class BriefTags:
    """Evidence-indexer workspace for the tagged exhibit index of ARB-2026-014."""

    def __init__(self, config: dict) -> None:
        self.config = MainModel(**config)

    @tool
    def list_topic_codes(self) -> Dict[str, Any]:
        """Read the closed evidence-topic catalog for ARB-2026-014.

        Call this before searching or tagging so a typo is never mistaken for a valid facet.
        Each row carries the code, its label, its definition, and the number of ACTIVE exhibit
        revisions currently carrying it; the catalog cannot be added to or renamed.

        Returns:
            Object with case_key, total (always 4) and topic_codes in the fixed order SAFETY,
            DISCIPLINE, POLICY, RECORDING, each with code, label, definition and
            active_exhibit_count recomputed from current ACTIVE exhibit revisions.
        """
        current = _current_revisions(self.config)
        rows: List[Dict[str, Any]] = []
        for entry in TOPIC_CATALOG:
            count = 0
            for rev in current:
                if rev.snapshot.status == "ACTIVE" and entry["code"] in rev.snapshot.topic_codes:
                    count += 1
            rows.append(
                {
                    "code": entry["code"],
                    "label": entry["label"],
                    "definition": entry["definition"],
                    "active_exhibit_count": count,
                }
            )
        return {"success": True, "case_key": CASE_KEY, "total": len(rows), "topic_codes": rows}

    @tool
    def search_exhibits(
        self,
        topic_codes: Optional[List[str]] = None,
        date_field: Literal["EXHIBIT_DATE", "FILED_DATE"] = "EXHIBIT_DATE",
        date_from: Optional[DateStr] = None,
        date_to: Optional[DateStr] = None,
        witness_keys: Optional[List[str]] = None,
        include_withdrawn: bool = False,
        cursor: Optional[str] = None,
        page_size: int = 20,
    ) -> Dict[str, Any]:
        """Search current exhibit revisions of ARB-2026-014 by topic code, date window and witness attribution.

        Read only. Filters combine with AND across parameters and any-of within a list, so
        topic_codes=[SAFETY, RECORDING] with a 2026-05-28..2026-06-30 window returns exhibits
        carrying either code whose chosen date falls inside the window. An unknown topic code or
        witness key is refused rather than returning an empty set, because an empty result would
        otherwise read as "no such evidence". Only the current revision of each exhibit is
        searched; WITHDRAWN exhibits need include_withdrawn=true and come back labelled.

        Args:
            topic_codes: Zero or more codes from the closed catalog (obtain them from
                list_topic_codes), any-of semantics. Omit for no topic filter.
            date_field: EXHIBIT_DATE (default, the document's own date) or FILED_DATE (the date it
                was filed with the tribunal).
            date_from: Inclusive lower bound as ISO YYYY-MM-DD, America/New_York civil date.
            date_to: Inclusive upper bound as ISO YYYY-MM-DD, America/New_York civil date.
            witness_keys: Zero or more keys W-01..W-05, matched against
                supported_facts[].related_witness_keys.
            include_withdrawn: false keeps only ACTIVE current revisions; true also returns
                WITHDRAWN ones labelled with their status.
            cursor: Opaque next_cursor from a previous response with the same filters.
            page_size: 1 to 100 items per page, default 20; it never changes total or facets.

        Returns:
            Object with case_key, total and facet_counts over the whole filtered set, page_size,
            next_cursor, and items carrying exhibit_key, exhibit_date, filed_date, filing_reference,
            status, revision_number and supported_facts (with anchors and witness links).
        """
        try:
            size = _require_int(page_size, "page_size")
            if size < 1 or size > 100:
                raise _Refusal("INVALID_PAGE_SIZE", "page_size must be between 1 and 100.", "page_size")
            field_name = _require_str(date_field, "date_field")
            if field_name not in ("EXHIBIT_DATE", "FILED_DATE"):
                raise _Refusal("INVALID_DATE_FIELD", "date_field must be EXHIBIT_DATE or FILED_DATE.", "date_field")
            codes = [] if topic_codes is None else _require_str_list(topic_codes, "topic_codes")
            for code in codes:
                if code not in TOPIC_CODE_SET:
                    raise _Refusal(
                        "UNKNOWN_TOPIC_CODE",
                        "Unknown topic code '" + code + "'. Valid codes: SAFETY, DISCIPLINE, POLICY, RECORDING.",
                        "topic_codes",
                    )
            keys = [] if witness_keys is None else _require_str_list(witness_keys, "witness_keys")
            for key in keys:
                if key not in WITNESS_KEY_SET:
                    raise _Refusal(
                        "UNKNOWN_WITNESS_KEY",
                        "Unknown witness key '" + key + "'. Valid keys: W-01, W-02, W-03, W-04, W-05.",
                        "witness_keys",
                    )
            lower = None if date_from is None else _norm_date(date_from, "date_from")
            upper = None if date_to is None else _norm_date(date_to, "date_to")
            if lower is not None and upper is not None and lower > upper:
                raise _Refusal("INVALID_DATE_WINDOW", "date_from (" + lower + ") is later than date_to (" + upper + ").", "date_from")
            withdrawn = _require_bool(include_withdrawn, "include_withdrawn")

            matched: List[ExhibitRevision] = []
            for rev in _current_revisions(self.config):
                snap = rev.snapshot
                if not withdrawn and snap.status != "ACTIVE":
                    continue
                if codes and not any(code in snap.topic_codes for code in codes):
                    continue
                if keys:
                    hit = False
                    for fact in snap.supported_facts:
                        if fact.related_witness_keys and any(key in fact.related_witness_keys for key in keys):
                            hit = True
                            break
                    if not hit:
                        continue
                value = snap.exhibit_date if field_name == "EXHIBIT_DATE" else snap.filed_date
                if lower is not None and value < lower:
                    continue
                if upper is not None and value > upper:
                    continue
                matched.append(rev)
            matched.sort(key=lambda rev: (rev.snapshot.exhibit_date, rev.exhibit_key))

            facet_counts: Dict[str, int] = {}
            for code in TOPIC_CODES:
                facet_counts[code] = sum(1 for rev in matched if code in rev.snapshot.topic_codes)

            fingerprint = _fingerprint(
                {
                    "topic_codes": sorted(set(codes)),
                    "date_field": field_name,
                    "date_from": lower,
                    "date_to": upper,
                    "witness_keys": sorted(set(keys)),
                    "include_withdrawn": withdrawn,
                }
            )
            offset = 0 if cursor is None else _decode_cursor(cursor, fingerprint)
            total = len(matched)
            page = matched[offset : offset + size]
            next_cursor = _encode_cursor(offset + size, fingerprint) if offset + size < total else None
            return {
                "success": True,
                "case_key": CASE_KEY,
                "date_field": field_name,
                "total": total,
                "facet_counts": facet_counts,
                "page_size": size,
                "next_cursor": next_cursor,
                "items": [_search_item(rev) for rev in page],
            }
        except _Refusal as exc:
            return _refusal(exc)

    @tool
    def get_exhibit(
        self,
        exhibit_key: str,
        revision_number: Optional[int] = None,
        include_history: bool = True,
    ) -> Dict[str, Any]:
        """Open one indexed exhibit of ARB-2026-014, current or historical, with its revision history.

        Read only. Without revision_number the current revision is returned with its full
        snapshot, so a brief sentence can cite the exhibit key, exhibit date, filing reference and
        anchored fact ids exactly. A historical revision comes back with is_current false,
        effective_to and superseded_by_revision_number, so retired or withdrawn index content is
        never mistaken for current truth.

        Args:
            exhibit_key: Closed key E-01 through E-12, from search_exhibits or a brief citation.
            revision_number: Specific revision to read (1 or higher) from a history array or a
                list_index_changes row. Omit for the current revision.
            include_history: When true (default) the response also carries a compact history array
                of every revision in revision order.

        Returns:
            Object with case_key and exhibit carrying title, dates, filing_reference, filed_by,
            topic_codes, supported_facts, status, revision_number, recorded_at, change_type,
            reason, effective_from, effective_to, superseded_by_revision_number and is_current;
            plus history when requested.
        """
        try:
            key = _require_str(exhibit_key, "exhibit_key")
            _check_exhibit_key(self.config, key)
            history = _require_bool(include_history, "include_history")
            revs = _sorted_revisions(self.config, key)
            current = _current_rev_of(revs)
            current_number = current.revision_number if current is not None else -1
            if revision_number is None:
                if current is None:
                    raise _Refusal("NO_CURRENT_REVISION", "Exhibit '" + key + "' has no current revision.", "exhibit_key")
                target = current
            else:
                number = _require_int(revision_number, "revision_number")
                found = [rev for rev in revs if rev.revision_number == number]
                if not found:
                    raise _Refusal(
                        "REVISION_NOT_FOUND",
                        "Exhibit " + key + " has no revision " + str(number) + "; current revision is " + str(current_number) + ".",
                        "revision_number",
                    )
                target = found[0]
            payload: Dict[str, Any] = {
                "success": True,
                "case_key": CASE_KEY,
                "exhibit": _revision_view(target, target.revision_number == current_number),
            }
            if history:
                payload["history"] = [_history_row(rev) for rev in revs]
                payload["current_revision_number"] = current_number
            return payload
        except _Refusal as exc:
            return _refusal(exc)

    @tool
    def amend_exhibit(
        self,
        exhibit_key: str,
        reason: str,
        add_topic_codes: Optional[List[str]] = None,
        remove_topic_codes: Optional[List[str]] = None,
        supported_facts: Optional[List[Dict[str, Union[str, List[str], None]]]] = None,
        exhibit_date: Optional[DateStr] = None,
        filed_date: Optional[DateStr] = None,
        filing_reference: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Correct an active exhibit's tags, cited facts, dates or docket reference as one new revision.

        Writes exactly one revision: the prior revision is closed with effective_to and a
        superseding pointer and stays readable through get_exhibit. Any refusal stores nothing and
        leaves the prior revision current. The exhibit's current revision must be ACTIVE; when the
        current revision is already WITHDRAWN, reinstate it with change_exhibit_status first.
        A fact_id reworded in supported_facts keeps its identity; a dropped fact_id is retired for
        good and may not be revived.

        Args:
            exhibit_key: Closed key E-01 through E-12 being corrected.
            reason: Required non-blank explanation stored on the new revision.
            add_topic_codes: Codes from SAFETY, DISCIPLINE, POLICY, RECORDING to add; applied
                before removals. An unknown code is refused.
            remove_topic_codes: Codes to drop; removing one the exhibit does not carry has no
                effect. A net result of zero codes is refused.
            supported_facts: Whole-list replacement of cited facts. Each item takes fact_id
                (non-blank, unique in the list), statement (non-blank), anchor_local_date
                (YYYY-MM-DD or null), anchor_local_time (HH:MM or null, only with a date) and
                related_witness_keys (W-01..W-05 array or null). Omit to leave facts untouched.
            exhibit_date: Corrected ISO YYYY-MM-DD document date; not later than filed_date.
            filed_date: Corrected ISO YYYY-MM-DD filing date; not before exhibit_date and not later
                than today's America/New_York civil date at current_time.
            filing_reference: Corrected opaque docket event reference, stored verbatim.

        Returns:
            Object with case_key, previous_revision_number and exhibit holding the new current
            snapshot: exhibit_key, title, dates, filing_reference, filed_by, topic_codes,
            supported_facts, status, revision_number, recorded_at, change_type, reason,
            effective_from and is_current true.
        """
        try:
            key = _require_str(exhibit_key, "exhibit_key")
            _check_exhibit_key(self.config, key)
            why = _require_nonblank(reason, "reason")
            current = _current_revision(self.config, key)
            current_snap = current.snapshot
            if current_snap.status != "ACTIVE":
                raise _Refusal(
                    "EXHIBIT_WITHDRAWN",
                    "Exhibit " + key + " is WITHDRAWN at revision " + str(current.revision_number) + "; reinstate it with change_exhibit_status before amending.",
                    "exhibit_key",
                )
            adds = [] if add_topic_codes is None else _require_str_list(add_topic_codes, "add_topic_codes")
            rems = [] if remove_topic_codes is None else _require_str_list(remove_topic_codes, "remove_topic_codes")
            for code in adds + rems:
                if code not in TOPIC_CODE_SET:
                    raise _Refusal(
                        "UNKNOWN_TOPIC_CODE",
                        "Unknown topic code '" + code + "'. Valid codes: SAFETY, DISCIPLINE, POLICY, RECORDING.",
                        "add_topic_codes" if code in adds else "remove_topic_codes",
                    )
            codes = list(current_snap.topic_codes)
            for code in adds:
                if code not in codes:
                    codes.append(code)
            for code in rems:
                if code in codes:
                    codes.remove(code)
            if not codes:
                raise _Refusal(
                    "EMPTY_TOPIC_SET",
                    "The amendment would leave exhibit " + key + " with no topic code; keep at least one of SAFETY, DISCIPLINE, POLICY, RECORDING.",
                    "remove_topic_codes",
                )
            new_exhibit_date = current_snap.exhibit_date if exhibit_date is None else _norm_date(exhibit_date, "exhibit_date")
            new_filed_date = current_snap.filed_date if filed_date is None else _norm_date(filed_date, "filed_date")
            if new_exhibit_date > new_filed_date:
                raise _Refusal(
                    "DATE_ORDER_INVALID",
                    "exhibit_date (" + new_exhibit_date + ") must not be later than filed_date (" + new_filed_date + ").",
                    "exhibit_date",
                )
            today = _ny_today(self.config)
            if new_filed_date > today:
                raise _Refusal(
                    "FUTURE_FILED_DATE",
                    "filed_date (" + new_filed_date + ") is later than the current America/New_York civil date (" + today + ").",
                    "filed_date",
                )
            if filing_reference is None:
                new_reference = current_snap.filing_reference
            else:
                new_reference = _require_nonblank(filing_reference, "filing_reference")
            if supported_facts is None:
                new_facts = [fact.model_copy(deep=True) for fact in current_snap.supported_facts]
            else:
                new_facts = _validate_facts(self.config, key, supported_facts)
            candidate_snap = ExhibitSnapshot(
                title=current_snap.title,
                exhibit_date=new_exhibit_date,
                filed_date=new_filed_date,
                filing_reference=new_reference,
                filed_by=current_snap.filed_by,
                topic_codes=codes,
                supported_facts=new_facts,
                status="ACTIVE",
            )
            if candidate_snap.model_dump() == current_snap.model_dump():
                raise _Refusal(
                    "NO_CHANGE",
                    "The requested amendment leaves exhibit " + key + " identical to revision " + str(current.revision_number) + "; change a tag, fact, date or reference.",
                    "exhibit_key",
                )
            if new_exhibit_date != current_snap.exhibit_date or new_filed_date != current_snap.filed_date:
                change_type = "DATES_CORRECTED"
            elif new_reference != current_snap.filing_reference:
                change_type = "REFERENCE_CORRECTED"
            elif codes != list(current_snap.topic_codes):
                change_type = "TAGS_AMENDED"
            else:
                change_type = "FACTS_AMENDED"
            now = _now_stamp(self.config)
            new_number = current.revision_number + 1
            candidate_state = self.config.model_copy(deep=True)
            prior = None
            for rev in candidate_state.revisions[key]:
                if rev.revision_number == current.revision_number:
                    prior = rev
            if prior is None:
                raise _Refusal("NO_CURRENT_REVISION", "Exhibit '" + key + "' lost its current revision while amending.", "exhibit_key")
            prior.effective_to = now
            prior.superseded_by_revision_number = new_number
            new_rev = ExhibitRevision(
                exhibit_key=key,
                revision_number=new_number,
                change_type=change_type,
                reason=why,
                recorded_at=now,
                effective_from=now,
                effective_to=None,
                superseded_by_revision_number=None,
                actor=ACTOR,
                snapshot=candidate_snap,
            )
            candidate_state.revisions[key] = sorted(
                list(candidate_state.revisions[key]) + [new_rev], key=lambda rev: rev.revision_number
            )
            candidate_state.exhibits[key] = _exhibit_row(key, candidate_snap, new_number, now)
            _install(self, candidate_state)
            stored = _current_revision(self.config, key)
            return {
                "success": True,
                "case_key": CASE_KEY,
                "previous_revision_number": current.revision_number,
                "exhibit": _revision_view(stored, True),
            }
        except _Refusal as exc:
            return _refusal(exc)

    @tool
    def change_exhibit_status(
        self,
        exhibit_key: str,
        status: Literal["ACTIVE", "WITHDRAWN"],
        filing_reference: str,
        reason: str,
    ) -> Dict[str, Any]:
        """Withdraw an exhibit from active retrieval, or reinstate a withdrawn one, on a docket event.

        Writes exactly one revision and never rewrites the withdrawn revision: WITHDRAWN removes the
        exhibit from default search and from the topic facet counts while every revision stays
        readable, and ACTIVE reinstates it with change_type REINSTATED. Both transitions store the
        supplied docket reference and reason, so downstream reads an explicit index-side
        effectiveness decision rather than inferring one from a filing. Refusals store nothing.

        Args:
            exhibit_key: Closed key E-01 through E-12 whose effectiveness is changing.
            status: WITHDRAWN to remove the exhibit from active retrieval, ACTIVE to reinstate it;
                must differ from the current status.
            filing_reference: Non-blank opaque docket event reference that lodges the withdrawal or
                the re-filing, obtained from the hearing clerk's stream and stored verbatim.
            reason: Required non-blank explanation stored on the new revision.

        Returns:
            Object with case_key, previous_revision_number and exhibit holding the new current
            snapshot with its status, revision_number, recorded_at, change_type, reason,
            filing_reference, effective_from and is_current true.
        """
        try:
            key = _require_str(exhibit_key, "exhibit_key")
            _check_exhibit_key(self.config, key)
            target = _require_str(status, "status")
            if target not in ("ACTIVE", "WITHDRAWN"):
                raise _Refusal("INVALID_STATUS", "status must be ACTIVE or WITHDRAWN.", "status")
            reference = _require_nonblank(filing_reference, "filing_reference")
            why = _require_nonblank(reason, "reason")
            current = _current_revision(self.config, key)
            if current.snapshot.status == target:
                other = "WITHDRAWN" if target == "ACTIVE" else "ACTIVE"
                raise _Refusal(
                    "STATUS_UNCHANGED",
                    "Exhibit " + key + " is already " + target + "; use status " + other + " to change its effectiveness.",
                    "status",
                )
            candidate_snap = current.snapshot.model_copy(deep=True)
            candidate_snap.status = target
            candidate_snap.filing_reference = reference
            change_type = "WITHDRAWN" if target == "WITHDRAWN" else "REINSTATED"
            now = _now_stamp(self.config)
            new_number = current.revision_number + 1
            candidate_state = self.config.model_copy(deep=True)
            prior = None
            for rev in candidate_state.revisions[key]:
                if rev.revision_number == current.revision_number:
                    prior = rev
            if prior is None:
                raise _Refusal("NO_CURRENT_REVISION", "Exhibit '" + key + "' lost its current revision while changing status.", "exhibit_key")
            prior.effective_to = now
            prior.superseded_by_revision_number = new_number
            new_rev = ExhibitRevision(
                exhibit_key=key,
                revision_number=new_number,
                change_type=change_type,
                reason=why,
                recorded_at=now,
                effective_from=now,
                effective_to=None,
                superseded_by_revision_number=None,
                actor=ACTOR,
                snapshot=candidate_snap,
            )
            candidate_state.revisions[key] = sorted(
                list(candidate_state.revisions[key]) + [new_rev], key=lambda rev: rev.revision_number
            )
            candidate_state.exhibits[key] = _exhibit_row(key, candidate_snap, new_number, now)
            _install(self, candidate_state)
            stored = _current_revision(self.config, key)
            return {
                "success": True,
                "case_key": CASE_KEY,
                "previous_revision_number": current.revision_number,
                "exhibit": _revision_view(stored, True),
            }
        except _Refusal as exc:
            return _refusal(exc)

    @tool
    def list_index_changes(
        self,
        since: DateTimeStr,
        until: Optional[DateTimeStr] = None,
        exhibit_key: Optional[str] = None,
        cursor: Optional[str] = None,
        page_size: int = 20,
    ) -> Dict[str, Any]:
        """Read the dated change feed of accepted exhibit revisions for ARB-2026-014.

        Read only. A reviewer or case manager can tell whether the exhibit index moved after a brief
        revision or check run was accepted by comparing this feed's recorded_at values with that
        instant; the indexer can audit its own corrections. Both bounds are inclusive, an exhibit's
        original INDEXED revision appears in the feed, and a refused write leaves no row.

        Args:
            since: Required inclusive lower bound as an ISO 8601 instant with Z or offset, e.g.
                2026-07-16T00:00:00Z.
            until: Optional inclusive upper bound as an ISO 8601 instant.
            exhibit_key: Optional restriction to one closed key E-01 through E-12.
            cursor: Opaque next_cursor from a previous response with the same filters.
            page_size: 1 to 100 rows per page, default 20; it never changes total.

        Returns:
            Object with case_key, total over the whole matching feed, page_size, next_cursor, and
            changes ordered by recorded_at then exhibit_key then revision_number, each carrying
            exhibit_key, revision_number, change_type, status, recorded_at, reason and
            filing_reference.
        """
        try:
            since_dt = _parse_instant(since, "since")
            until_dt = None if until is None else _parse_instant(until, "until")
            if until_dt is not None and since_dt > until_dt:
                raise _Refusal(
                    "INVALID_TIME_WINDOW",
                    "since (" + _stamp(since_dt) + ") is later than until (" + _stamp(until_dt) + ").",
                    "since",
                )
            key_filter = None
            if exhibit_key is not None:
                key_filter = _require_str(exhibit_key, "exhibit_key")
                if key_filter not in EXHIBIT_KEY_SET:
                    raise _Refusal("UNKNOWN_EXHIBIT_KEY", "Unknown exhibit key '" + key_filter + "'. Valid keys: E-01 through E-12.", "exhibit_key")
            size = _require_int(page_size, "page_size")
            if size < 1 or size > 100:
                raise _Refusal("INVALID_PAGE_SIZE", "page_size must be between 1 and 100.", "page_size")
            rows: List[Any] = []
            for ex_key in sorted(self.config.revisions):
                if key_filter is not None and ex_key != key_filter:
                    continue
                for rev in _sorted_revisions(self.config, ex_key):
                    moment = _parse_instant(rev.recorded_at, "recorded_at")
                    if moment < since_dt:
                        continue
                    if until_dt is not None and moment > until_dt:
                        continue
                    rows.append((moment, ex_key, rev))
            rows.sort(key=lambda row: (row[0], row[1], row[2].revision_number))
            fingerprint = _fingerprint(
                {
                    "since": _stamp(since_dt),
                    "until": None if until_dt is None else _stamp(until_dt),
                    "exhibit_key": key_filter,
                }
            )
            offset = 0 if cursor is None else _decode_cursor(cursor, fingerprint)
            total = len(rows)
            page = rows[offset : offset + size]
            next_cursor = _encode_cursor(offset + size, fingerprint) if offset + size < total else None
            changes: List[Dict[str, Any]] = []
            for _moment, ex_key, rev in page:
                changes.append(
                    {
                        "exhibit_key": ex_key,
                        "revision_number": rev.revision_number,
                        "change_type": rev.change_type,
                        "status": rev.snapshot.status,
                        "recorded_at": rev.recorded_at,
                        "reason": rev.reason,
                        "filing_reference": rev.snapshot.filing_reference,
                    }
                )
            return {
                "success": True,
                "case_key": CASE_KEY,
                "total": total,
                "page_size": size,
                "next_cursor": next_cursor,
                "changes": changes,
            }
        except _Refusal as exc:
            return _refusal(exc)

    # --- tools ---


DATABASE_SCHEMA = [SupportedFact, ExhibitSnapshot, Exhibit, ExhibitRevision, MainModel]
TOOL_CLASS = BriefTags
