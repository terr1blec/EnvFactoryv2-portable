from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime, timezone, timedelta
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

STUDY_CASE = "CVT-2026-07"
FORM_REFERENCE = "F-CVT26-RIDER"
FORM_TITLE = "Summer 2026 Rider Survey — rider intercept form"
SITE_CODES = [f"S{n:02d}" for n in range(1, 13)]
QUESTION_SCOPE = [f"Q{n}" for n in range(1, 9)]
BRIEF_VERSION = "2"
FIELDWORK_START = "2026-07-06"
FIELDWORK_END = "2026-07-17"
PACIFIC = timezone(timedelta(hours=-7))
WITHDRAWAL_REASONS = [
    "RESPONDENT_REQUEST",
    "PRIVACY_REQUEST",
    "DUPLICATE_HOUSEHOLD",
    "RECORDED_IN_ERROR",
]
EXCLUSION_REASONS = [
    "OUT_OF_WINDOW",
    "SITE_OUT_OF_SCOPE",
    "INCOMPLETE",
    "DUPLICATE",
    "TEST_ENTRY",
    "INELIGIBLE_RESPONDENT",
]
INSTRUCTION_CHANNELS = ["PHONE", "EMAIL", "IN_PERSON", "WEB_FORM"]
EVENT_TYPES = [
    "RECORDED",
    "CORRECTED",
    "WITHDRAWN",
    "WITHDRAWAL_CORRECTED",
    "EXCLUDED",
]
USABILITY_STATUSES = ["USABLE", "WITHDRAWN", "EXCLUDED"]
QUESTION_TYPES = ["SINGLE_ANSWER", "SCALE", "TEXT"]
FORM_VERSION_STATUSES = ["DRAFT", "PUBLISHED", "RETIRED"]
SET_STATUSES = ["CURRENT", "SUPERSEDED"]


class BriefScope(BaseModel):
    study_case: str = Field(default=STUDY_CASE, description="Study case CVT-2026-07.")
    brief_version: str = Field(default=BRIEF_VERSION, description="Cited brief version 2.")
    issued_on: str = Field(default="2026-07-02", description="Brief issue date.")
    fieldwork_window_start: str = Field(default=FIELDWORK_START)
    fieldwork_window_end: str = Field(default=FIELDWORK_END)
    question_scope: List[str] = Field(default_factory=lambda: list(QUESTION_SCOPE))
    site_scope: List[str] = Field(default_factory=lambda: list(SITE_CODES))
    status: Literal["IN_FORCE", "SUPERSEDED"] = Field(default="IN_FORCE")


class Question(BaseModel):
    code: str = Field(description="Question code Q1..Q8.")
    text: str = Field(description="Question text, non-empty.")
    type: Literal["SINGLE_ANSWER", "SCALE", "TEXT"] = Field(description="Question type.")
    options: Optional[List[str]] = Field(default=None, description="Option codes for SINGLE_ANSWER.")
    scale_min: Optional[int] = Field(default=None, description="Scale low bound (1) for SCALE.")
    scale_max: Optional[int] = Field(default=None, description="Scale high bound (5) for SCALE.")
    required: bool = Field(default=True, description="Whether the answer is required.")
    max_length: Optional[int] = Field(default=None, description="Text length bound for TEXT.")


class Form(BaseModel):
    form_reference: str = Field(default=FORM_REFERENCE)
    study_case: str = Field(default=STUDY_CASE)
    title: str = Field(default=FORM_TITLE)
    status: Literal["ACTIVE", "CLOSED"] = Field(default="ACTIVE")
    current_version: int = Field(default=4)
    created_at: str = Field(default="2026-06-20T09:00:00-07:00")


class FormVersion(BaseModel):
    version_number: int = Field(description="Sequential version number, 1-based.")
    status: Literal["DRAFT", "PUBLISHED", "RETIRED"] = Field(default="DRAFT")
    created_at: str = Field(description="Draft creation instant, America/Los_Angeles.")
    published_at: Optional[str] = Field(default=None)
    retired_at: Optional[str] = Field(default=None)
    based_on_version: Optional[int] = Field(default=None)
    questions: List[Question] = Field(default_factory=list)


class ResponseEvent(BaseModel):
    response_id: str = Field(description="Response this event belongs to.")
    event_type: Literal[
        "RECORDED", "CORRECTED", "WITHDRAWN", "WITHDRAWAL_CORRECTED", "EXCLUDED"
    ] = Field(description="Event type.")
    occurred_at: str = Field(description="Business instant of the event, America/Los_Angeles.")
    question_code: Optional[str] = Field(default=None)
    prior_value: Optional[str] = Field(default=None)
    new_value: Optional[str] = Field(default=None)
    reason_code: Optional[str] = Field(default=None)
    instruction_received_at: Optional[str] = Field(default=None)
    instruction_channel: Optional[str] = Field(default=None)
    instruction_reference: Optional[str] = Field(default=None)
    qc_note: Optional[str] = Field(default=None)
    superseded: bool = Field(default=False)
    sequence: int = Field(
        default=0, description="Record order of the event across the desk."
    )


class Response(BaseModel):
    response_id: str = Field(description="Shared response ID, R-nnnn.")
    study_case: str = Field(default=STUDY_CASE)
    form_version: int = Field(default=4)
    site_code: str = Field(description="One of S01-S12.")
    captured_at: str = Field(description="Capture instant, America/Los_Angeles offset.")
    captured_at_utc: str = Field(description="Same instant in UTC.")
    usability_status: Literal["USABLE", "WITHDRAWN", "EXCLUDED"] = Field(default="USABLE")
    exclusion_reason: Optional[str] = Field(default=None)
    answers: Dict[str, str] = Field(default_factory=dict)
    recorded_at: str = Field(description="Instant the record was created locally.")
    last_modified_at: str = Field(description="Instant of the latest change.")


class UsableResponseRow(BaseModel):
    response_id: str
    site_code: str
    form_version: int
    captured_at: str
    answers: Dict[str, str] = Field(default_factory=dict)


class WithdrawnResponseRow(BaseModel):
    response_id: str
    site_code: str
    captured_at: str
    reason_code: Optional[str] = None
    withdrawn_at: Optional[str] = None


class ExcludedResponseRow(BaseModel):
    response_id: str
    site_code: str
    captured_at: str
    exclusion_reason: Optional[str] = None


class SetCounts(BaseModel):
    usable: int = Field(default=0)
    withdrawn: int = Field(default=0)
    excluded: int = Field(default=0)
    total_collected: int = Field(default=0)


class ResponseSetVersion(BaseModel):
    set_version: int = Field(description="Sequential response-set version number.")
    study_case: str = Field(default=STUDY_CASE)
    brief_version: str = Field(default=BRIEF_VERSION)
    form_version: int = Field(default=4)
    window_start: str = Field(description="First inclusive local fieldwork date.")
    window_end: str = Field(description="Last inclusive local fieldwork date.")
    issued_at: str = Field(description="Issue instant, America/Los_Angeles.")
    status: Literal["CURRENT", "SUPERSEDED"] = Field(default="CURRENT")
    superseded_by: Optional[int] = Field(default=None)
    supersession_reason: Optional[str] = Field(default=None)
    counts: SetCounts = Field(default_factory=SetCounts)
    out_of_window_excluded_total: int = Field(default=0)
    usable_responses: List[UsableResponseRow] = Field(default_factory=list)
    withdrawn_responses: List[WithdrawnResponseRow] = Field(default_factory=list)
    excluded_responses: List[ExcludedResponseRow] = Field(default_factory=list)
    last_event_sequence: int = Field(
        default=0, description="Record-order marker of the last event at issue time."
    )
    content_digest: str = Field(default="")


class MainModel(BaseModel):
    current_time: str = Field(default="2026-07-20T16:00:00+00:00")
    brief: BriefScope = Field(default_factory=BriefScope)
    form: Form = Field(default_factory=Form)
    form_versions: Dict[str, FormVersion] = Field(default_factory=dict)
    responses: Dict[str, Response] = Field(default_factory=dict)
    response_events: Dict[str, List[ResponseEvent]] = Field(default_factory=dict)
    response_sets: Dict[str, ResponseSetVersion] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _q(code, text, qtype, options=None, required=True, max_length=None):
    if qtype == "SCALE":
        return Question(
            code=code,
            text=text,
            type=qtype,
            options=None,
            scale_min=1,
            scale_max=5,
            required=required,
            max_length=None,
        )
    if qtype == "TEXT":
        return Question(
            code=code,
            text=text,
            type=qtype,
            options=None,
            scale_min=None,
            scale_max=None,
            required=required,
            max_length=max_length,
        )
    return Question(
        code=code,
        text=text,
        type=qtype,
        options=list(options or []),
        scale_min=None,
        scale_max=None,
        required=required,
        max_length=None,
    )


def _catalog() -> List[Question]:
    return [
        _q("Q1", "Primary purpose of this trip", "SINGLE_ANSWER",
           ["COMMUTE", "SCHOOL", "SHOPPING", "MEDICAL", "LEISURE", "OTHER"]),
        _q("Q2", "How often do you ride this route", "SINGLE_ANSWER",
           ["DAILY", "WEEKLY", "MONTHLY", "RARELY", "FIRST_TIME"]),
        _q("Q3", "Fare or pass used today", "SINGLE_ANSWER",
           ["CASH", "DAY_PASS", "MONTHLY_PASS", "STUDENT_PASS", "EMPLOYER_PASS",
            "REDUCED_FARE", "OTHER"]),
        _q("Q4", "Number of transfers needed", "SINGLE_ANSWER",
           ["NONE", "ONE", "TWO_OR_MORE"]),
        _q("Q5", "Overall satisfaction with today's trip", "SCALE"),
        _q("Q6", "Cleanliness of the vehicle", "SCALE"),
        _q("Q7", "Would you recommend this service", "SINGLE_ANSWER",
           ["YES", "NO", "UNSURE"]),
        _q("Q8", "Anything else we should know", "TEXT", required=False, max_length=500),
    ]


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    error = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"success": False, "error": error}


def _local(instant: str) -> str:
    """Normalize an ISO instant to America/Los_Angeles (-07:00 in July 2026)."""
    dt = datetime.fromisoformat(instant.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=PACIFIC)
    return dt.astimezone(PACIFIC).isoformat()


def _utc(instant: str) -> str:
    dt = datetime.fromisoformat(instant.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=PACIFIC)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_instant(value):
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        return None
    return dt


def _parse_date(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    if parsed.isoformat() != value:
        return None
    return parsed


def _now_local(current_time: str) -> str:
    return _local(current_time)


def _in_window(instant_local: str, start: str, end: str) -> bool:
    local_date = datetime.fromisoformat(instant_local).date()
    return date.fromisoformat(start) <= local_date <= date.fromisoformat(end)


def _answers_dump(answers: Dict[str, str]) -> Dict[str, str]:
    return dict(sorted(answers.items()))


def _digest(payload: dict) -> str:
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(blob.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# opening fixtures
# ---------------------------------------------------------------------------

# Usable response ID allocation: R-2201..R-2612 is a contiguous band of 412
# usable responses.  Six withdrawn responses sit in the R-2613..R-2618 band.
_USABLE_IDS = [f"R-{n}" for n in range(2201, 2613)]
_WITHDRAWN_IDS = [f"R-{n}" for n in range(2613, 2619)]
_SITE_CYCLE = [f"S{n:02d}" for n in range(1, 13)]
_Q1 = ["COMMUTE", "SCHOOL", "SHOPPING", "MEDICAL", "LEISURE", "OTHER"]
_Q2 = ["DAILY", "WEEKLY", "MONTHLY", "RARELY", "FIRST_TIME"]
_Q3 = ["CASH", "DAY_PASS", "MONTHLY_PASS", "STUDENT_PASS", "EMPLOYER_PASS",
       "REDUCED_FARE", "OTHER"]
_Q4 = ["NONE", "ONE", "TWO_OR_MORE"]
_Q7 = ["YES", "NO", "UNSURE"]


def _capture_for(index: int) -> str:
    """Deterministic capture instant inside 2026-07-06..2026-07-17 local."""
    day = 6 + (index * 11 // 412)  # spread evenly over 12 fieldwork days
    if day > 17:
        day = 17
    hour = 7 + (index * 7) % 11
    minute = (index * 13) % 60
    return f"2026-07-{day:02d}T{hour:02d}:{minute:02d}:00-07:00"


def _answers_for(index: int, q5: Optional[int] = None) -> Dict[str, str]:
    q5_value = q5 if q5 is not None else 1 + (index * 3) % 5
    answers = {
        "Q1": _Q1[index % len(_Q1)],
        "Q2": _Q2[(index // 2) % len(_Q2)],
        "Q3": _Q3[(index * 3) % len(_Q3)],
        "Q4": _Q4[index % len(_Q4)],
        "Q5": str(q5_value),
        "Q6": str(1 + (index * 2) % 5),
        "Q7": _Q7[index % len(_Q7)],
    }
    if index % 3 == 0:
        answers["Q8"] = "Route kept to schedule."
    return answers


def _build_opening_responses() -> Dict[str, Response]:
    responses: Dict[str, Response] = {}
    for idx, rid in enumerate(_USABLE_IDS):
        captured = _capture_for(idx)
        q5 = 2 if rid == "R-2214" else None
        responses[rid] = Response(
            response_id=rid,
            form_version=4,
            site_code=_SITE_CYCLE[idx % 12],
            captured_at=captured,
            captured_at_utc=_utc(captured),
            usability_status="USABLE",
            exclusion_reason=None,
            answers=_answers_for(idx, q5),
            recorded_at=captured,
            last_modified_at=captured,
        )
    reasons = ["RESPONDENT_REQUEST", "PRIVACY_REQUEST", "DUPLICATE_HOUSEHOLD",
               "RESPONDENT_REQUEST", "RECORDED_IN_ERROR", "RESPONDENT_REQUEST"]
    for offset, rid in enumerate(_WITHDRAWN_IDS):
        idx = 412 + offset
        captured = _capture_for(offset * 60 + 5)
        responses[rid] = Response(
            response_id=rid,
            form_version=4,
            site_code=_SITE_CYCLE[(offset * 5) % 12],
            captured_at=captured,
            captured_at_utc=_utc(captured),
            usability_status="WITHDRAWN",
            exclusion_reason=None,
            answers=_answers_for(idx),
            recorded_at=captured,
            last_modified_at=captured,
        )
    # R-2308 must sit at S09 for the documented revision path.
    target = responses["R-2308"]
    captured = "2026-07-13T07:48:00-07:00"
    responses["R-2308"] = target.model_copy(
        update={
            "site_code": "S09",
            "captured_at": captured,
            "captured_at_utc": _utc(captured),
            "recorded_at": captured,
            "last_modified_at": captured,
        }
    )
    responses["R-2214"] = responses["R-2214"].model_copy(
        update={"site_code": "S04", "answers": _answers_for(13, 2)}
    )
    return responses


def _assign_event_sequences(
    events: Dict[str, List[ResponseEvent]]
) -> Dict[str, List[ResponseEvent]]:
    """Stamp every opening event with a record-order sequence (chronological)."""
    rows = []
    for rid in sorted(events):
        for index, event in enumerate(events[rid]):
            rows.append((_parse_instant(event.occurred_at), rid, index, event))
    rows.sort(key=lambda row: (row[0], row[1], row[2]))
    for position, row in enumerate(rows, start=1):
        row[3].sequence = position
    return events


def _event_marker(events: Dict[str, List[ResponseEvent]], instant: str) -> int:
    """Highest record-order sequence that existed at the given instant."""
    cutoff = _parse_instant(instant)
    if cutoff is None:
        return 0
    return sum(
        1
        for chain in events.values()
        for event in chain
        if (_parse_instant(event.occurred_at) or cutoff) <= cutoff
    )


def _build_opening_events(responses: Dict[str, Response]) -> Dict[str, List[ResponseEvent]]:
    events: Dict[str, List[ResponseEvent]] = {}
    for rid, resp in responses.items():
        chain = [
            ResponseEvent(
                response_id=rid,
                event_type="RECORDED",
                occurred_at=resp.captured_at,
            )
        ]
        if resp.usability_status == "WITHDRAWN":
            chain.append(
                ResponseEvent(
                    response_id=rid,
                    event_type="WITHDRAWN",
                    occurred_at="2026-07-18T10:15:00-07:00",
                    reason_code="RESPONDENT_REQUEST",
                    instruction_received_at="2026-07-18T10:05:00-07:00",
                    instruction_channel="EMAIL",
                    instruction_reference=f"email 2026-07-18 from respondent {rid}",
                )
            )
        events[rid] = chain
    return _assign_event_sequences(events)


def _set_digest(counts: SetCounts, usable: List[UsableResponseRow]) -> str:
    payload = {
        "counts": counts.model_dump(),
        "usable": [
            {"response_id": r.response_id, "site_code": r.site_code,
             "captured_at": r.captured_at, "answers": _answers_dump(r.answers)}
            for r in usable
        ],
    }
    return _digest(payload)


def _build_opening_sets(responses: Dict[str, Response],
                        events: Dict[str, List[ResponseEvent]]) -> Dict[str, ResponseSetVersion]:
    def enumerate_window(start: str, end: str):
        usable: List[UsableResponseRow] = []
        withdrawn: List[WithdrawnResponseRow] = []
        excluded: List[ExcludedResponseRow] = []
        for rid in sorted(responses):
            resp = responses[rid]
            if not _in_window(resp.captured_at, start, end):
                continue
            if resp.usability_status == "USABLE":
                usable.append(UsableResponseRow(
                    response_id=resp.response_id,
                    site_code=resp.site_code,
                    form_version=resp.form_version,
                    captured_at=resp.captured_at,
                    answers=_answers_dump(resp.answers),
                ))
            elif resp.usability_status == "WITHDRAWN":
                reason = None
                for ev in events[rid]:
                    if ev.event_type == "WITHDRAWN":
                        reason = ev.reason_code
                withdrawn.append(WithdrawnResponseRow(
                    response_id=resp.response_id,
                    site_code=resp.site_code,
                    captured_at=resp.captured_at,
                    reason_code=reason,
                    withdrawn_at=resp.last_modified_at,
                ))
            else:
                excluded.append(ExcludedResponseRow(
                    response_id=resp.response_id,
                    site_code=resp.site_code,
                    captured_at=resp.captured_at,
                    exclusion_reason=resp.exclusion_reason,
                ))
        return usable, withdrawn, excluded

    sets: Dict[str, ResponseSetVersion] = {}
    # Version 1: window 2026-07-06..2026-07-15, issued 2026-07-16 (366 usable / 5 withdrawn).
    v1_usable, v1_withdrawn, v1_excluded = enumerate_window("2026-07-06", "2026-07-15")
    v1_counts = SetCounts(
        usable=len(v1_usable),
        withdrawn=len(v1_withdrawn),
        excluded=len(v1_excluded),
        total_collected=len(v1_usable) + len(v1_withdrawn) + len(v1_excluded),
    )
    sets["1"] = ResponseSetVersion(
        set_version=1,
        brief_version=BRIEF_VERSION,
        form_version=4,
        window_start="2026-07-06",
        window_end="2026-07-15",
        issued_at="2026-07-16T11:05:00-07:00",
        status="SUPERSEDED",
        superseded_by=2,
        supersession_reason="issued response-set version 2 for the closed fieldwork window",
        counts=v1_counts,
        out_of_window_excluded_total=0,
        usable_responses=v1_usable,
        withdrawn_responses=v1_withdrawn,
        excluded_responses=v1_excluded,
        last_event_sequence=_event_marker(events, "2026-07-16T11:05:00-07:00"),
        content_digest=_set_digest(v1_counts, v1_usable),
    )
    v2_usable, v2_withdrawn, v2_excluded = enumerate_window(FIELDWORK_START, FIELDWORK_END)
    v2_counts = SetCounts(
        usable=len(v2_usable),
        withdrawn=len(v2_withdrawn),
        excluded=len(v2_excluded),
        total_collected=len(v2_usable) + len(v2_withdrawn) + len(v2_excluded),
    )
    sets["2"] = ResponseSetVersion(
        set_version=2,
        brief_version=BRIEF_VERSION,
        form_version=4,
        window_start=FIELDWORK_START,
        window_end=FIELDWORK_END,
        issued_at="2026-07-18T16:20:00-07:00",
        status="CURRENT",
        superseded_by=None,
        supersession_reason=None,
        counts=v2_counts,
        out_of_window_excluded_total=0,
        usable_responses=v2_usable,
        withdrawn_responses=v2_withdrawn,
        excluded_responses=v2_excluded,
        last_event_sequence=_event_marker(events, "2026-07-18T16:20:00-07:00"),
        content_digest=_set_digest(v2_counts, v2_usable),
    )
    return sets


def _opening_state() -> dict:
    form_versions: Dict[str, FormVersion] = {}
    for number, published, retired in (
        (1, "2026-05-20T10:00:00-07:00", "2026-06-02T09:30:00-07:00"),
        (2, "2026-06-02T09:30:00-07:00", "2026-06-10T11:20:00-07:00"),
        (3, "2026-06-10T11:20:00-07:00", "2026-06-30T15:05:00-07:00"),
    ):
        form_versions[str(number)] = FormVersion(
            version_number=number,
            status="RETIRED",
            created_at=published,
            published_at=published,
            retired_at=retired,
            based_on_version=number - 1 if number > 1 else None,
            questions=[q.model_copy() for q in _catalog()],
        )
    form_versions["4"] = FormVersion(
        version_number=4,
        status="PUBLISHED",
        created_at="2026-06-28T10:02:00-07:00",
        published_at="2026-06-30T15:05:00-07:00",
        retired_at=None,
        based_on_version=3,
        questions=[q.model_copy() for q in _catalog()],
    )
    responses = _build_opening_responses()
    events = _build_opening_events(responses)
    sets = _build_opening_sets(responses, events)
    return {
        "current_time": "2026-07-20T16:00:00+00:00",
        "brief": BriefScope().model_dump(),
        "form": Form().model_dump(),
        "form_versions": {k: v.model_dump() for k, v in form_versions.items()},
        "responses": {k: v.model_dump() for k, v in responses.items()},
        "response_events": {
            k: [e.model_dump() for e in chain] for k, chain in events.items()
        },
        "response_sets": {k: v.model_dump() for k, v in sets.items()},
    }


AUTHORING_POLICY = {
    "seed": [
        "/brief",
        "/form",
        "/form_versions",
        "/responses",
        "/response_events",
        "/response_sets",
    ],
    "advance": [
        "/responses",
        "/response_events",
        "/response_sets",
        "/form_versions",
        "/form",
    ],
    "protected": [
        "/current_time",
        "/responses/*/response_id",
        "/responses/*/study_case",
        "/responses/*/site_code",
        "/responses/*/captured_at",
        "/responses/*/captured_at_utc",
        "/responses/*/form_version",
        "/response_sets/*/set_version",
        "/response_sets/*/counts",
        "/response_sets/*/usable_responses",
        "/response_sets/*/withdrawn_responses",
        "/response_sets/*/excluded_responses",
        "/response_sets/*/content_digest",
        "/response_sets/*/issued_at",
        "/response_events/*/*/event_type",
        "/response_events/*/*/occurred_at",
        "/form_versions/*/version_number",
        "/form_versions/*/published_at",
        "/form_versions/*/questions",
    ],
    "collections": {
        "/responses": {"key": "response_id"},
        "/response_sets": {"key": "set_version"},
        "/form_versions": {"key": "version_number"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants the host cannot check on Seed/Advance edits."""
    responses = after.get("responses") or {}
    for rid, resp in responses.items():
        if resp.get("response_id") != rid:
            raise ValueError(
                f"response {rid}: field 'response_id' must equal the map key, got "
                f"{resp.get('response_id')!r}"
            )
        if resp.get("site_code") not in SITE_CODES:
            raise ValueError(
                f"response {rid}: field 'site_code' must be one of S01-S12, got "
                f"{resp.get('site_code')!r}"
            )
        status = resp.get("usability_status")
        if status not in USABILITY_STATUSES:
            raise ValueError(
                f"response {rid}: field 'usability_status' must be USABLE, WITHDRAWN or "
                f"EXCLUDED, got {status!r}"
            )
        if status == "EXCLUDED":
            if resp.get("exclusion_reason") not in EXCLUSION_REASONS:
                raise ValueError(
                    f"response {rid}: field 'exclusion_reason' must be one of "
                    f"{', '.join(EXCLUSION_REASONS)} when EXCLUDED, got "
                    f"{resp.get('exclusion_reason')!r}"
                )
        elif resp.get("exclusion_reason") is not None:
            raise ValueError(
                f"response {rid}: field 'exclusion_reason' must be null unless the "
                f"response is EXCLUDED"
            )
    for version, row in (after.get("response_sets") or {}).items():
        counts = row.get("counts") or {}
        usable = counts.get("usable")
        withdrawn = counts.get("withdrawn")
        excluded = counts.get("excluded")
        total = counts.get("total_collected")
        if None in (usable, withdrawn, excluded, total):
            raise ValueError(
                f"response-set version {version}: field 'counts' must carry usable, "
                f"withdrawn, excluded and total_collected"
            )
        if usable + withdrawn + excluded != total:
            raise ValueError(
                f"response-set version {version}: field 'counts.total_collected' must "
                f"equal usable + withdrawn + excluded "
                f"({usable}+{withdrawn}+{excluded}), got {total}"
            )
        if len(row.get("usable_responses") or []) != usable:
            raise ValueError(
                f"response-set version {version}: field 'usable_responses' must hold "
                f"{usable} rows to match counts.usable"
            )
        if len(row.get("withdrawn_responses") or []) != withdrawn:
            raise ValueError(
                f"response-set version {version}: field 'withdrawn_responses' must hold "
                f"{withdrawn} rows to match counts.withdrawn"
            )
        if len(row.get("excluded_responses") or []) != excluded:
            raise ValueError(
                f"response-set version {version}: field 'excluded_responses' must hold "
                f"{excluded} rows to match counts.excluded"
            )


DATABASE_SCHEMA = [
    BriefScope,
    Question,
    Form,
    FormVersion,
    ResponseEvent,
    Response,
    UsableResponseRow,
    WithdrawnResponseRow,
    ExcludedResponseRow,
    SetCounts,
    ResponseSetVersion,
    MainModel,
]


class FieldDesk:
    """Field coordinator's desk for the Summer 2026 Rider Survey (CVT-2026-07)."""

    def __init__(self, config: dict):
        if not config:
            config = _opening_state()
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> str:
        return _local(self.config.current_time)

    def _version(self, number: int) -> Optional[FormVersion]:
        return self.config.form_versions.get(str(number))

    def _current_version(self) -> FormVersion:
        return self.config.form_versions[str(self.config.form.current_version)]

    def _response(self, response_id: str) -> Optional[Response]:
        return self.config.responses.get(response_id)

    def _events(self, response_id: str) -> List[ResponseEvent]:
        return self.config.response_events.setdefault(response_id, [])

    def _next_event_sequence(self) -> int:
        highest = 0
        for chain in self.config.response_events.values():
            for event in chain:
                if event.sequence > highest:
                    highest = event.sequence
        return highest + 1

    def _append_event(self, response_id: str, event: ResponseEvent) -> ResponseEvent:
        event.sequence = self._next_event_sequence()
        self._events(response_id).append(event)
        return event

    def _current_set_version(self) -> Optional[int]:
        current = [v for v in self.config.response_sets.values() if v.status == "CURRENT"]
        if not current:
            return None
        return max(v.set_version for v in current)

    def _validate_questions(self, questions) -> Optional[dict]:
        if not isinstance(questions, list):
            return _err("INVALID_QUESTION", "questions must be an array", "questions")
        if not 1 <= len(questions) <= 8:
            return _err(
                "INVALID_QUESTION",
                f"a form version must carry 1-8 questions, got {len(questions)}",
                "questions",
            )
        seen_codes = []
        for index, raw in enumerate(questions):
            expected = f"Q{index + 1}"
            if not isinstance(raw, dict):
                return _err(
                    "INVALID_QUESTION",
                    f"question {expected} must be an object with code, text, type and "
                    f"option fields",
                    "questions",
                )
            code = raw.get("code")
            if code != expected:
                return _err(
                    "INVALID_QUESTION",
                    f"question at position {index + 1} must carry code {expected} "
                    f"(codes run contiguously from Q1 in array order), got {code!r}",
                    "questions",
                )
            if code in seen_codes:
                return _err("INVALID_QUESTION", f"duplicate question code {code}", "questions")
            seen_codes.append(code)
            text = raw.get("text")
            if not isinstance(text, str) or not text.strip():
                return _err(
                    "INVALID_QUESTION",
                    f"question {code} needs non-empty text",
                    "questions",
                )
            qtype = raw.get("type")
            if qtype not in QUESTION_TYPES:
                return _err(
                    "INVALID_QUESTION",
                    f"question {code} type must be SINGLE_ANSWER, SCALE or TEXT, got "
                    f"{qtype!r}",
                    "questions",
                )
            required = raw.get("required", True)
            if not isinstance(required, bool):
                return _err(
                    "INVALID_QUESTION",
                    f"question {code} field 'required' must be a boolean",
                    "questions",
                )
            if qtype == "SINGLE_ANSWER":
                options = raw.get("options")
                if not isinstance(options, list) or len(options) < 2:
                    return _err(
                        "INVALID_QUESTION",
                        f"question {code} is SINGLE_ANSWER and needs at least two "
                        f"distinct option codes",
                        "questions",
                    )
                cleaned = []
                for option in options:
                    if not isinstance(option, str) or not option.strip():
                        return _err(
                            "INVALID_QUESTION",
                            f"question {code} option codes must be non-empty strings",
                            "questions",
                        )
                    if option in cleaned:
                        return _err(
                            "INVALID_QUESTION",
                            f"question {code} repeats option code {option}",
                            "questions",
                        )
                    cleaned.append(option)
                if raw.get("scale_min") is not None or raw.get("scale_max") is not None:
                    return _err(
                        "INVALID_QUESTION",
                        f"question {code} is SINGLE_ANSWER and must not carry scale bounds",
                        "questions",
                    )
                if raw.get("max_length") is not None:
                    return _err(
                        "INVALID_QUESTION",
                        f"question {code} is SINGLE_ANSWER and must not carry max_length",
                        "questions",
                    )
            elif qtype == "SCALE":
                if raw.get("scale_min") != 1 or raw.get("scale_max") != 5:
                    return _err(
                        "INVALID_QUESTION",
                        f"question {code} is SCALE and needs scale_min 1 and scale_max 5",
                        "questions",
                    )
                if raw.get("options") is not None:
                    return _err(
                        "INVALID_QUESTION",
                        f"question {code} is SCALE and must not carry option codes",
                        "questions",
                    )
                if raw.get("max_length") is not None:
                    return _err(
                        "INVALID_QUESTION",
                        f"question {code} is SCALE and must not carry max_length",
                        "questions",
                    )
            else:  # TEXT
                max_length = raw.get("max_length")
                if not isinstance(max_length, int) or isinstance(max_length, bool):
                    return _err(
                        "INVALID_QUESTION",
                        f"question {code} is TEXT and needs an integer max_length 1-500",
                        "questions",
                    )
                if not 1 <= max_length <= 500:
                    return _err(
                        "INVALID_QUESTION",
                        f"question {code} is TEXT and needs max_length 1-500, got "
                        f"{max_length}",
                        "questions",
                    )
                if raw.get("options") is not None:
                    return _err(
                        "INVALID_QUESTION",
                        f"question {code} is TEXT and must not carry option codes",
                        "questions",
                    )
                if raw.get("scale_min") is not None or raw.get("scale_max") is not None:
                    return _err(
                        "INVALID_QUESTION",
                        f"question {code} is TEXT and must not carry scale bounds",
                        "questions",
                    )
        return None

    @staticmethod
    def _build_questions(questions) -> List[Question]:
        built: List[Question] = []
        for raw in questions:
            qtype = raw["type"]
            built.append(
                Question(
                    code=raw["code"],
                    text=raw["text"],
                    type=qtype,
                    options=list(raw["options"]) if qtype == "SINGLE_ANSWER" else None,
                    scale_min=1 if qtype == "SCALE" else None,
                    scale_max=5 if qtype == "SCALE" else None,
                    required=bool(raw.get("required", True)),
                    max_length=int(raw["max_length"]) if qtype == "TEXT" else None,
                )
            )
        return built

    def _validate_answer(self, question: Question, value):
        """Return (stored_text, None) or (None, error-dict)."""
        if question.type == "SINGLE_ANSWER":
            if not isinstance(value, str):
                return None, _err(
                    "INVALID_ANSWER_VALUE",
                    f"{question.code} accepts one of these option codes: "
                    f"{', '.join(question.options or [])}",
                    "answers",
                )
            if value not in (question.options or []):
                return None, _err(
                    "INVALID_ANSWER_VALUE",
                    f"{question.code} accepts one of these option codes: "
                    f"{', '.join(question.options or [])}; got {value!r}",
                    "answers",
                )
            return value, None
        if question.type == "SCALE":
            if isinstance(value, bool) or not isinstance(value, int):
                if isinstance(value, str) and value.strip().isdigit():
                    return None, _err(
                        "INVALID_ANSWER_VALUE",
                        f"{question.code} accepts integers 1-5 only (JSON number, not text)",
                        "answers",
                    )
                return None, _err(
                    "INVALID_ANSWER_VALUE",
                    f"{question.code} accepts integers 1-5 only",
                    "answers",
                )
            if not (question.scale_min or 1) <= value <= (question.scale_max or 5):
                return None, _err(
                    "INVALID_ANSWER_VALUE",
                    f"{question.code} accepts integers 1-5 only, got {value}",
                    "answers",
                )
            return str(value), None
        if not isinstance(value, str):
            return None, _err(
                "INVALID_ANSWER_VALUE",
                f"{question.code} accepts text only",
                "answers",
            )
        limit = question.max_length or 500
        if len(value) > limit:
            return None, _err(
                "INVALID_ANSWER_VALUE",
                f"{question.code} accepts at most {limit} characters, got {len(value)}",
                "answers",
            )
        return value, None

    def _render_value(self, question: Question, stored: Optional[str]):
        if stored is None:
            return None
        if question.type == "SCALE":
            return int(stored)
        return stored

    def _render_questions(self, version: FormVersion) -> List[dict]:
        return [q.model_dump() for q in version.questions]

    def _render_response(self, resp: Response) -> dict:
        version = self._version(resp.form_version)
        questions = {q.code: q for q in version.questions} if version else {}
        answers = {}
        for code in sorted(resp.answers, key=lambda c: (len(c), c)):
            question = questions.get(code)
            if question is None:
                answers[code] = resp.answers[code]
            else:
                answers[code] = self._render_value(question, resp.answers[code])
        return {
            "response_id": resp.response_id,
            "study_case": resp.study_case,
            "form_version": resp.form_version,
            "site_code": resp.site_code,
            "captured_at": resp.captured_at,
            "captured_at_utc": resp.captured_at_utc,
            "usability_status": resp.usability_status,
            "exclusion_reason": resp.exclusion_reason,
            "answers": answers,
            "recorded_at": resp.recorded_at,
            "last_modified_at": resp.last_modified_at,
        }

    def _render_event(self, resp: Response, event: ResponseEvent) -> dict:
        version = self._version(resp.form_version)
        questions = {q.code: q for q in version.questions} if version else {}
        question = questions.get(event.question_code or "")
        scale = question is not None and question.type == "SCALE"
        prior = event.prior_value
        new = event.new_value
        if scale:
            prior = int(prior) if prior is not None else None
            new = int(new) if new is not None else None
        return {
            "event_type": event.event_type,
            "occurred_at": event.occurred_at,
            "question_code": event.question_code,
            "prior_value": prior,
            "new_value": new,
            "reason_code": event.reason_code,
            "instruction_received_at": event.instruction_received_at,
            "instruction_channel": event.instruction_channel,
            "instruction_reference": event.instruction_reference,
            "qc_note": event.qc_note,
            "superseded": event.superseded,
        }

    def _render_set_header(self, row: ResponseSetVersion) -> dict:
        return {
            "set_version": row.set_version,
            "study_case": row.study_case,
            "brief_version": row.brief_version,
            "form_version": row.form_version,
            "window_start": row.window_start,
            "window_end": row.window_end,
            "issued_at": row.issued_at,
            "status": row.status,
            "superseded_by": row.superseded_by,
            "supersession_reason": row.supersession_reason,
            "counts": row.counts.model_dump(),
            "out_of_window_excluded_total": row.out_of_window_excluded_total,
        }

    def _validate_evidence(self, response: Response, instruction_received_at, channel,
                           reference) -> Optional[dict]:
        if channel is None or reference is None or instruction_received_at is None:
            missing = []
            if channel is None:
                missing.append("instruction_channel")
            if reference is None:
                missing.append("instruction_reference")
            if instruction_received_at is None:
                missing.append("instruction_received_at")
            field = missing[0]
            return _err(
                "INSTRUCTION_EVIDENCE_REQUIRED",
                "a respondent-instructed action needs the respondent's instruction "
                f"instant, channel and reference; missing {', '.join(missing)}",
                field,
            )
        if not isinstance(channel, str) or channel not in INSTRUCTION_CHANNELS:
            return _err(
                "INSTRUCTION_EVIDENCE_REQUIRED",
                f"instruction_channel must be one of {', '.join(INSTRUCTION_CHANNELS)}",
                "instruction_channel",
            )
        if not isinstance(reference, str) or not reference.strip():
            return _err(
                "INSTRUCTION_EVIDENCE_REQUIRED",
                "instruction_reference must be a non-empty reference identifying the "
                "respondent's request",
                "instruction_reference",
            )
        received = _parse_instant(instruction_received_at)
        if received is None:
            return _err(
                "INSTRUCTION_EVIDENCE_REQUIRED",
                "instruction_received_at must be an ISO-8601 date-time with an offset, "
                "e.g. 2026-07-20T09:40:00-07:00",
                "instruction_received_at",
            )
        captured = _parse_instant(response.captured_at)
        now = _parse_instant(self.config.current_time)
        if captured is not None and received < captured:
            return _err(
                "INSTRUCTION_EVIDENCE_REQUIRED",
                f"instruction_received_at must not be before the response's captured_at "
                f"{response.captured_at}",
                "instruction_received_at",
            )
        if now is not None and received > now:
            return _err(
                "INSTRUCTION_EVIDENCE_REQUIRED",
                "instruction_received_at must not be after the current instant "
                f"{self._now()}",
                "instruction_received_at",
            )
        return None

    # -- reads --------------------------------------------------------------

    @tool
    def get_brief_scope(self) -> dict:
        """Reads the StudyDesk brief version this desk works under.

        Returns the cited brief version, its issue date, the inclusive fieldwork window,
        the Q1-Q8 question scope and the closed S01-S12 site scope that every recording,
        correction and response-set window is validated against. Never changes state.

        Returns:
            dict: study_case, brief_version, issued_on, fieldwork_window_start,
            fieldwork_window_end, question_scope, site_scope and status.
        """
        brief = self.config.brief
        return {
            "study_case": brief.study_case,
            "brief_version": brief.brief_version,
            "issued_on": brief.issued_on,
            "fieldwork_window_start": brief.fieldwork_window_start,
            "fieldwork_window_end": brief.fieldwork_window_end,
            "question_scope": list(brief.question_scope),
            "site_scope": list(brief.site_scope),
            "status": brief.status,
        }

    @tool
    def get_form(self) -> dict:
        """Reads the rider-intercept form and its numbered version history.

        Returns the form reference, study case, title, status and the version in force for
        new recordings, plus one summary row per version with its status and question
        codes. Use get_form_version for question text and option codes.

        Returns:
            dict: form_reference, study_case, title, status, current_version and a
            versions array ordered by version_number.
        """
        form = self.config.form
        versions = []
        for number in sorted(int(k) for k in self.config.form_versions):
            version = self._version(number)
            versions.append(
                {
                    "version_number": version.version_number,
                    "status": version.status,
                    "published_at": version.published_at,
                    "retired_at": version.retired_at,
                    "question_codes": [q.code for q in version.questions],
                }
            )
        return {
            "form_reference": form.form_reference,
            "study_case": form.study_case,
            "title": form.title,
            "status": form.status,
            "current_version": form.current_version,
            "versions": versions,
        }

    @tool
    def get_form_version(self, version_number: Optional[int] = None) -> dict:
        """Reads one numbered form version with its full question catalog.

        Args:
            version_number: Version to read, e.g. 4; omit to read the version in force.

        Returns:
            dict: version_number, status, created_at, published_at, retired_at and the
            ordered questions array with code, text, type, options, scale bounds,
            required flag and max_length.
        """
        if version_number is None:
            version_number = self.config.form.current_version
        if isinstance(version_number, bool) or not isinstance(version_number, int):
            return _err(
                "INVALID_ARGUMENT",
                "version_number must be an integer form version number such as 4",
                "version_number",
            )
        version = self._version(version_number)
        if version is None:
            return _err(
                "VERSION_NOT_FOUND",
                f"form version {version_number} does not exist",
                "version_number",
            )
        return {
            "version_number": version.version_number,
            "status": version.status,
            "created_at": version.created_at,
            "published_at": version.published_at,
            "retired_at": version.retired_at,
            "questions": self._render_questions(version),
        }

    @tool
    def create_form_version_draft(self, based_on_version: Optional[int] = None) -> dict:
        """Starts the next numbered form version as a mutable draft.

        Copies an existing version's question catalog into version (highest existing + 1)
        with status DRAFT. Amend it with update_form_version_draft, then freeze it with
        publish_form_version. Refused while another DRAFT is open.

        Args:
            based_on_version: Published or retired version whose questions seed the draft;
                omit to copy the version in force.

        Returns:
            dict: version_number, status, created_at, published_at, retired_at,
            based_on_version and the copied questions array.
        """
        if based_on_version is None:
            based_on_version = self.config.form.current_version
        if isinstance(based_on_version, bool) or not isinstance(based_on_version, int):
            return _err(
                "INVALID_ARGUMENT",
                "based_on_version must be an integer form version number such as 4",
                "based_on_version",
            )
        for existing in self.config.form_versions.values():
            if existing.status == "DRAFT":
                return _err(
                    "DRAFT_EXISTS",
                    f"form version {existing.version_number} is already a draft; update or "
                    "publish it before starting another",
                    "based_on_version",
                )
        base = self._version(based_on_version)
        if base is None:
            return _err(
                "VERSION_NOT_FOUND",
                f"form version {based_on_version} does not exist",
                "based_on_version",
            )
        if base.status not in ("PUBLISHED", "RETIRED"):
            return _err(
                "INVALID_BASE_VERSION",
                f"form version {based_on_version} is {base.status}; a draft must be based on "
                "a PUBLISHED or RETIRED version",
                "based_on_version",
            )
        next_number = max(int(k) for k in self.config.form_versions) + 1
        draft = FormVersion(
            version_number=next_number,
            status="DRAFT",
            created_at=self._now(),
            published_at=None,
            retired_at=None,
            based_on_version=based_on_version,
            questions=[q.model_copy() for q in base.questions],
        )
        self.config.form_versions[str(next_number)] = draft
        return {
            "version_number": draft.version_number,
            "status": draft.status,
            "created_at": draft.created_at,
            "published_at": draft.published_at,
            "retired_at": draft.retired_at,
            "based_on_version": draft.based_on_version,
            "questions": self._render_questions(draft),
        }

    @tool
    def update_form_version_draft(self, version_number: int,
                                  questions: List[Dict[str, object]]) -> dict:
        """Replaces the question catalog of the one open DRAFT form version.

        Send the complete ordered list, not a patch. Codes must run contiguously from Q1
        in array order; SINGLE_ANSWER needs at least two distinct option codes; SCALE
        needs scale_min 1 and scale_max 5; TEXT needs max_length 1-500. Published
        versions and existing responses are untouched.

        Args:
            version_number: Version number of the DRAFT to amend.
            questions: Complete ordered question list; each item carries code, text, type,
                options, scale_min, scale_max, required and max_length.

        Returns:
            dict: version_number, status and the amended questions array.
        """
        if isinstance(version_number, bool) or not isinstance(version_number, int):
            return _err(
                "INVALID_ARGUMENT",
                "version_number must be an integer form version number",
                "version_number",
            )
        version = self._version(version_number)
        if version is None:
            return _err(
                "VERSION_NOT_FOUND",
                f"form version {version_number} does not exist",
                "version_number",
            )
        if version.status != "DRAFT":
            return _err(
                "VERSION_NOT_DRAFT",
                f"form version {version_number} is {version.status}; only a DRAFT can be "
                "amended",
                "version_number",
            )
        problem = self._validate_questions(questions)
        if problem is not None:
            return problem
        version.questions = self._build_questions(questions)
        return {
            "version_number": version.version_number,
            "status": version.status,
            "questions": self._render_questions(version),
        }

    @tool
    def publish_form_version(self, version_number: int) -> dict:
        """Freezes the open DRAFT into a numbered form version in force for new recordings.

        Sets published_at, makes it the form's current version and retires the previously
        in-force version. Existing responses keep citing the version they were recorded
        under and are never re-keyed.

        Args:
            version_number: Version number of the DRAFT to freeze.

        Returns:
            dict: version_number, status, published_at, retired_version, current_version
            and the frozen questions array.
        """
        if isinstance(version_number, bool) or not isinstance(version_number, int):
            return _err(
                "INVALID_ARGUMENT",
                "version_number must be an integer form version number",
                "version_number",
            )
        version = self._version(version_number)
        if version is None:
            return _err(
                "VERSION_NOT_FOUND",
                f"form version {version_number} does not exist",
                "version_number",
            )
        if version.status != "DRAFT":
            return _err(
                "VERSION_NOT_DRAFT",
                f"form version {version_number} is {version.status} and cannot be "
                "published again",
                "version_number",
            )
        payload = [q.model_dump() for q in version.questions]
        problem = self._validate_questions(payload)
        if problem is not None:
            return problem
        now = self._now()
        previous = self.config.form.current_version
        version.status = "PUBLISHED"
        version.published_at = now
        self.config.form.current_version = version.version_number
        retired_version = None
        if previous != version.version_number:
            prior = self._version(previous)
            if prior is not None and prior.status == "PUBLISHED":
                prior.status = "RETIRED"
                prior.retired_at = now
                retired_version = prior.version_number
        return {
            "version_number": version.version_number,
            "status": version.status,
            "published_at": version.published_at,
            "retired_version": retired_version,
            "current_version": self.config.form.current_version,
            "questions": self._render_questions(version),
        }

    # -- response recording -------------------------------------------------

    def _allocate_response_id(self) -> str:
        highest = 0
        for rid in list(self.config.responses) + list(self.config.response_events):
            match = re.fullmatch(r"R-(\d+)", rid or "")
            if match:
                highest = max(highest, int(match.group(1)))
        candidate = highest + 1
        while f"R-{candidate:04d}" in self.config.responses:
            candidate += 1
        return f"R-{candidate:04d}"

    @tool
    def record_response(self, site_code: str, captured_at: str,
                        answers: Dict[str, Union[str, int]],
                        response_id: Optional[str] = None,
                        form_version: Optional[int] = None) -> dict:
        """Records one intercepted interview with its site, capture instant and answers.

        Answers are validated against the cited form version in force (option codes for
        SINGLE_ANSWER, integers 1-5 for SCALE, text up to max_length for TEXT). A capture
        instant outside the brief fieldwork window is still recorded but stored EXCLUDED
        with reason OUT_OF_WINDOW and never counts toward a response set.

        Args:
            site_code: Intercept site, one of S01-S12.
            captured_at: Capture instant, ISO-8601 with offset, e.g.
                2026-07-16T16:42:00-07:00; must not be later than the current instant.
            answers: Map of question code to value, e.g. {"Q1":"COMMUTE","Q5":4}.
            response_id: Response ID in Tilden format R-nnnn; omit to allocate the next
                unused number.
            form_version: Form version to validate and cite; omit for the version in
                force.

        Returns:
            dict: response_id, site_code, captured_at, captured_at_utc, form_version,
            usability_status, exclusion_reason, answers, recorded_at, last_modified_at.
        """
        if not isinstance(site_code, str) or site_code not in SITE_CODES:
            return _err(
                "SITE_OUT_OF_SCOPE_REFUSED",
                f"site_code must be one of {', '.join(SITE_CODES)}, got {site_code!r}",
                "site_code",
            )
        instant = _parse_instant(captured_at)
        if instant is None:
            return _err(
                "INVALID_CAPTURED_AT",
                "captured_at must be an ISO-8601 date-time with an offset, e.g. "
                "2026-07-16T16:42:00-07:00",
                "captured_at",
            )
        now = _parse_instant(self.config.current_time)
        if now is not None and instant > now:
            return _err(
                "CAPTURE_IN_FUTURE",
                f"captured_at must not be later than the current instant {self._now()}",
                "captured_at",
            )
        if form_version is None:
            form_version = self.config.form.current_version
        if isinstance(form_version, bool) or not isinstance(form_version, int):
            return _err(
                "INVALID_ARGUMENT",
                "form_version must be an integer form version number such as 4",
                "form_version",
            )
        version = self._version(form_version)
        if version is None:
            return _err(
                "VERSION_NOT_FOUND",
                f"form version {form_version} does not exist",
                "form_version",
            )
        if version.status == "DRAFT":
            return _err(
                "FORM_VERSION_NOT_PUBLISHED",
                f"form version {form_version} is still a DRAFT and cannot be cited by a "
                "response",
                "form_version",
            )
        if version.published_at is not None:
            published = _parse_instant(version.published_at)
            if published is not None and published > instant:
                return _err(
                    "CAUSAL_TIME",
                    f"form version {form_version} was published at {version.published_at}, "
                    f"which is later than the capture instant {captured_at}; a response "
                    "cannot cite a form version that was not yet in force at capture",
                    "form_version",
                )
        if not isinstance(answers, dict):
            return _err("INVALID_ANSWERS", "answers must be an object keyed by question "
                        "code", "answers")
        catalog = {q.code: q for q in version.questions}
        for code in answers:
            if code not in catalog:
                return _err(
                    "QUESTION_NOT_IN_FORM",
                    f"question code {code!r} is not part of form version {form_version}; "
                    f"this version carries {', '.join(q.code for q in version.questions)}",
                    "answers",
                )
        stored: Dict[str, str] = {}
        for question in version.questions:
            if question.code not in answers:
                if question.required:
                    return _err(
                        "REQUIRED_ANSWER_MISSING",
                        f"question {question.code} is required on form version "
                        f"{form_version}",
                        "answers",
                    )
                continue
            value, problem = self._validate_answer(question, answers[question.code])
            if problem is not None:
                return problem
            stored[question.code] = value
        if response_id is None:
            response_id = self._allocate_response_id()
        else:
            if not isinstance(response_id, str) or not re.fullmatch(r"R-\d{4,}",
                                                                   response_id):
                return _err(
                    "INVALID_RESPONSE_ID",
                    "response_id must be a Tilden response ID of the form R-nnnn, e.g. "
                    "R-2419",
                    "response_id",
                )
            if response_id in self.config.responses:
                return _err(
                    "DUPLICATE_RESPONSE_ID",
                    f"response {response_id} already exists; corrections go through "
                    "correct_response_answer",
                    "response_id",
                )
        local_captured = _local(captured_at)
        in_window = _in_window(local_captured, FIELDWORK_START, FIELDWORK_END)
        now_local = self._now()
        status = "USABLE" if in_window else "EXCLUDED"
        reason = None if in_window else "OUT_OF_WINDOW"
        response = Response(
            response_id=response_id,
            form_version=form_version,
            site_code=site_code,
            captured_at=local_captured,
            captured_at_utc=_utc(captured_at),
            usability_status=status,
            exclusion_reason=reason,
            answers=stored,
            recorded_at=now_local,
            last_modified_at=now_local,
        )
        chain = [
            ResponseEvent(
                response_id=response_id,
                event_type="RECORDED",
                occurred_at=local_captured,
            )
        ]
        if not in_window:
            chain.append(
                ResponseEvent(
                    response_id=response_id,
                    event_type="EXCLUDED",
                    occurred_at=now_local,
                    reason_code="OUT_OF_WINDOW",
                    qc_note="capture instant falls outside the brief fieldwork window "
                            f"{FIELDWORK_START}..{FIELDWORK_END}",
                )
            )
        self.config.responses[response_id] = response
        self.config.response_events[response_id] = chain
        for event in chain:
            event.sequence = self._next_event_sequence()
        return self._render_response(response)

    @tool
    def list_responses(self, site_code: Optional[str] = None,
                       captured_from: Optional[str] = None,
                       captured_to: Optional[str] = None,
                       usability_status: Optional[str] = None,
                       response_id_prefix: Optional[str] = None,
                       page: int = 1, page_size: int = 50) -> dict:
        """Lists responses by site, capture-date range, usability status or ID prefix.

        Filters combine with AND. Answers are not included; use get_response for the full
        record and its event chain.

        Args:
            site_code: Restrict to one shared site code S01-S12.
            captured_from: Inclusive first capture date, YYYY-MM-DD local.
            captured_to: Inclusive last capture date, YYYY-MM-DD local.
            usability_status: One of USABLE, WITHDRAWN, EXCLUDED.
            response_id_prefix: Partial response ID such as "R-22".
            page: 1-based page number, default 1.
            page_size: Rows per page 1-100, default 50.

        Returns:
            dict: elements (response summaries ordered by response_id), page, page_size
            and total matching rows.
        """
        if site_code is not None and site_code not in SITE_CODES:
            return _err(
                "SITE_OUT_OF_SCOPE_REFUSED",
                f"site_code must be one of {', '.join(SITE_CODES)}, got {site_code!r}",
                "site_code",
            )
        if usability_status is not None and usability_status not in USABILITY_STATUSES:
            return _err(
                "INVALID_ARGUMENT",
                f"usability_status must be one of {', '.join(USABILITY_STATUSES)}",
                "usability_status",
            )
        start = None
        if captured_from is not None:
            start = _parse_date(captured_from)
            if start is None:
                return _err("INVALID_DATE", "captured_from must be a local date "
                            "YYYY-MM-DD", "captured_from")
        end = None
        if captured_to is not None:
            end = _parse_date(captured_to)
            if end is None:
                return _err("INVALID_DATE", "captured_to must be a local date YYYY-MM-DD",
                            "captured_to")
        if start and end and start > end:
            return _err("INVALID_DATE_RANGE", f"captured_from {captured_from} is after "
                        f"captured_to {captured_to}", "captured_from")
        for name, value in (("page", page), ("page_size", page_size)):
            if isinstance(value, bool) or not isinstance(value, int):
                return _err("INVALID_ARGUMENT", f"{name} must be an integer", name)
        if page < 1:
            return _err("INVALID_ARGUMENT", "page must be 1 or greater", "page")
        if not 1 <= page_size <= 100:
            return _err("INVALID_ARGUMENT", "page_size must be between 1 and 100",
                        "page_size")
        rows = []
        for rid in sorted(self.config.responses):
            resp = self.config.responses[rid]
            if site_code is not None and resp.site_code != site_code:
                continue
            local_date = datetime.fromisoformat(resp.captured_at).date()
            if start is not None and local_date < start:
                continue
            if end is not None and local_date > end:
                continue
            if usability_status is not None and resp.usability_status != usability_status:
                continue
            if response_id_prefix is not None:
                if not isinstance(response_id_prefix, str):
                    return _err("INVALID_ARGUMENT", "response_id_prefix must be text",
                                "response_id_prefix")
                if not resp.response_id.startswith(response_id_prefix):
                    continue
            rows.append(
                {
                    "response_id": resp.response_id,
                    "site_code": resp.site_code,
                    "captured_at": resp.captured_at,
                    "form_version": resp.form_version,
                    "usability_status": resp.usability_status,
                    "exclusion_reason": resp.exclusion_reason,
                    "last_modified_at": resp.last_modified_at,
                }
            )
        total = len(rows)
        offset = (page - 1) * page_size
        return {
            "elements": rows[offset:offset + page_size],
            "page": page,
            "page_size": page_size,
            "total": total,
        }

    @tool
    def get_response(self, response_id: str) -> dict:
        """Reads one response with its answers and append-only event chain.

        Args:
            response_id: Response ID such as R-2214, from list_responses or a response-set
                enumeration.

        Returns:
            dict: the response record plus an events array oldest first, each carrying
            event_type, occurred_at, question_code, prior_value, new_value, reason_code,
            instruction fields, qc_note and superseded.
        """
        resp = self._response(response_id) if isinstance(response_id, str) else None
        if resp is None:
            return _err(
                "RESPONSE_NOT_FOUND",
                f"no response with id {response_id!r}",
                "response_id",
            )
        payload = self._render_response(resp)
        payload["events"] = [
            self._render_event(resp, event) for event in self._events(response_id)
        ]
        return payload

    # -- respondent-instructed changes and QC ---------------------------------

    def _require_response(self, response_id):
        if not isinstance(response_id, str):
            return None, _err("RESPONSE_NOT_FOUND", f"no response with id "
                              f"{response_id!r}", "response_id")
        resp = self._response(response_id)
        if resp is None:
            return None, _err("RESPONSE_NOT_FOUND", f"no response with id {response_id}",
                              "response_id")
        return resp, None

    def _action_summary(self, resp: Response) -> dict:
        return {
            "response_id": resp.response_id,
            "site_code": resp.site_code,
            "form_version": resp.form_version,
            "usability_status": resp.usability_status,
            "exclusion_reason": resp.exclusion_reason,
            "last_modified_at": resp.last_modified_at,
            "current_response_set_version": self._current_set_version(),
        }

    @tool
    def correct_response_answer(self, response_id: str, question_code: str,
                                new_value: Union[str, int],
                                instruction_received_at: str,
                                instruction_channel: Literal["PHONE", "EMAIL",
                                                              "IN_PERSON", "WEB_FORM"],
                                instruction_reference: str) -> dict:
        """Applies a respondent-instructed correction to one answer on a response.

        Only a USABLE response may be corrected, and only against the closed vocabulary of
        the form version it cites. The prior value stays in the event chain; the response
        ID, site code, capture instant and cited form version never change, and issued
        response-set versions keep their counts until a new one is issued.

        Args:
            response_id: Response to correct, e.g. "R-2214".
            question_code: Question code Q1-Q8 of the response's cited form version.
            new_value: Corrected value: an option code for SINGLE_ANSWER, an integer 1-5
                for SCALE, or text for TEXT.
            instruction_received_at: ISO-8601 date-time with offset the respondent's
                instruction arrived, e.g. "2026-07-20T09:40:00-07:00".
            instruction_channel: Channel the instruction arrived on.
            instruction_reference: Non-empty reference such as a call-log line or email
                subject identifying the respondent's request.

        Returns:
            dict: response_id, site_code, form_version, usability_status, answers,
            last_modified_at, the appended event, and current_response_set_version.
        """
        resp, problem = self._require_response(response_id)
        if problem is not None:
            return problem
        if resp.usability_status == "WITHDRAWN":
            return _err(
                "RESPONSE_WITHDRAWN",
                f"response {response_id} is WITHDRAWN; use correct_withdrawal to restore it "
                "before correcting answers",
                "response_id",
            )
        if resp.usability_status == "EXCLUDED":
            return _err(
                "RESPONSE_EXCLUDED",
                f"response {response_id} is EXCLUDED and terminal; record a fresh response "
                "under a new ID instead",
                "response_id",
            )
        version = self._version(resp.form_version)
        if version is None:
            return _err(
                "VERSION_NOT_FOUND",
                f"response {response_id} cites form version {resp.form_version}, which does "
                "not exist",
                "question_code",
            )
        catalog = {q.code: q for q in version.questions}
        if not isinstance(question_code, str) or question_code not in catalog:
            return _err(
                "QUESTION_NOT_IN_FORM",
                f"question code {question_code!r} is not part of form version "
                f"{resp.form_version}; it carries {', '.join(q.code for q in version.questions)}",
                "question_code",
            )
        question = catalog[question_code]
        stored, problem = self._validate_answer(question, new_value)
        if problem is not None:
            return problem
        problem = self._validate_evidence(resp, instruction_received_at,
                                          instruction_channel, instruction_reference)
        if problem is not None:
            return problem
        prior = resp.answers.get(question_code)
        if prior == stored:
            return _err(
                "VALUE_UNCHANGED",
                f"response {response_id} already stores that value for {question_code}",
                "new_value",
            )
        now_local = self._now()
        received_local = _local(instruction_received_at)
        resp.answers[question_code] = stored
        resp.last_modified_at = now_local
        event = ResponseEvent(
            response_id=response_id,
            event_type="CORRECTED",
            occurred_at=received_local,
            question_code=question_code,
            prior_value=prior,
            new_value=stored,
            instruction_received_at=received_local,
            instruction_channel=instruction_channel,
            instruction_reference=instruction_reference,
        )
        self._append_event(response_id, event)
        payload = self._action_summary(resp)
        payload["answers"] = self._render_response(resp)["answers"]
        payload["event"] = self._render_event(resp, event)
        return payload

    @tool
    def withdraw_response(self, response_id: str,
                          reason_code: Literal["RESPONDENT_REQUEST", "PRIVACY_REQUEST",
                                               "DUPLICATE_HOUSEHOLD",
                                               "RECORDED_IN_ERROR"],
                          instruction_received_at: str,
                          instruction_channel: Literal["PHONE", "EMAIL", "IN_PERSON",
                                                        "WEB_FORM"],
                          instruction_reference: str) -> dict:
        """Records a respondent-instructed withdrawal of one response.

        The response stops counting as usable in the next response-set version while its
        record, answers and event chain stay readable. A wrong site code or capture instant
        is never edited: withdraw with RECORDED_IN_ERROR and record a fresh response under
        a new ID. Issued response-set versions keep their counts.

        Args:
            response_id: Response to withdraw, e.g. "R-2308".
            reason_code: Withdrawal reason.
            instruction_received_at: ISO-8601 date-time with offset the instruction
                arrived; not before the capture instant and not after the current instant.
            instruction_channel: Channel the instruction arrived on.
            instruction_reference: Non-empty reference identifying the respondent's
                request.

        Returns:
            dict: response_id, site_code, form_version, usability_status, exclusion_reason,
            last_modified_at, the appended event, and current_response_set_version.
        """
        resp, problem = self._require_response(response_id)
        if problem is not None:
            return problem
        if resp.usability_status == "WITHDRAWN":
            return _err(
                "ALREADY_WITHDRAWN",
                f"response {response_id} is already WITHDRAWN; use correct_withdrawal to "
                "restore it",
                "response_id",
            )
        if resp.usability_status == "EXCLUDED":
            return _err(
                "RESPONSE_EXCLUDED",
                f"response {response_id} is EXCLUDED; withdrawal applies only to usable "
                "responses",
                "response_id",
            )
        if not isinstance(reason_code, str) or reason_code not in WITHDRAWAL_REASONS:
            return _err(
                "INVALID_REASON_CODE",
                f"reason_code must be one of {', '.join(WITHDRAWAL_REASONS)}",
                "reason_code",
            )
        problem = self._validate_evidence(resp, instruction_received_at,
                                          instruction_channel, instruction_reference)
        if problem is not None:
            return problem
        now_local = self._now()
        received_local = _local(instruction_received_at)
        resp.usability_status = "WITHDRAWN"
        resp.exclusion_reason = None
        resp.last_modified_at = now_local
        event = ResponseEvent(
            response_id=response_id,
            event_type="WITHDRAWN",
            occurred_at=received_local,
            reason_code=reason_code,
            instruction_received_at=received_local,
            instruction_channel=instruction_channel,
            instruction_reference=instruction_reference,
        )
        self._append_event(response_id, event)
        payload = self._action_summary(resp)
        payload["event"] = self._render_event(resp, event)
        return payload

    @tool
    def correct_withdrawal(self, response_id: str, instruction_received_at: str,
                           instruction_channel: Literal["PHONE", "EMAIL", "IN_PERSON",
                                                         "WEB_FORM"],
                           instruction_reference: str) -> dict:
        """Restores a mistakenly withdrawn response to USABLE.

        Appends a WITHDRAWAL_CORRECTED event and marks the earlier WITHDRAWN event
        superseded while keeping it readable. Answers, site code and capture instant are
        unchanged; issued response-set versions keep their counts.

        Args:
            response_id: Withdrawn response to restore, e.g. "R-2308".
            instruction_received_at: ISO-8601 date-time with offset the respondent's
                retraction or clarification arrived; not after the current instant.
            instruction_channel: Channel the instruction arrived on.
            instruction_reference: Non-empty reference identifying the retraction.

        Returns:
            dict: response_id, site_code, form_version, usability_status, last_modified_at,
            the appended event, superseded_events and current_response_set_version.
        """
        resp, problem = self._require_response(response_id)
        if problem is not None:
            return problem
        if resp.usability_status == "USABLE":
            return _err(
                "NOT_WITHDRAWN",
                f"response {response_id} is USABLE and has no withdrawal to correct",
                "response_id",
            )
        if resp.usability_status == "EXCLUDED":
            return _err(
                "RESPONSE_EXCLUDED",
                f"response {response_id} is EXCLUDED; a withdrawal correction applies only "
                "to WITHDRAWN responses",
                "response_id",
            )
        problem = self._validate_evidence(resp, instruction_received_at,
                                          instruction_channel, instruction_reference)
        if problem is not None:
            return problem
        now_local = self._now()
        received_local = _local(instruction_received_at)
        chain = self._events(response_id)
        superseded = 0
        for existing in chain:
            if existing.event_type == "WITHDRAWN" and not existing.superseded:
                existing.superseded = True
                superseded += 1
        resp.usability_status = "USABLE"
        resp.exclusion_reason = None
        resp.last_modified_at = now_local
        event = ResponseEvent(
            response_id=response_id,
            event_type="WITHDRAWAL_CORRECTED",
            occurred_at=received_local,
            instruction_received_at=received_local,
            instruction_channel=instruction_channel,
            instruction_reference=instruction_reference,
        )
        self._append_event(response_id, event)
        payload = self._action_summary(resp)
        payload["event"] = self._render_event(resp, event)
        payload["superseded_events"] = superseded
        return payload

    @tool
    def exclude_response(self, response_id: str,
                         reason_code: Literal["OUT_OF_WINDOW", "SITE_OUT_OF_SCOPE",
                                              "INCOMPLETE", "DUPLICATE", "TEST_ENTRY",
                                              "INELIGIBLE_RESPONDENT"],
                         qc_note: Optional[str] = None) -> dict:
        """Sets a recorded usable response aside as EXCLUDED with a QC reason.

        Exclusion is a coordinator quality-control decision, not a respondent action, so no
        instruction evidence is needed. It is terminal: a mis-excluded response can only be
        re-recorded under a new ID. Issued response-set versions keep their counts.

        Args:
            response_id: Response to exclude, e.g. "R-2402".
            reason_code: Exclusion reason. OUT_OF_WINDOW is normally applied automatically
                at record time and is accepted here only when the capture instant really
                falls outside the brief fieldwork window.
            qc_note: Optional coordinator note explaining the decision.

        Returns:
            dict: response_id, site_code, form_version, usability_status, exclusion_reason,
            last_modified_at, the appended event, and current_response_set_version.
        """
        resp, problem = self._require_response(response_id)
        if problem is not None:
            return problem
        if resp.usability_status == "WITHDRAWN":
            return _err(
                "RESPONSE_WITHDRAWN",
                f"response {response_id} is WITHDRAWN; exclusion applies only to usable "
                "responses",
                "response_id",
            )
        if resp.usability_status == "EXCLUDED":
            return _err(
                "ALREADY_EXCLUDED",
                f"response {response_id} is already EXCLUDED as "
                f"{resp.exclusion_reason}; exclusion is terminal",
                "response_id",
            )
        if not isinstance(reason_code, str) or reason_code not in EXCLUSION_REASONS:
            return _err(
                "INVALID_REASON_CODE",
                f"reason_code must be one of {', '.join(EXCLUSION_REASONS)}",
                "reason_code",
            )
        if reason_code == "OUT_OF_WINDOW" and _in_window(
                resp.captured_at, FIELDWORK_START, FIELDWORK_END):
            return _err(
                "REASON_CODE_CONFLICT",
                f"response {response_id} was captured at {resp.captured_at}, inside the "
                f"brief fieldwork window {FIELDWORK_START}..{FIELDWORK_END}; OUT_OF_WINDOW "
                "cannot be applied",
                "reason_code",
            )
        if qc_note is not None and not isinstance(qc_note, str):
            return _err("INVALID_ARGUMENT", "qc_note must be text", "qc_note")
        now_local = self._now()
        resp.usability_status = "EXCLUDED"
        resp.exclusion_reason = reason_code
        resp.last_modified_at = now_local
        event = ResponseEvent(
            response_id=response_id,
            event_type="EXCLUDED",
            occurred_at=now_local,
            reason_code=reason_code,
            qc_note=qc_note,
        )
        self._append_event(response_id, event)
        payload = self._action_summary(resp)
        payload["event"] = self._render_event(resp, event)
        return payload

    # -- freezing the evidence ------------------------------------------------

    def _render_usable_row(self, row: UsableResponseRow) -> dict:
        version = self._version(row.form_version)
        questions = {q.code: q for q in version.questions} if version else {}
        answers = {}
        for code in sorted(row.answers, key=lambda c: (len(c), c)):
            question = questions.get(code)
            if question is None:
                answers[code] = row.answers[code]
            else:
                answers[code] = self._render_value(question, row.answers[code])
        return {
            "response_id": row.response_id,
            "site_code": row.site_code,
            "form_version": row.form_version,
            "captured_at": row.captured_at,
            "answers": answers,
        }

    def _enumerate_window(self, start: str, end: str):
        usable: List[UsableResponseRow] = []
        withdrawn: List[WithdrawnResponseRow] = []
        excluded: List[ExcludedResponseRow] = []
        out_of_window_total = 0
        for rid in sorted(self.config.responses):
            resp = self.config.responses[rid]
            if resp.usability_status == "EXCLUDED" and resp.exclusion_reason == "OUT_OF_WINDOW":
                out_of_window_total += 1
                continue
            if not _in_window(resp.captured_at, start, end):
                continue
            if resp.usability_status == "USABLE":
                usable.append(
                    UsableResponseRow(
                        response_id=resp.response_id,
                        site_code=resp.site_code,
                        form_version=resp.form_version,
                        captured_at=resp.captured_at,
                        answers=_answers_dump(resp.answers),
                    )
                )
            elif resp.usability_status == "WITHDRAWN":
                reason = None
                withdrawn_at = None
                for event in self._events(rid):
                    if event.event_type == "WITHDRAWN" and not event.superseded:
                        reason = event.reason_code
                        withdrawn_at = event.occurred_at
                withdrawn.append(
                    WithdrawnResponseRow(
                        response_id=resp.response_id,
                        site_code=resp.site_code,
                        captured_at=resp.captured_at,
                        reason_code=reason,
                        withdrawn_at=withdrawn_at,
                    )
                )
            else:
                excluded.append(
                    ExcludedResponseRow(
                        response_id=resp.response_id,
                        site_code=resp.site_code,
                        captured_at=resp.captured_at,
                        exclusion_reason=resp.exclusion_reason,
                    )
                )
        return usable, withdrawn, excluded, out_of_window_total

    def _supersession_reason(self, previous: ResponseSetVersion, new_counts: SetCounts,
                             new_usable: List[UsableResponseRow], window_start: str,
                             window_end: str) -> str:
        ordered = []
        for rid in sorted(self.config.response_events):
            for index, event in enumerate(self._events(rid)):
                if event.sequence > previous.last_event_sequence:
                    ordered.append((event.sequence, rid, index, event))
        ordered.sort(key=lambda row: (row[0], row[1], row[2]))
        parts: List[str] = []
        for _, rid, _, event in ordered:
            if event.event_type == "RECORDED":
                parts.append(f"recorded {rid}")
            elif event.event_type == "CORRECTED":
                parts.append(f"corrected {rid} ({event.question_code})")
            elif event.event_type == "WITHDRAWN":
                parts.append(f"withdrew {rid}")
            elif event.event_type == "WITHDRAWAL_CORRECTED":
                parts.append(f"restored {rid}")
            elif event.event_type == "EXCLUDED":
                parts.append(f"excluded {rid} ({event.reason_code})")
        if parts:
            return "; ".join(parts)
        before = previous.counts
        same_counts = (before.usable == new_counts.usable
                       and before.withdrawn == new_counts.withdrawn
                       and before.excluded == new_counts.excluded)
        same_usable = ([row.response_id for row in previous.usable_responses]
                       == [row.response_id for row in new_usable])
        if same_counts and same_usable:
            return (f"reissued from response-set version {previous.set_version} with "
                    "unchanged counts and usable enumeration")
        return (f"reissued from response-set version {previous.set_version} for window "
                f"{window_start}..{window_end}: usable {before.usable} -> "
                f"{new_counts.usable}, withdrawn {before.withdrawn} -> "
                f"{new_counts.withdrawn}, excluded {before.excluded} -> "
                f"{new_counts.excluded}")

    @tool
    def issue_response_set(self, brief_version: str, form_version: int, window_start: str,
                           window_end: str,
                           outside_window_reason: Optional[str] = None) -> dict:
        """Freezes the fieldwork evidence for a window into the next response-set version.

        Counts usable, withdrawn and excluded responses whose capture instant falls inside
        the window's inclusive local dates and enumerates the usable ones; total_collected
        always equals usable + withdrawn + excluded. Records stored EXCLUDED/OUT_OF_WINDOW
        are reported only in out_of_window_excluded_total. The previously current version
        becomes SUPERSEDED with a reason derived from later response events while its own
        counts and enumeration stay unchanged.

        Args:
            brief_version: Cited StudyDesk brief version; must be "2".
            form_version: Published form version the usable in-window responses cite, 4
                at open.
            window_start: First inclusive local fieldwork date, YYYY-MM-DD.
            window_end: Last inclusive local fieldwork date, YYYY-MM-DD.
            outside_window_reason: Stated reason permitting a window that extends outside
                the brief fieldwork window 2026-07-06..2026-07-17; omit for a normal set.

        Returns:
            dict: set_version, window, issued_at, status, counts,
            out_of_window_excluded_total, enumeration counts, superseded_set_version and
            content_digest.
        """
        if brief_version != self.config.brief.brief_version:
            return _err(
                "BRIEF_VERSION_MISMATCH",
                f"brief_version must be \"{self.config.brief.brief_version}\", the StudyDesk "
                f"brief version in force; got {brief_version!r}",
                "brief_version",
            )
        if isinstance(form_version, bool) or not isinstance(form_version, int):
            return _err(
                "INVALID_ARGUMENT",
                "form_version must be an integer form version number such as 4",
                "form_version",
            )
        version = self._version(form_version)
        if version is None:
            return _err(
                "VERSION_NOT_FOUND",
                f"form version {form_version} does not exist",
                "form_version",
            )
        if version.status == "DRAFT":
            return _err(
                "FORM_VERSION_NOT_PUBLISHED",
                f"form version {form_version} is still a DRAFT and cannot be cited by a "
                "response set",
                "form_version",
            )
        start = _parse_date(window_start)
        if start is None:
            return _err("INVALID_DATE", "window_start must be a local date YYYY-MM-DD, e.g. "
                        "2026-07-06", "window_start")
        end = _parse_date(window_end)
        if end is None:
            return _err("INVALID_DATE", "window_end must be a local date YYYY-MM-DD, e.g. "
                        "2026-07-17", "window_end")
        if start > end:
            return _err(
                "INVALID_WINDOW",
                f"window_start {window_start} is after window_end {window_end}",
                "window_start",
            )
        brief_start = date.fromisoformat(self.config.brief.fieldwork_window_start)
        brief_end = date.fromisoformat(self.config.brief.fieldwork_window_end)
        outside = start < brief_start or end > brief_end
        if outside and (outside_window_reason is None
                        or not isinstance(outside_window_reason, str)
                        or not outside_window_reason.strip()):
            return _err(
                "WINDOW_OUTSIDE_BRIEF",
                f"window {window_start}..{window_end} extends outside the brief fieldwork "
                f"window {self.config.brief.fieldwork_window_start}.."
                f"{self.config.brief.fieldwork_window_end}; supply outside_window_reason to "
                "issue anyway",
                "window_end" if end > brief_end else "window_start",
            )
        for rid in sorted(self.config.responses):
            resp = self.config.responses[rid]
            if resp.usability_status != "USABLE":
                continue
            if not _in_window(resp.captured_at, window_start, window_end):
                continue
            if resp.form_version != form_version:
                return _err(
                    "FORM_VERSION_MISMATCH",
                    f"response {rid} captured in this window cites form version "
                    f"{resp.form_version}, not {form_version}",
                    "form_version",
                )
        usable, withdrawn, excluded, out_of_window_total = self._enumerate_window(
            window_start, window_end
        )
        counts = SetCounts(
            usable=len(usable),
            withdrawn=len(withdrawn),
            excluded=len(excluded),
            total_collected=len(usable) + len(withdrawn) + len(excluded),
        )
        if counts.usable + counts.withdrawn + counts.excluded != counts.total_collected:
            return _err(
                "COUNT_RECONCILIATION_FAILED",
                "the computed counts do not reconcile; no response-set version was issued",
                "counts",
            )
        previous_current = None
        for row in self.config.response_sets.values():
            if row.status == "CURRENT":
                if previous_current is None or row.set_version > previous_current.set_version:
                    previous_current = row
        next_version = max(int(k) for k in self.config.response_sets) + 1
        now_local = self._now()
        issued = ResponseSetVersion(
            set_version=next_version,
            brief_version=brief_version,
            form_version=form_version,
            window_start=window_start,
            window_end=window_end,
            issued_at=now_local,
            status="CURRENT",
            superseded_by=None,
            supersession_reason=None,
            counts=counts,
            out_of_window_excluded_total=out_of_window_total,
            usable_responses=usable,
            withdrawn_responses=withdrawn,
            excluded_responses=excluded,
            last_event_sequence=self._next_event_sequence() - 1,
            content_digest=_set_digest(counts, usable),
        )
        superseded_version = None
        if previous_current is not None:
            previous_current.supersession_reason = self._supersession_reason(
                previous_current, counts, usable, window_start, window_end
            )
            previous_current.status = "SUPERSEDED"
            previous_current.superseded_by = next_version
            superseded_version = previous_current.set_version
        self.config.response_sets[str(next_version)] = issued
        payload = self._render_set_header(issued)
        payload["usable_response_count"] = len(usable)
        payload["withdrawn_response_count"] = len(withdrawn)
        payload["excluded_response_count"] = len(excluded)
        payload["superseded_set_version"] = superseded_version
        payload["content_digest"] = issued.content_digest
        return payload

    @tool
    def list_response_sets(self, status: Optional[str] = None) -> dict:
        """Lists the numbered response-set versions, newest first.

        Args:
            status: Restrict to CURRENT or SUPERSEDED; omit to list all versions.

        Returns:
            dict: elements newest first with set_version, cited versions, window,
            issued_at, status, superseded_by, supersession_reason and counts, plus total.
        """
        if status is not None and status not in SET_STATUSES:
            return _err(
                "INVALID_ARGUMENT",
                f"status must be one of {', '.join(SET_STATUSES)}",
                "status",
            )
        elements = []
        for number in sorted((int(k) for k in self.config.response_sets), reverse=True):
            row = self.config.response_sets[str(number)]
            if status is not None and row.status != status:
                continue
            elements.append(self._render_set_header(row))
        return {"elements": elements, "total": len(elements)}

    @tool
    def get_response_set(self, set_version: int, usable_page: int = 1,
                         usable_page_size: int = 100) -> dict:
        """Reads one response-set version in full, including its usable enumeration.

        Any version, CURRENT or SUPERSEDED, stays readable. Answers carry 1-5 scale values
        as integers so a peer can compute rating means from the exact enumeration it pinned.

        Args:
            set_version: Response-set version number, e.g. 2.
            usable_page: 1-based page of the usable enumeration; defaults to 1.
            usable_page_size: Usable rows per page 1-500; defaults to 100.

        Returns:
            dict: the header, counts, out_of_window_excluded_total, status and supersession
            fields, one page of usable_responses with usable_total, and the complete
            withdrawn_responses and excluded_responses.
        """
        if isinstance(set_version, bool) or not isinstance(set_version, int):
            return _err("INVALID_ARGUMENT", "set_version must be an integer response-set "
                        "version number", "set_version")
        row = self.config.response_sets.get(str(set_version))
        if row is None:
            return _err(
                "SET_VERSION_NOT_FOUND",
                f"response-set version {set_version} has not been issued",
                "set_version",
            )
        for name, value in (("usable_page", usable_page),
                            ("usable_page_size", usable_page_size)):
            if isinstance(value, bool) or not isinstance(value, int):
                return _err("INVALID_ARGUMENT", f"{name} must be an integer", name)
        if usable_page < 1:
            return _err("INVALID_ARGUMENT", "usable_page must be 1 or greater",
                        "usable_page")
        if not 1 <= usable_page_size <= 500:
            return _err("INVALID_ARGUMENT", "usable_page_size must be between 1 and 500",
                        "usable_page_size")
        payload = self._render_set_header(row)
        offset = (usable_page - 1) * usable_page_size
        page_rows = row.usable_responses[offset:offset + usable_page_size]
        payload["usable_total"] = len(row.usable_responses)
        payload["usable_page"] = usable_page
        payload["usable_page_size"] = usable_page_size
        payload["usable_responses"] = [self._render_usable_row(r) for r in page_rows]
        payload["withdrawn_responses"] = [r.model_dump() for r in row.withdrawn_responses]
        payload["excluded_responses"] = [r.model_dump() for r in row.excluded_responses]
        payload["content_digest"] = row.content_digest
        return payload


def advance(state: dict, new_time: str) -> dict:
    """Advances the stored clock; no other time-driven effect exists at this desk."""
    state = dict(state)
    state["current_time"] = new_time
    return state


TOOL_CLASS = FieldDesk
