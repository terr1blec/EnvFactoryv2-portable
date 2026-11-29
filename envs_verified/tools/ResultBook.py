"""ResultBook - Northbridge Evening School course-office official result register."""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

TERM_CODE = "SU-2026-EVE"
SCHOOL_NAME = "Northbridge Evening School"
TIME_ZONE = "America/New_York"
UTC_OFFSET_MINUTES = -240

RESULT_CODES: Dict[str, str] = {
    "PASS": "Pass",
    "FAIL": "Fail",
    "INCOMPLETE": "Incomplete",
}
ENTRY_VISIBILITIES = ["INTERNAL", "LEARNER_VISIBLE"]
ENTRY_STATUSES = ["CURRENT", "SUPERSEDED", "VOID"]
VOID_REASON_CODES = [
    "MISTAKEN_IDENTITY",
    "WRONG_ASSIGNMENT_VERSION",
    "WRONG_SUBMISSION_VERSION",
    "DUPLICATE_ENTRY",
    "CLERICAL_ERROR",
]
DECISION_VOID_REASON_CODES = [
    "WRONG_LEARNER",
    "WRONG_SECTION",
    "WRONG_SUBMISSION_VERSION",
    "WRONG_RESULT_CODE",
    "WRONG_DECISION_TIME",
    "DUPLICATE_DECISION",
]
DECISION_STANDINGS = ["RECORDED", "SUPERSEDED", "VOIDED"]
NOTICE_TYPES = ["RESULT", "CORRECTION"]
LATENESS_LABELS = ["ON_TIME", "LATE"]
ENROLLMENT_STATUSES = ["ACTIVE", "WITHDRAWN", "COMPLETED"]
EVENT_KINDS = [
    "CASE_MIRRORED",
    "CASE_REFRESHED",
    "DECISION_RECORDED",
    "DECISION_VOIDED",
    "ENTRY_RECORDED",
    "ENTRY_CORRECTED",
    "ENTRY_PUBLISHED",
    "ENTRY_SUPERSEDED",
    "ENTRY_VOIDED",
]


# --------------------------------------------------------------------------- #
# small helpers
# --------------------------------------------------------------------------- #
def _parse_instant(value: object) -> Optional[datetime]:
    """Parse an ISO-8601 instant that carries an explicit offset; naive input is refused."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text[-1] in ("Z", "z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc)


def _format_instant(moment: datetime) -> str:
    utc = moment.astimezone(timezone.utc)
    base = utc.strftime("%Y-%m-%dT%H:%M:%S")
    if utc.microsecond:
        base += "." + ("%06d" % utc.microsecond).rstrip("0")
    return base + "Z"


def _local_text(moment: datetime, offset_minutes: int) -> str:
    zone = timezone(timedelta(minutes=offset_minutes))
    return moment.astimezone(zone).isoformat(timespec="seconds")


def _num(value: float) -> object:
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def _is_str(value: object) -> bool:
    return isinstance(value, str)


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_num(value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(float(value))


def _dec(value: object) -> Decimal:
    return Decimal(str(value))


# --------------------------------------------------------------------------- #
# models
# --------------------------------------------------------------------------- #
class RubricMark(BaseModel):
    criterion_ref: str
    criterion_label: str
    points_awarded: float
    points_possible: float


class TermCalendar(BaseModel):
    term_code: str
    school_name: str
    term_start_at: str
    term_end_at: str
    time_zone: str
    utc_offset_minutes: int


class SectionOffering(BaseModel):
    section_reference: str
    course_code: str
    section_code: str
    course_title: str
    term_code: str


class LearnerProgressCase(BaseModel):
    progress_case_ref: str
    learner_reference: str
    learner_display_name: str
    course_code: str
    section_code: str
    section_reference: str
    term_code: str
    enrollment_status: Literal["ACTIVE", "WITHDRAWN", "COMPLETED"]
    roster_version_number: int = Field(ge=1)
    recorded_at: str
    updated_at: str


class GradingDecisionRecord(BaseModel):
    decision_key: str = ""
    progress_case_ref: str
    decision_ref: str
    decision_version_number: int = Field(ge=1)
    learner_reference: str
    section_reference: str
    assignment_ref: str
    assignment_version_label: str
    submission_version_ref: str
    submission_received_at: str
    attachment_file_name: str
    attachment_sha256: str
    extension_ref: Optional[str] = None
    effective_due_at: Optional[str] = None
    lateness_label: Literal["ON_TIME", "LATE"]
    result_code: Literal["PASS", "FAIL", "INCOMPLETE"]
    rubric_marks: List[RubricMark]
    total_points_awarded: float
    total_points_possible: float
    feedback: str
    decided_by_tutor_reference: str
    decided_at: str
    standing: Literal["RECORDED", "SUPERSEDED", "VOIDED"] = "RECORDED"
    supersedes_decision_version_number: Optional[int] = None
    void_reason_code: Optional[str] = None
    void_note: Optional[str] = None
    recorded_at: str


class GradebookEntry(BaseModel):
    gradebook_entry_ref: str
    progress_case_ref: str
    learner_reference: str
    assignment_ref: str
    latest_version_number: int = 0
    current_version_number: Optional[int] = None
    created_at: str
    updated_at: str


class GradebookEntryVersion(BaseModel):
    version_key: str = ""
    gradebook_entry_ref: str
    version_number: int = Field(ge=1)
    progress_case_ref: str
    learner_reference: str
    assignment_ref: str
    assignment_version_label: str
    decision_ref: str
    decision_version_number: int
    submission_version_ref: str
    attachment_file_name: str
    attachment_sha256: str
    extension_ref: Optional[str] = None
    effective_due_at: Optional[str] = None
    lateness_label: Literal["ON_TIME", "LATE"]
    result_code: Literal["PASS", "FAIL", "INCOMPLETE"]
    rubric_marks: List[RubricMark]
    total_points_awarded: float
    total_points_possible: float
    feedback: str
    recorded_by_staff_reference: str
    recorded_at: str
    visibility: Literal["INTERNAL", "LEARNER_VISIBLE"] = "INTERNAL"
    published_at: Optional[str] = None
    entry_status: Literal["CURRENT", "SUPERSEDED", "VOID"] = "CURRENT"
    supersedes_version_number: Optional[int] = None
    superseded_by_version_number: Optional[int] = None
    void_reason_code: Optional[str] = None
    void_note: Optional[str] = None
    voided_at: Optional[str] = None
    change_reason: Optional[str] = None
    notice_type: Optional[Literal["RESULT", "CORRECTION"]] = None


class ResultEvent(BaseModel):
    event_ref: str
    event_kind: Literal[
        "CASE_MIRRORED",
        "CASE_REFRESHED",
        "DECISION_RECORDED",
        "DECISION_VOIDED",
        "ENTRY_RECORDED",
        "ENTRY_CORRECTED",
        "ENTRY_PUBLISHED",
        "ENTRY_SUPERSEDED",
        "ENTRY_VOIDED",
    ]
    subject_ref: str
    progress_case_ref: Optional[str] = None
    gradebook_entry_ref: Optional[str] = None
    entry_version_number: Optional[int] = None
    decision_ref: Optional[str] = None
    changed_fields: List[str] = Field(default_factory=list)
    occurred_at: str
    local_time: str


_SEED_CASE_REF = "PC-DATA-110-EN-01-NS-2026-00417"


def _opening_cases() -> Dict[str, LearnerProgressCase]:
    case = LearnerProgressCase(
        progress_case_ref=_SEED_CASE_REF,
        learner_reference="NS-2026-00417",
        learner_display_name="Maya Chen",
        course_code="DATA-110-EN",
        section_code="01",
        section_reference="DATA-110-EN-01",
        term_code=TERM_CODE,
        enrollment_status="ACTIVE",
        roster_version_number=4,
        recorded_at="2026-07-20T22:00:00Z",
        updated_at="2026-07-20T22:00:00Z",
    )
    return {case.progress_case_ref: case}


def _opening_sections() -> Dict[str, SectionOffering]:
    section = SectionOffering(
        section_reference="DATA-110-EN-01",
        course_code="DATA-110-EN",
        section_code="01",
        course_title="Practical Data Analysis",
        term_code=TERM_CODE,
    )
    return {section.section_reference: section}


def _opening_events() -> Dict[str, ResultEvent]:
    event = ResultEvent(
        event_ref="EV-000001",
        event_kind="CASE_MIRRORED",
        subject_ref=_SEED_CASE_REF,
        progress_case_ref=_SEED_CASE_REF,
        gradebook_entry_ref=None,
        entry_version_number=None,
        decision_ref=None,
        changed_fields=[],
        occurred_at="2026-07-20T22:00:00Z",
        local_time="2026-07-20T18:00:00-04:00",
    )
    return {event.event_ref: event}


class ResultBookState(BaseModel):
    current_time: str = "2026-07-20T22:00:00+00:00"
    term: TermCalendar = TermCalendar(
        term_code=TERM_CODE,
        school_name=SCHOOL_NAME,
        term_start_at="2026-07-06T04:00:00Z",
        term_end_at="2026-08-29T03:59:00Z",
        time_zone=TIME_ZONE,
        utc_offset_minutes=UTC_OFFSET_MINUTES,
    )
    sections: Dict[str, SectionOffering] = Field(default_factory=_opening_sections)
    progress_cases: Dict[str, LearnerProgressCase] = Field(default_factory=_opening_cases)
    grading_decisions: Dict[str, GradingDecisionRecord] = Field(default_factory=dict)
    gradebook_entries: Dict[str, GradebookEntry] = Field(default_factory=dict)
    entry_versions: Dict[str, GradebookEntryVersion] = Field(default_factory=dict)
    result_events: Dict[str, ResultEvent] = Field(default_factory=_opening_events)
    event_seq: int = 1


DATABASE_SCHEMA = [
    RubricMark,
    TermCalendar,
    SectionOffering,
    LearnerProgressCase,
    GradingDecisionRecord,
    GradebookEntry,
    GradebookEntryVersion,
    ResultEvent,
    ResultBookState,
]


AUTHORING_POLICY = {
    "seed": [
        "/progress_cases",
        "/grading_decisions",
        "/gradebook_entries",
        "/entry_versions",
        "/result_events",
    ],
    "advance": [
        "/grading_decisions",
        "/result_events",
    ],
    "protected": [
        "/current_time",
        "/event_seq",
        "/term",
        "/sections",
    ],
    "collections": {
        "/progress_cases": {"key": "progress_case_ref"},
        "/grading_decisions": {"key": "decision_key"},
        "/gradebook_entries": {"key": "gradebook_entry_ref"},
        "/entry_versions": {"key": "version_key"},
        "/result_events": {
            "key": "event_ref",
            "counter": "/event_seq",
            "counter_pattern": "^EV-(\\d{6})$",
            "counter_offset": 0,
        },
    },
}


def _rubric_sum(marks: List[dict], field: str) -> Decimal:
    total = Decimal("0")
    for mark in marks:
        total += _dec(mark.get(field))
    return total


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for host-authored Seed/Advance edits (paths are checked by the host)."""
    before = before or {}
    after = after or {}
    sections = after.get("sections") or {}
    term = after.get("term") or {}
    term_code = term.get("term_code")
    cases = after.get("progress_cases") or {}
    decisions = after.get("grading_decisions") or {}
    entries = after.get("gradebook_entries") or {}
    versions = after.get("entry_versions") or {}
    events = after.get("result_events") or {}

    before_term = before.get("term") or {}
    if before_term and term != before_term:
        raise ValueError("term calendar is read-only reference data and cannot be changed")
    before_sections = before.get("sections") or {}
    if before_sections and sections != before_sections:
        raise ValueError("section catalogue is read-only reference data and cannot be changed")

    before_cases = before.get("progress_cases") or {}
    for key, case in cases.items():
        ref = case.get("progress_case_ref")
        if key != ref:
            raise ValueError(
                "progress case %r must be stored under its progress_case_ref %r" % (key, ref)
            )
        section = sections.get(case.get("section_reference"))
        if section is None:
            raise ValueError(
                "progress case %s field section_reference=%r is not a listed section; use one of %s"
                % (ref, case.get("section_reference"), sorted(sections))
            )
        if case.get("course_code") != section.get("course_code") or case.get(
            "section_code"
        ) != section.get("section_code"):
            raise ValueError(
                "progress case %s fields course_code/section_code must be %r/%r from the section catalogue"
                % (ref, section.get("course_code"), section.get("section_code"))
            )
        if case.get("term_code") != section.get("term_code") or case.get("term_code") != term_code:
            raise ValueError(
                "progress case %s field term_code=%r must be %r"
                % (ref, case.get("term_code"), term_code)
            )
        prior = before_cases.get(key)
        if prior:
            for immutable in (
                "learner_reference",
                "section_reference",
                "term_code",
                "course_code",
                "section_code",
                "progress_case_ref",
            ):
                if prior.get(immutable) != case.get(immutable):
                    raise ValueError(
                        "progress case %s field %s is immutable and cannot change from %r to %r"
                        % (ref, immutable, prior.get(immutable), case.get(immutable))
                    )
            if int(case.get("roster_version_number") or 0) < int(
                prior.get("roster_version_number") or 0
            ):
                raise ValueError(
                    "progress case %s field roster_version_number=%r must not decrease from %r"
                    % (ref, case.get("roster_version_number"), prior.get("roster_version_number"))
                )

    for key, dec in decisions.items():
        if key != dec.get("decision_key"):
            raise ValueError(
                "grading decision %r must be stored under its decision_key %r"
                % (key, dec.get("decision_key"))
            )
        case = cases.get(dec.get("progress_case_ref"))
        if case is None:
            raise ValueError(
                "grading decision %s field progress_case_ref=%r is not a known progress case"
                % (key, dec.get("progress_case_ref"))
            )
        if (
            dec.get("learner_reference") != case.get("learner_reference")
            or dec.get("section_reference") != case.get("section_reference")
        ):
            raise ValueError(
                "grading decision %s fields learner_reference/section_reference must be %r/%r from progress case %r"
                % (
                    key,
                    case.get("learner_reference"),
                    case.get("section_reference"),
                    case.get("progress_case_ref"),
                )
            )
        marks = dec.get("rubric_marks") or []
        if not marks:
            raise ValueError("grading decision %s field rubric_marks must not be empty" % key)
        awarded = _rubric_sum(marks, "points_awarded")
        possible = _rubric_sum(marks, "points_possible")
        if awarded != _dec(dec.get("total_points_awarded")):
            raise ValueError(
                "grading decision %s field total_points_awarded=%r must equal the rubric sum %s"
                % (key, dec.get("total_points_awarded"), awarded)
            )
        if possible != _dec(dec.get("total_points_possible")):
            raise ValueError(
                "grading decision %s field total_points_possible=%r must equal the rubric sum %s"
                % (key, dec.get("total_points_possible"), possible)
            )
        if possible <= 0 or awarded > possible:
            raise ValueError(
                "grading decision %s needs total_points_possible > 0 and total_points_awarded <= total_points_possible"
                % key
            )
        received = _parse_instant(dec.get("submission_received_at"))
        decided = _parse_instant(dec.get("decided_at"))
        if received is None or decided is None or decided < received:
            raise ValueError(
                "grading decision %s field decided_at=%r must be an instant at or after submission_received_at=%r"
                % (key, dec.get("decided_at"), dec.get("submission_received_at"))
            )

    for key, entry in entries.items():
        if key != entry.get("gradebook_entry_ref"):
            raise ValueError(
                "gradebook entry %r must be stored under its gradebook_entry_ref %r"
                % (key, entry.get("gradebook_entry_ref"))
            )
        if entry.get("progress_case_ref") not in cases:
            raise ValueError(
                "gradebook entry %s field progress_case_ref=%r is not a known progress case"
                % (key, entry.get("progress_case_ref"))
            )
        chain = [v for v in versions.values() if v.get("gradebook_entry_ref") == key]
        highest = max([int(v.get("version_number") or 0) for v in chain], default=0)
        if int(entry.get("latest_version_number") or 0) != highest:
            raise ValueError(
                "gradebook entry %s field latest_version_number=%r must equal the highest stored version %d"
                % (key, entry.get("latest_version_number"), highest)
            )
        standing = [v for v in chain if v.get("entry_status") == "CURRENT"]
        if len(standing) > 1:
            raise ValueError("gradebook entry %s must have at most one CURRENT version" % key)
        current = entry.get("current_version_number")
        if current is None:
            if standing:
                raise ValueError(
                    "gradebook entry %s field current_version_number is null but version %r is CURRENT"
                    % (key, standing[0].get("version_number"))
                )
        elif not standing or int(standing[0].get("version_number") or 0) != int(current):
            raise ValueError(
                "gradebook entry %s field current_version_number=%r must name the chain's CURRENT version"
                % (key, current)
            )

    used: Dict[str, str] = {}
    for key, ver in versions.items():
        if key != ver.get("version_key"):
            raise ValueError(
                "entry version %r must be stored under its version_key %r"
                % (key, ver.get("version_key"))
            )
        entry = entries.get(ver.get("gradebook_entry_ref"))
        if entry is None:
            raise ValueError(
                "entry version %s field gradebook_entry_ref=%r is not a known chain"
                % (key, ver.get("gradebook_entry_ref"))
            )
        for field in ("progress_case_ref", "learner_reference", "assignment_ref"):
            if ver.get(field) != entry.get(field):
                raise ValueError(
                    "entry version %s field %s=%r must match chain %r value %r"
                    % (key, field, ver.get(field), entry.get("gradebook_entry_ref"), entry.get(field))
                )
        decision_key = "%s#%s" % (ver.get("decision_ref"), ver.get("decision_version_number"))
        decision = decisions.get(decision_key)
        if decision is None:
            raise ValueError(
                "entry version %s field decision_ref/decision_version_number=%r must cite a stored decision"
                % (key, decision_key)
            )
        if decision.get("progress_case_ref") != ver.get("progress_case_ref") or decision.get(
            "assignment_ref"
        ) != ver.get("assignment_ref"):
            raise ValueError(
                "entry version %s must cite a decision of the same progress case and assignment"
                % key
            )
        if ver.get("entry_status") != "VOID":
            if decision_key in used:
                raise ValueError(
                    "decision %s backs both entry version %s and %s; one decision version may back at most one non-void version"
                    % (decision_key, used[decision_key], key)
                )
            used[decision_key] = key
            if decision.get("standing") == "VOIDED":
                raise ValueError(
                    "entry version %s cites voided decision %s; void the entry version or cite a recorded decision"
                    % (key, decision_key)
                )

    before_events = before.get("result_events") or {}
    for key, event in before_events.items():
        if events.get(key) != event:
            raise ValueError(
                "result event %s is append-only and cannot be changed or removed" % key
            )


class ResultBook:
    """Northbridge Evening School course-office register of official results."""

    def __init__(self, config: dict):
        self.config = ResultBookState(**config)

    # ------------------------------------------------------------------ #
    # internal helpers
    # ------------------------------------------------------------------ #
    def _now_dt(self) -> datetime:
        parsed = _parse_instant(self.config.current_time)
        if parsed is None:
            return datetime(2026, 7, 20, 22, 0, tzinfo=timezone.utc)
        return parsed

    def _now(self) -> str:
        return _format_instant(self._now_dt())

    def _local(self, instant: Optional[str]) -> Optional[str]:
        if instant is None:
            return None
        parsed = _parse_instant(instant)
        if parsed is None:
            return None
        return _local_text(parsed, self.config.term.utc_offset_minutes)

    def _err(self, code: str, message: str, field: Optional[str] = None) -> dict:
        error = {"code": code, "message": message}
        if field is not None:
            error["field"] = field
        return {"error": error}

    def _copy(self) -> ResultBookState:
        return self.config.model_copy(deep=True)

    def _commit(self, state: ResultBookState) -> None:
        ResultBookState.model_validate(state.model_dump())
        self.config = state

    def _next_event_ref(self, state: ResultBookState) -> str:
        candidate = int(state.event_seq) + 1
        while "EV-%06d" % candidate in state.result_events:
            candidate += 1
        state.event_seq = candidate
        return "EV-%06d" % candidate

    def _append_event(
        self,
        state: ResultBookState,
        kind: str,
        subject_ref: str,
        progress_case_ref: Optional[str] = None,
        gradebook_entry_ref: Optional[str] = None,
        entry_version_number: Optional[int] = None,
        decision_ref: Optional[str] = None,
        changed_fields: Optional[List[str]] = None,
    ) -> None:
        now = self._now_dt()
        ref = self._next_event_ref(state)
        event = ResultEvent(
            event_ref=ref,
            event_kind=kind,
            subject_ref=subject_ref,
            progress_case_ref=progress_case_ref,
            gradebook_entry_ref=gradebook_entry_ref,
            entry_version_number=entry_version_number,
            decision_ref=decision_ref,
            changed_fields=list(changed_fields or []),
            occurred_at=_format_instant(now),
            local_time=_local_text(now, self.config.term.utc_offset_minutes),
        )
        state.result_events[ref] = event

    def _mark_out(self, mark: RubricMark) -> dict:
        return {
            "criterion_ref": mark.criterion_ref,
            "criterion_label": mark.criterion_label,
            "points_awarded": _num(mark.points_awarded),
            "points_possible": _num(mark.points_possible),
        }

    def _decision_key(self, decision_ref: str, version_number: int) -> str:
        return "%s#%d" % (decision_ref, version_number)

    def _decision_is_later(
        self, new: GradingDecisionRecord, prior: GradingDecisionRecord
    ) -> bool:
        """Strictly-later ordering of two decisions: same chain by version, else by decided_at."""
        if new.decision_ref == prior.decision_ref:
            return new.decision_version_number > prior.decision_version_number
        new_at = _parse_instant(new.decided_at)
        prior_at = _parse_instant(prior.decided_at)
        if new_at is None or prior_at is None:
            return False
        return new_at > prior_at

    def _entry_version_citing(self, decision_ref: str, version_number: int) -> Optional[int]:
        for version in self.config.entry_versions.values():
            if version.entry_status == "VOID":
                continue
            if (
                version.decision_ref == decision_ref
                and version.decision_version_number == version_number
            ):
                return version.version_number
        return None

    def _decision_out(self, decision: GradingDecisionRecord) -> dict:
        return {
            "decision_ref": decision.decision_ref,
            "decision_version_number": decision.decision_version_number,
            "progress_case_ref": decision.progress_case_ref,
            "learner_reference": decision.learner_reference,
            "section_reference": decision.section_reference,
            "assignment_ref": decision.assignment_ref,
            "assignment_version_label": decision.assignment_version_label,
            "submission_version_ref": decision.submission_version_ref,
            "submission_received_at": decision.submission_received_at,
            "attachment_file_name": decision.attachment_file_name,
            "attachment_sha256": decision.attachment_sha256,
            "extension_ref": decision.extension_ref,
            "effective_due_at": decision.effective_due_at,
            "lateness_label": decision.lateness_label,
            "result_code": decision.result_code,
            "rubric_marks": [self._mark_out(m) for m in decision.rubric_marks],
            "total_points_awarded": _num(decision.total_points_awarded),
            "total_points_possible": _num(decision.total_points_possible),
            "feedback": decision.feedback,
            "decided_by_tutor_reference": decision.decided_by_tutor_reference,
            "decided_at": decision.decided_at,
            "standing": decision.standing,
            "supersedes_decision_version_number": decision.supersedes_decision_version_number,
            "void_reason_code": decision.void_reason_code,
            "void_note": decision.void_note,
            "recorded_at": decision.recorded_at,
        }

    def _version_out(self, version: GradebookEntryVersion, full: bool = True) -> dict:
        payload = {
            "version_number": version.version_number,
            "progress_case_ref": version.progress_case_ref,
            "learner_reference": version.learner_reference,
            "assignment_ref": version.assignment_ref,
            "assignment_version_label": version.assignment_version_label,
            "decision_ref": version.decision_ref,
            "decision_version_number": version.decision_version_number,
            "submission_version_ref": version.submission_version_ref,
            "attachment_file_name": version.attachment_file_name,
            "attachment_sha256": version.attachment_sha256,
            "extension_ref": version.extension_ref,
            "effective_due_at": version.effective_due_at,
            "lateness_label": version.lateness_label,
            "result_code": version.result_code,
            "total_points_awarded": _num(version.total_points_awarded),
            "total_points_possible": _num(version.total_points_possible),
            "feedback": version.feedback,
            "visibility": version.visibility,
            "published_at": version.published_at,
            "entry_status": version.entry_status,
            "supersedes_version_number": version.supersedes_version_number,
            "superseded_by_version_number": version.superseded_by_version_number,
            "void_reason_code": version.void_reason_code,
            "notice_type": version.notice_type,
        }
        if full:
            payload["rubric_marks"] = [self._mark_out(m) for m in version.rubric_marks]
            payload["recorded_by_staff_reference"] = version.recorded_by_staff_reference
            payload["recorded_at"] = version.recorded_at
            payload["void_note"] = version.void_note
            payload["voided_at"] = version.voided_at
            payload["change_reason"] = version.change_reason
        return payload

    def _case_out(self, case: LearnerProgressCase) -> dict:
        return {
            "progress_case_ref": case.progress_case_ref,
            "learner_reference": case.learner_reference,
            "learner_display_name": case.learner_display_name,
            "course_code": case.course_code,
            "section_code": case.section_code,
            "section_reference": case.section_reference,
            "term_code": case.term_code,
            "enrollment_status": case.enrollment_status,
            "roster_version_number": case.roster_version_number,
            "recorded_at": case.recorded_at,
            "updated_at": case.updated_at,
        }

    def _chain_versions(self, entry_ref: str) -> List[GradebookEntryVersion]:
        rows = [
            v for v in self.config.entry_versions.values() if v.gradebook_entry_ref == entry_ref
        ]
        rows.sort(key=lambda v: v.version_number)
        return rows

    def _case_chains(self, case_ref: str) -> List[GradebookEntry]:
        rows = [e for e in self.config.gradebook_entries.values() if e.progress_case_ref == case_ref]
        rows.sort(key=lambda e: e.assignment_ref)
        return rows

    def _current_version(self, entry: GradebookEntry) -> Optional[GradebookEntryVersion]:
        if entry.current_version_number is None:
            return None
        key = "%s#%d" % (entry.gradebook_entry_ref, entry.current_version_number)
        return self.config.entry_versions.get(key)

    def _paged(self, limit: object, offset: object) -> object:
        """Validate paging inputs; returns (limit, offset) or an error envelope."""
        if not _is_int(limit) or limit < 1 or limit > 200:
            return self._err(
                "VALIDATION_FAILED", "limit must be an integer between 1 and 200", "limit"
            )
        if not _is_int(offset) or offset < 0:
            return self._err(
                "VALIDATION_FAILED", "offset must be an integer of 0 or greater", "offset"
            )
        return (limit, offset)

    # ------------------------------------------------------------------ #
    # reference and case discovery
    # ------------------------------------------------------------------ #
    @tool
    def get_reference_data(self) -> dict:
        """Return ResultBook's term calendar, section catalogue, closed code sets and current clock.

        Use before any write so mirrors and decisions use listed values only. A pure read that
        never changes state.

        Returns:
            dict with `term`, the listed `sections`, every closed code set (`result_codes`,
            `entry_visibility`, `entry_statuses`, `void_reason_codes`,
            `decision_void_reason_codes`, `decision_standings`, `notice_types`,
            `lateness_labels`, `enrollment_statuses`), plus `current_time` (UTC instant) and
            `current_local_time` in America/New_York.
        """
        term = self.config.term
        return {
            "term": {
                "term_code": term.term_code,
                "school_name": term.school_name,
                "term_start_at": term.term_start_at,
                "term_end_at": term.term_end_at,
                "time_zone": term.time_zone,
                "utc_offset_minutes": term.utc_offset_minutes,
            },
            "sections": [
                {
                    "section_reference": s.section_reference,
                    "course_code": s.course_code,
                    "section_code": s.section_code,
                    "course_title": s.course_title,
                    "term_code": s.term_code,
                }
                for s in sorted(self.config.sections.values(), key=lambda s: s.section_reference)
            ],
            "result_codes": [
                {"code": code, "label": label} for code, label in RESULT_CODES.items()
            ],
            "entry_visibility": list(ENTRY_VISIBILITIES),
            "entry_statuses": list(ENTRY_STATUSES),
            "void_reason_codes": list(VOID_REASON_CODES),
            "decision_void_reason_codes": list(DECISION_VOID_REASON_CODES),
            "decision_standings": list(DECISION_STANDINGS),
            "notice_types": list(NOTICE_TYPES),
            "lateness_labels": list(LATENESS_LABELS),
            "enrollment_statuses": list(ENROLLMENT_STATUSES),
            "current_time": self._now(),
            "current_local_time": self._local(self._now()),
        }

    @tool
    def upsert_progress_case(
        self,
        learner_reference: str,
        learner_display_name: str,
        section_reference: str,
        term_code: str,
        enrollment_status: Literal["ACTIVE", "WITHDRAWN", "COMPLETED"],
        roster_version_number: int,
    ) -> dict:
        """Mirror a RosterDesk enrollment fact into the progress case that keys official results.

        Args:
            learner_reference: RosterDesk learner reference, e.g. NS-2026-00417.
            learner_display_name: Learner name as it appears on the roster.
            section_reference: Listed section key from get_reference_data, e.g. DATA-110-EN-01.
            term_code: Listed term code; only SU-2026-EVE is served.
            enrollment_status: Mirrored roster standing; only ACTIVE permits publication.
            roster_version_number: Roster snapshot version, at least 1 and never decreasing.

        Returns:
            dict of the mirrored case (`progress_case_ref`, derived course/section codes,
            standing, `changed_fields`), or an error envelope with code NOT_FOUND,
            VALIDATION_FAILED or STALE_ROSTER_VERSION.
        """
        for name, value in (
            ("learner_reference", learner_reference),
            ("learner_display_name", learner_display_name),
            ("section_reference", section_reference),
            ("term_code", term_code),
        ):
            if not _is_str(value):
                return self._err("VALIDATION_FAILED", "%s must be a string" % name, name)
        if not _is_int(roster_version_number) or roster_version_number < 1:
            return self._err(
                "VALIDATION_FAILED",
                "roster_version_number must be an integer of 1 or greater",
                "roster_version_number",
            )
        if enrollment_status not in ENROLLMENT_STATUSES:
            return self._err(
                "VALIDATION_FAILED",
                "enrollment_status must be ACTIVE, WITHDRAWN or COMPLETED",
                "enrollment_status",
            )
        if term_code != self.config.term.term_code:
            return self._err(
                "NOT_FOUND",
                "term_code %r is not in the reference catalogue" % term_code,
                "term_code",
            )
        section = self.config.sections.get(section_reference)
        if section is None or section.term_code != term_code:
            return self._err(
                "NOT_FOUND",
                "no listed section %r in term %r" % (section_reference, term_code),
                "section_reference",
            )

        case_ref = "PC-%s-%s" % (section_reference, learner_reference)
        state = self._copy()
        now = self._now()
        existing = state.progress_cases.get(case_ref)
        if existing is None:
            case = LearnerProgressCase(
                progress_case_ref=case_ref,
                learner_reference=learner_reference,
                learner_display_name=learner_display_name,
                course_code=section.course_code,
                section_code=section.section_code,
                section_reference=section_reference,
                term_code=term_code,
                enrollment_status=enrollment_status,
                roster_version_number=roster_version_number,
                recorded_at=now,
                updated_at=now,
            )
            state.progress_cases[case_ref] = case
            self._append_event(
                state,
                "CASE_MIRRORED",
                case_ref,
                progress_case_ref=case_ref,
                changed_fields=[],
            )
            self._commit(state)
            payload = self._case_out(case)
            payload["changed_fields"] = []
            return payload

        if roster_version_number < existing.roster_version_number:
            return self._err(
                "STALE_ROSTER_VERSION",
                "roster_version_number %d is lower than the mirrored version %d"
                % (roster_version_number, existing.roster_version_number),
                "roster_version_number",
            )
        if roster_version_number == existing.roster_version_number:
            payload = self._case_out(existing)
            payload["changed_fields"] = []
            return payload

        changed: List[str] = []
        if existing.learner_display_name != learner_display_name:
            existing.learner_display_name = learner_display_name
            changed.append("learner_display_name")
        if existing.enrollment_status != enrollment_status:
            existing.enrollment_status = enrollment_status
            changed.append("enrollment_status")
        existing.roster_version_number = roster_version_number
        changed.append("roster_version_number")
        existing.updated_at = now
        state.progress_cases[case_ref] = existing
        self._append_event(
            state,
            "CASE_REFRESHED",
            case_ref,
            progress_case_ref=case_ref,
            changed_fields=changed,
        )
        self._commit(state)
        payload = self._case_out(existing)
        payload["changed_fields"] = changed
        return payload

    @tool
    def list_progress_cases(
        self,
        learner_reference: Optional[str] = None,
        section_reference: Optional[str] = None,
        term_code: Optional[str] = None,
        enrollment_status: Optional[Literal["ACTIVE", "WITHDRAWN", "COMPLETED"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List mirrored progress cases with the gradebook entry chains on file for each.

        Args:
            learner_reference: Exact learner reference to match, e.g. NS-2026-00417.
            section_reference: Exact section key to match, e.g. DATA-110-EN-01.
            term_code: Exact term code to match, e.g. SU-2026-EVE.
            enrollment_status: ACTIVE, WITHDRAWN or COMPLETED.
            limit: Page size, 1-200. Defaults to 50.
            offset: Zero-based row offset for paging. Defaults to 0.

        Returns:
            dict with `cases` (each carrying `progress_case_ref`, mirrored standing and an
            `entries` array of `gradebook_entry_ref`, `assignment_ref`,
            `latest_version_number`, `current_version_number`), plus `total`, `limit`,
            `offset`. `cases` is empty when nothing matches.
        """
        for name, value in (
            ("learner_reference", learner_reference),
            ("section_reference", section_reference),
            ("term_code", term_code),
        ):
            if value is not None and not _is_str(value):
                return self._err("VALIDATION_FAILED", "%s must be a string" % name, name)
        if enrollment_status is not None and enrollment_status not in ENROLLMENT_STATUSES:
            return self._err(
                "VALIDATION_FAILED",
                "enrollment_status must be ACTIVE, WITHDRAWN or COMPLETED",
                "enrollment_status",
            )
        paging = self._paged(limit, offset)
        if isinstance(paging, dict):
            return paging
        rows = list(self.config.progress_cases.values())
        if learner_reference is not None:
            rows = [r for r in rows if r.learner_reference == learner_reference]
        if section_reference is not None:
            rows = [r for r in rows if r.section_reference == section_reference]
        if term_code is not None:
            rows = [r for r in rows if r.term_code == term_code]
        if enrollment_status is not None:
            rows = [r for r in rows if r.enrollment_status == enrollment_status]
        rows.sort(key=lambda r: (r.learner_reference, r.section_reference))
        total = len(rows)
        window = rows[offset : offset + limit]
        cases = []
        for case in window:
            row = self._case_out(case)
            row["entries"] = [
                {
                    "gradebook_entry_ref": chain.gradebook_entry_ref,
                    "assignment_ref": chain.assignment_ref,
                    "latest_version_number": chain.latest_version_number,
                    "current_version_number": chain.current_version_number,
                }
                for chain in self._case_chains(case.progress_case_ref)
            ]
            cases.append(row)
        return {"cases": cases, "total": total, "limit": limit, "offset": offset}

    # ------------------------------------------------------------------ #
    # grading decisions
    # ------------------------------------------------------------------ #
    @tool
    def record_grading_decision(
        self,
        progress_case_ref: str,
        decision_ref: str,
        decision_version_number: int,
        learner_reference: str,
        section_reference: str,
        assignment_ref: str,
        assignment_version_label: str,
        submission_version_ref: str,
        submission_received_at: str,
        attachment_file_name: str,
        attachment_sha256: str,
        lateness_label: Literal["ON_TIME", "LATE"],
        result_code: Literal["PASS", "FAIL", "INCOMPLETE"],
        rubric_marks: List[Dict[str, Union[str, int, float]]],
        total_points_awarded: float,
        total_points_possible: float,
        feedback: str,
        decided_by_tutor_reference: str,
        decided_at: str,
        extension_ref: Optional[str] = None,
        effective_due_at: Optional[str] = None,
        supersedes_decision_version_number: Optional[int] = None,
    ) -> dict:
        """Mirror one numbered GradingDesk assessment decision; the only authority for a result.

        Args:
            progress_case_ref: Case key from upsert_progress_case or list_progress_cases.
            decision_ref: GradingDesk decision identifier, e.g. GD-A3-NS-2026-00417.
            decision_version_number: Version on that chain; strictly greater than any stored one.
            learner_reference: Learner assessed; must equal the case learner.
            section_reference: Section assessed in; must equal the case section.
            assignment_ref: Assignment identity, e.g. A3; keys the gradebook entry chain.
            assignment_version_label: Marking basis, e.g. A3-v1.
            submission_version_ref: HandInBox submission version assessed, e.g. S-2026-0719-v2.
            submission_received_at: Receipt instant of that submission, ISO-8601 with offset.
            attachment_file_name: File name of the attachment the tutor assessed.
            attachment_sha256: SHA-256 checksum of that attachment.
            lateness_label: ON_TIME or LATE as asserted by the tutor; stored as asserted.
            result_code: PASS, FAIL or INCOMPLETE.
            rubric_marks: Ordered marks, each with criterion_ref, criterion_label,
                points_awarded and points_possible; totals must equal the rubric sums.
            total_points_awarded: Rubric total; must equal the sum of points_awarded.
            total_points_possible: Rubric maximum; sum of points_possible and greater than zero.
            feedback: Learner-visible feedback text, copied unchanged into entry versions.
            decided_by_tutor_reference: Staff reference of the assessing tutor.
            decided_at: Assessment instant, at or after the receipt and not after current_time.
            extension_ref: Extension cited, or null when none applies.
            effective_due_at: Due instant that extension produced, or null with no extension.
            supersedes_decision_version_number: Earlier version on this chain it replaces.

        Returns:
            dict of the stored decision row (`decision_ref`, `decision_version_number`,
            `standing`, cited submission and result fields), or an error envelope with code
            NOT_FOUND, DECISION_CASE_MISMATCH, VALIDATION_FAILED, DECISION_VERSION_EXISTS or
            SUPERSEDES_NOT_CURRENT.
        """
        for name, value in (
            ("progress_case_ref", progress_case_ref),
            ("decision_ref", decision_ref),
            ("learner_reference", learner_reference),
            ("section_reference", section_reference),
            ("assignment_ref", assignment_ref),
            ("assignment_version_label", assignment_version_label),
            ("submission_version_ref", submission_version_ref),
            ("attachment_file_name", attachment_file_name),
            ("attachment_sha256", attachment_sha256),
            ("feedback", feedback),
            ("decided_by_tutor_reference", decided_by_tutor_reference),
        ):
            if not _is_str(value):
                return self._err("VALIDATION_FAILED", "%s must be a string" % name, name)
        if not _is_int(decision_version_number) or decision_version_number < 1:
            return self._err(
                "VALIDATION_FAILED",
                "decision_version_number must be an integer of 1 or greater",
                "decision_version_number",
            )
        case = self.config.progress_cases.get(progress_case_ref)
        if case is None:
            return self._err(
                "NOT_FOUND",
                "no progress case %r; mirror it with upsert_progress_case first"
                % progress_case_ref,
                "progress_case_ref",
            )
        if (
            learner_reference != case.learner_reference
            or section_reference != case.section_reference
        ):
            return self._err(
                "DECISION_CASE_MISMATCH",
                "decision learner_reference/section_reference %r/%r must be %r/%r from case %s"
                % (
                    learner_reference,
                    section_reference,
                    case.learner_reference,
                    case.section_reference,
                    progress_case_ref,
                ),
                "learner_reference",
            )
        if result_code not in RESULT_CODES:
            return self._err(
                "VALIDATION_FAILED", "result_code must be PASS, FAIL or INCOMPLETE", "result_code"
            )
        if lateness_label not in LATENESS_LABELS:
            return self._err(
                "VALIDATION_FAILED", "lateness_label must be ON_TIME or LATE", "lateness_label"
            )
        received = _parse_instant(submission_received_at)
        if received is None:
            return self._err(
                "VALIDATION_FAILED",
                "submission_received_at must be an ISO-8601 instant with an offset",
                "submission_received_at",
            )
        decided = _parse_instant(decided_at)
        if decided is None:
            return self._err(
                "VALIDATION_FAILED",
                "decided_at must be an ISO-8601 instant with an offset",
                "decided_at",
            )
        if decided < received:
            return self._err(
                "VALIDATION_FAILED",
                "decided_at must not be earlier than submission_received_at",
                "decided_at",
            )
        if decided > self._now_dt():
            return self._err(
                "VALIDATION_FAILED", "decided_at must not be later than current_time", "decided_at"
            )
        if (extension_ref is None) != (effective_due_at is None):
            return self._err(
                "VALIDATION_FAILED",
                "extension_ref and effective_due_at must both be supplied or both be null",
                "effective_due_at",
            )
        if extension_ref is not None and not _is_str(extension_ref):
            return self._err(
                "VALIDATION_FAILED", "extension_ref must be a string or null", "extension_ref"
            )
        if effective_due_at is not None and _parse_instant(effective_due_at) is None:
            return self._err(
                "VALIDATION_FAILED",
                "effective_due_at must be an ISO-8601 instant with an offset or null",
                "effective_due_at",
            )
        if not isinstance(rubric_marks, list) or not rubric_marks:
            return self._err(
                "VALIDATION_FAILED",
                "rubric_marks must be a non-empty array of mark objects",
                "rubric_marks",
            )
        marks: List[RubricMark] = []
        for index, raw in enumerate(rubric_marks):
            if not isinstance(raw, dict):
                return self._err(
                    "VALIDATION_FAILED",
                    "rubric_marks[%d] must be an object" % index,
                    "rubric_marks",
                )
            for key in ("criterion_ref", "criterion_label"):
                if not _is_str(raw.get(key)):
                    return self._err(
                        "VALIDATION_FAILED",
                        "rubric_marks[%d].%s must be a string" % (index, key),
                        "rubric_marks",
                    )
            for key in ("points_awarded", "points_possible"):
                if not _is_num(raw.get(key)):
                    return self._err(
                        "VALIDATION_FAILED",
                        "rubric_marks[%d].%s must be a finite number" % (index, key),
                        "rubric_marks",
                    )
            marks.append(
                RubricMark(
                    criterion_ref=raw.get("criterion_ref"),
                    criterion_label=raw.get("criterion_label"),
                    points_awarded=float(raw.get("points_awarded")),
                    points_possible=float(raw.get("points_possible")),
                )
            )
        for name, value in (
            ("total_points_awarded", total_points_awarded),
            ("total_points_possible", total_points_possible),
        ):
            if not _is_num(value):
                return self._err(
                    "VALIDATION_FAILED", "%s must be a finite number" % name, name
                )
        awarded = _dec(total_points_awarded)
        possible = _dec(total_points_possible)
        sum_awarded = sum((_dec(m.points_awarded) for m in marks), Decimal("0"))
        sum_possible = sum((_dec(m.points_possible) for m in marks), Decimal("0"))
        if awarded != sum_awarded:
            return self._err(
                "VALIDATION_FAILED",
                "total_points_awarded %s must equal the rubric sum %s"
                % (awarded, sum_awarded),
                "total_points_awarded",
            )
        if possible != sum_possible:
            return self._err(
                "VALIDATION_FAILED",
                "total_points_possible %s must equal the rubric sum %s"
                % (possible, sum_possible),
                "total_points_possible",
            )
        if possible <= 0:
            return self._err(
                "VALIDATION_FAILED",
                "total_points_possible must be greater than zero",
                "total_points_possible",
            )
        if awarded > possible:
            return self._err(
                "VALIDATION_FAILED",
                "total_points_awarded must not exceed total_points_possible",
                "total_points_awarded",
            )

        chain = [
            d for d in self.config.grading_decisions.values() if d.decision_ref == decision_ref
        ]
        highest = max([d.decision_version_number for d in chain], default=0)
        key = self._decision_key(decision_ref, decision_version_number)
        if key in self.config.grading_decisions or decision_version_number <= highest:
            return self._err(
                "DECISION_VERSION_EXISTS",
                "decision %s version %d already exists or is not greater than the chain's version %d"
                % (decision_ref, decision_version_number, highest),
                "decision_version_number",
            )
        target: Optional[GradingDecisionRecord] = None
        if supersedes_decision_version_number is not None:
            if not _is_int(supersedes_decision_version_number):
                return self._err(
                    "VALIDATION_FAILED",
                    "supersedes_decision_version_number must be an integer or null",
                    "supersedes_decision_version_number",
                )
            target_key = self._decision_key(decision_ref, supersedes_decision_version_number)
            target = self.config.grading_decisions.get(target_key)
            if target is None or supersedes_decision_version_number != highest:
                return self._err(
                    "SUPERSEDES_NOT_CURRENT",
                    "supersedes_decision_version_number must name the chain's current highest version %d"
                    % highest,
                    "supersedes_decision_version_number",
                )
            if target.standing == "VOIDED":
                return self._err(
                    "SUPERSEDES_NOT_CURRENT",
                    "decision %s version %d is VOIDED and cannot be superseded"
                    % (decision_ref, supersedes_decision_version_number),
                    "supersedes_decision_version_number",
                )

        state = self._copy()
        now = self._now()
        record = GradingDecisionRecord(
            decision_key=key,
            progress_case_ref=progress_case_ref,
            decision_ref=decision_ref,
            decision_version_number=decision_version_number,
            learner_reference=learner_reference,
            section_reference=section_reference,
            assignment_ref=assignment_ref,
            assignment_version_label=assignment_version_label,
            submission_version_ref=submission_version_ref,
            submission_received_at=_format_instant(received),
            attachment_file_name=attachment_file_name,
            attachment_sha256=attachment_sha256,
            extension_ref=extension_ref,
            effective_due_at=(
                _format_instant(_parse_instant(effective_due_at))
                if effective_due_at is not None
                else None
            ),
            lateness_label=lateness_label,
            result_code=result_code,
            rubric_marks=marks,
            total_points_awarded=float(awarded),
            total_points_possible=float(possible),
            feedback=feedback,
            decided_by_tutor_reference=decided_by_tutor_reference,
            decided_at=_format_instant(decided),
            standing="RECORDED",
            supersedes_decision_version_number=supersedes_decision_version_number,
            void_reason_code=None,
            void_note=None,
            recorded_at=now,
        )
        state.grading_decisions[key] = record
        if target is not None:
            state.grading_decisions[target.decision_key].standing = "SUPERSEDED"
        self._append_event(
            state,
            "DECISION_RECORDED",
            decision_ref,
            progress_case_ref=progress_case_ref,
            decision_ref=decision_ref,
            changed_fields=["standing"],
        )
        self._commit(state)
        return self._decision_out(self.config.grading_decisions[key])

    @tool
    def list_grading_decisions(
        self,
        progress_case_ref: Optional[str] = None,
        decision_ref: Optional[str] = None,
        learner_reference: Optional[str] = None,
        assignment_ref: Optional[str] = None,
        standing: Optional[Literal["RECORDED", "SUPERSEDED", "VOIDED"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List mirrored GradingDesk decisions with their standing and citing entry version.

        Args:
            progress_case_ref: Case key to filter on.
            decision_ref: Decision chain to filter on, e.g. GD-A3-NS-2026-00417.
            learner_reference: Learner reference to filter on, e.g. NS-2026-00417.
            assignment_ref: Assignment identity to filter on, e.g. A3.
            standing: RECORDED, SUPERSEDED or VOIDED.
            limit: Page size, 1-200. Defaults to 50.
            offset: Zero-based row offset for paging. Defaults to 0.

        Returns:
            dict with `decisions` ordered by `decision_ref` then version, each row carrying the
            cited submission, assignment version, extension, result code, `standing` and
            `entry_version_citing` (or null), plus `total`, `limit`, `offset`.
        """
        for name, value in (
            ("progress_case_ref", progress_case_ref),
            ("decision_ref", decision_ref),
            ("learner_reference", learner_reference),
            ("assignment_ref", assignment_ref),
        ):
            if value is not None and not _is_str(value):
                return self._err("VALIDATION_FAILED", "%s must be a string" % name, name)
        if standing is not None and standing not in DECISION_STANDINGS:
            return self._err(
                "VALIDATION_FAILED",
                "standing must be RECORDED, SUPERSEDED or VOIDED",
                "standing",
            )
        paging = self._paged(limit, offset)
        if isinstance(paging, dict):
            return paging
        rows = list(self.config.grading_decisions.values())
        if progress_case_ref is not None:
            rows = [r for r in rows if r.progress_case_ref == progress_case_ref]
        if decision_ref is not None:
            rows = [r for r in rows if r.decision_ref == decision_ref]
        if learner_reference is not None:
            rows = [r for r in rows if r.learner_reference == learner_reference]
        if assignment_ref is not None:
            rows = [r for r in rows if r.assignment_ref == assignment_ref]
        if standing is not None:
            rows = [r for r in rows if r.standing == standing]
        rows.sort(key=lambda r: (r.decision_ref, r.decision_version_number))
        total = len(rows)
        window = rows[offset : offset + limit]
        decisions = []
        for row in window:
            payload = self._decision_out(row)
            payload["entry_version_citing"] = self._entry_version_citing(
                row.decision_ref, row.decision_version_number
            )
            decisions.append(payload)
        return {
            "decisions": decisions,
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    @tool
    def void_grading_decision(
        self,
        decision_ref: str,
        decision_version_number: int,
        void_reason_code: Literal[
            "WRONG_LEARNER",
            "WRONG_SECTION",
            "WRONG_SUBMISSION_VERSION",
            "WRONG_RESULT_CODE",
            "WRONG_DECISION_TIME",
            "DUPLICATE_DECISION",
        ],
        void_note: str,
    ) -> dict:
        """Void a mis-recorded grading decision so no entry version can ever rest on it.

        Args:
            decision_ref: Decision chain of the row to retire.
            decision_version_number: Exact version to void, as listed by list_grading_decisions.
            void_reason_code: WRONG_LEARNER, WRONG_SECTION, WRONG_SUBMISSION_VERSION,
                WRONG_RESULT_CODE, WRONG_DECISION_TIME or DUPLICATE_DECISION.
            void_note: Short explanation retained for inspection.

        Returns:
            dict of the decision row with `standing` VOIDED, the coded reason and note, or an
            error envelope with code NOT_FOUND, VALIDATION_FAILED, ALREADY_VOIDED or
            DECISION_IN_USE.
        """
        if not _is_str(decision_ref) or not _is_str(void_note):
            return self._err(
                "VALIDATION_FAILED", "decision_ref and void_note must be strings", "decision_ref"
            )
        if not _is_int(decision_version_number) or decision_version_number < 1:
            return self._err(
                "VALIDATION_FAILED",
                "decision_version_number must be an integer of 1 or greater",
                "decision_version_number",
            )
        if void_reason_code not in DECISION_VOID_REASON_CODES:
            return self._err(
                "VALIDATION_FAILED",
                "void_reason_code is not a listed decision void reason",
                "void_reason_code",
            )
        key = self._decision_key(decision_ref, decision_version_number)
        decision = self.config.grading_decisions.get(key)
        if decision is None:
            return self._err(
                "NOT_FOUND",
                "no grading decision %s version %d" % (decision_ref, decision_version_number),
                "decision_ref",
            )
        if decision.standing == "VOIDED":
            return self._err(
                "ALREADY_VOIDED",
                "decision %s version %d is already VOIDED"
                % (decision_ref, decision_version_number),
                "decision_version_number",
            )
        citing = self._entry_version_citing(decision_ref, decision_version_number)
        if citing is not None:
            return self._err(
                "DECISION_IN_USE",
                "entry version %d of %s rests on this decision; void or supersede it first"
                % (citing, decision.progress_case_ref),
                "decision_version_number",
            )
        state = self._copy()
        row = state.grading_decisions[key]
        row.standing = "VOIDED"
        row.void_reason_code = void_reason_code
        row.void_note = void_note
        self._append_event(
            state,
            "DECISION_VOIDED",
            decision_ref,
            progress_case_ref=row.progress_case_ref,
            decision_ref=decision_ref,
            changed_fields=["standing", "void_reason_code", "void_note"],
        )
        self._commit(state)
        payload = self._decision_out(self.config.grading_decisions[key])
        return payload

    # ------------------------------------------------------------------ #
    # gradebook entries
    # ------------------------------------------------------------------ #
    @tool
    def record_result_entry(
        self,
        progress_case_ref: str,
        assignment_ref: str,
        decision_ref: str,
        decision_version_number: int,
        recorded_by_staff_reference: str,
        change_reason: Optional[str] = None,
    ) -> dict:
        """Record the next numbered official gradebook entry version from a recorded decision.

        Every result field is copied from the cited decision and cannot be supplied here. A new
        version is INTERNAL and CURRENT; the chain's prior CURRENT version becomes SUPERSEDED.

        Args:
            progress_case_ref: Case key, e.g. PC-DATA-110-EN-01-NS-2026-00417.
            assignment_ref: Assignment identity of the chain, e.g. A3; must equal the decision's.
            decision_ref: Decision chain the version rests on.
            decision_version_number: Exact decision version to cite, as listed by
                list_grading_decisions; one decision version backs at most one non-void version.
            recorded_by_staff_reference: Course office clerk recording the entry.
            change_reason: Why this version replaces the chain's current version; required when
                a non-void version already exists and ignored on the first version.

        Returns:
            dict with `gradebook_entry_ref`, `latest_version_number`, `current_version_number`
            and the new `version`, or an error envelope with code NOT_FOUND,
            DECISION_NOT_RECORDED, DECISION_CASE_MISMATCH, DECISION_ALREADY_USED,
            MISSING_CHANGE_REASON or STALE_DECISION.
        """
        for name, value in (
            ("progress_case_ref", progress_case_ref),
            ("assignment_ref", assignment_ref),
            ("decision_ref", decision_ref),
            ("recorded_by_staff_reference", recorded_by_staff_reference),
        ):
            if not _is_str(value):
                return self._err("VALIDATION_FAILED", "%s must be a string" % name, name)
        if not _is_int(decision_version_number) or decision_version_number < 1:
            return self._err(
                "VALIDATION_FAILED",
                "decision_version_number must be an integer of 1 or greater",
                "decision_version_number",
            )
        if change_reason is not None and not _is_str(change_reason):
            return self._err(
                "VALIDATION_FAILED", "change_reason must be a string or null", "change_reason"
            )
        case = self.config.progress_cases.get(progress_case_ref)
        if case is None:
            return self._err(
                "NOT_FOUND", "no progress case %r" % progress_case_ref, "progress_case_ref"
            )
        key = self._decision_key(decision_ref, decision_version_number)
        decision = self.config.grading_decisions.get(key)
        if decision is None:
            return self._err(
                "NOT_FOUND",
                "no grading decision %s version %d; record it first"
                % (decision_ref, decision_version_number),
                "decision_version_number",
            )
        if decision.standing != "RECORDED":
            return self._err(
                "DECISION_NOT_RECORDED",
                "decision %s version %d is %s; only a RECORDED decision may back an entry version"
                % (decision_ref, decision_version_number, decision.standing),
                "decision_version_number",
            )
        if decision.progress_case_ref != progress_case_ref:
            return self._err(
                "DECISION_CASE_MISMATCH",
                "decision %s belongs to case %s, not %s"
                % (key, decision.progress_case_ref, progress_case_ref),
                "progress_case_ref",
            )
        if (
            decision.learner_reference != case.learner_reference
            or decision.section_reference != case.section_reference
        ):
            return self._err(
                "DECISION_CASE_MISMATCH",
                "decision %s learner/section does not match case %s" % (key, progress_case_ref),
                "progress_case_ref",
            )
        if decision.assignment_ref != assignment_ref:
            return self._err(
                "DECISION_CASE_MISMATCH",
                "decision %s assignment_ref is %r, not %r"
                % (key, decision.assignment_ref, assignment_ref),
                "assignment_ref",
            )
        citing = self._entry_version_citing(decision_ref, decision_version_number)
        if citing is not None:
            return self._err(
                "DECISION_ALREADY_USED",
                "decision %s version %d already backs a non-void entry version"
                % (decision_ref, decision_version_number),
                "decision_version_number",
            )

        entry_ref = "GB-%s-%s-%s" % (case.section_reference, assignment_ref, case.learner_reference)
        entry = self.config.gradebook_entries.get(entry_ref)
        chain = self._chain_versions(entry_ref) if entry is not None else []
        standing = [v for v in chain if v.entry_status != "VOID"]
        supersedes: Optional[int] = None
        if standing:
            if not (change_reason or "").strip():
                return self._err(
                    "MISSING_CHANGE_REASON",
                    "change_reason is required when chain %s already has a version" % entry_ref,
                    "change_reason",
                )
            current = entry.current_version_number if entry is not None else None
            prior: Optional[GradebookEntryVersion] = None
            if current is not None:
                prior = self.config.entry_versions.get("%s#%d" % (entry_ref, current))
            else:
                prior = standing[-1]
            if prior is not None:
                prior_decision = self.config.grading_decisions.get(
                    self._decision_key(prior.decision_ref, prior.decision_version_number)
                )
                if prior_decision is not None and not self._decision_is_later(
                    decision, prior_decision
                ):
                    return self._err(
                        "STALE_DECISION",
                        "decision %s must be strictly later than decision %s#%d backing the current version"
                        % (key, prior.decision_ref, prior.decision_version_number),
                        "decision_version_number",
                    )
                if prior.entry_status == "CURRENT":
                    supersedes = prior.version_number

        state = self._copy()
        now = self._now()
        if entry is None:
            entry = GradebookEntry(
                gradebook_entry_ref=entry_ref,
                progress_case_ref=progress_case_ref,
                learner_reference=case.learner_reference,
                assignment_ref=assignment_ref,
                latest_version_number=0,
                current_version_number=None,
                created_at=now,
                updated_at=now,
            )
            state.gradebook_entries[entry_ref] = entry
        version_number = int(entry.latest_version_number) + 1
        while "%s#%d" % (entry_ref, version_number) in state.entry_versions:
            version_number += 1
        version = GradebookEntryVersion(
            version_key="%s#%d" % (entry_ref, version_number),
            gradebook_entry_ref=entry_ref,
            version_number=version_number,
            progress_case_ref=progress_case_ref,
            learner_reference=decision.learner_reference,
            assignment_ref=decision.assignment_ref,
            assignment_version_label=decision.assignment_version_label,
            decision_ref=decision.decision_ref,
            decision_version_number=decision.decision_version_number,
            submission_version_ref=decision.submission_version_ref,
            attachment_file_name=decision.attachment_file_name,
            attachment_sha256=decision.attachment_sha256,
            extension_ref=decision.extension_ref,
            effective_due_at=decision.effective_due_at,
            lateness_label=decision.lateness_label,
            result_code=decision.result_code,
            rubric_marks=[m.model_copy(deep=True) for m in decision.rubric_marks],
            total_points_awarded=decision.total_points_awarded,
            total_points_possible=decision.total_points_possible,
            feedback=decision.feedback,
            recorded_by_staff_reference=recorded_by_staff_reference,
            recorded_at=now,
            visibility="INTERNAL",
            published_at=None,
            entry_status="CURRENT",
            supersedes_version_number=supersedes,
            superseded_by_version_number=None,
            change_reason=change_reason,
            notice_type=None,
        )
        state.entry_versions[version.version_key] = version
        if supersedes is not None:
            prior_key = "%s#%d" % (entry_ref, supersedes)
            state.entry_versions[prior_key].entry_status = "SUPERSEDED"
            state.entry_versions[prior_key].superseded_by_version_number = version_number
        chain_entry = state.gradebook_entries[entry_ref]
        chain_entry.latest_version_number = version_number
        chain_entry.current_version_number = version_number
        chain_entry.updated_at = now
        state.progress_cases[progress_case_ref].updated_at = now
        self._append_event(
            state,
            "ENTRY_RECORDED" if supersedes is None else "ENTRY_SUPERSEDED",
            entry_ref,
            progress_case_ref=progress_case_ref,
            gradebook_entry_ref=entry_ref,
            entry_version_number=version_number,
            decision_ref=decision_ref,
            changed_fields=["latest_version_number", "current_version_number"],
        )
        self._commit(state)
        stored = self.config.gradebook_entries[entry_ref]
        return {
            "gradebook_entry_ref": entry_ref,
            "latest_version_number": stored.latest_version_number,
            "current_version_number": stored.current_version_number,
            "version": self._version_out(self.config.entry_versions[version.version_key]),
        }

    @tool
    def correct_internal_entry(
        self,
        gradebook_entry_ref: str,
        version_number: int,
        decision_ref: Optional[str] = None,
        decision_version_number: Optional[int] = None,
        recorded_by_staff_reference: Optional[str] = None,
        change_reason: Optional[str] = None,
    ) -> dict:
        """Correct an unpublished INTERNAL entry version, most often by re-pointing its decision.

        No version number is minted and nothing is published; every decision-derived field is
        refreshed from the replacement decision rather than typed by hand.

        Args:
            gradebook_entry_ref: Chain holding the version, e.g. GB-DATA-110-EN-01-A3-NS-2026-00417.
            version_number: The INTERNAL version to correct.
            decision_ref: Replacement decision chain to cite, or null to keep the citation.
            decision_version_number: Exact replacement decision version, required with decision_ref.
            recorded_by_staff_reference: Corrected recording clerk reference, or null to keep it.
            change_reason: Reason for the correction, stored on the version.

        Returns:
            dict of the corrected version with `changed_fields`, or an error envelope with code
            NOT_FOUND, VALIDATION_FAILED, ENTRY_ALREADY_PUBLISHED, DECISION_NOT_RECORDED,
            DECISION_CASE_MISMATCH, DECISION_ALREADY_USED or STALE_DECISION.
        """
        if not _is_str(gradebook_entry_ref):
            return self._err(
                "VALIDATION_FAILED", "gradebook_entry_ref must be a string", "gradebook_entry_ref"
            )
        if not _is_int(version_number) or version_number < 1:
            return self._err(
                "VALIDATION_FAILED",
                "version_number must be an integer of 1 or greater",
                "version_number",
            )
        entry = self.config.gradebook_entries.get(gradebook_entry_ref)
        if entry is None:
            return self._err(
                "NOT_FOUND",
                "no gradebook entry chain %r" % gradebook_entry_ref,
                "gradebook_entry_ref",
            )
        version_key = "%s#%d" % (gradebook_entry_ref, version_number)
        version = self.config.entry_versions.get(version_key)
        if version is None:
            return self._err(
                "NOT_FOUND",
                "chain %s has no version %d" % (gradebook_entry_ref, version_number),
                "version_number",
            )
        if version.visibility != "INTERNAL" or version.published_at is not None:
            return self._err(
                "ENTRY_ALREADY_PUBLISHED",
                "version %d is LEARNER_VISIBLE and cannot be corrected; supersede or void it"
                % version_number,
                "version_number",
            )
        if version.entry_status == "VOID":
            return self._err(
                "ALREADY_VOID",
                "version %d is VOID and cannot be corrected" % version_number,
                "version_number",
            )
        if (decision_ref is None) != (decision_version_number is None):
            return self._err(
                "VALIDATION_FAILED",
                "decision_ref and decision_version_number must be supplied together",
                "decision_ref",
            )
        if decision_ref is not None:
            if not _is_str(decision_ref):
                return self._err(
                    "VALIDATION_FAILED", "decision_ref must be a string", "decision_ref"
                )
            if not _is_int(decision_version_number) or decision_version_number < 1:
                return self._err(
                    "VALIDATION_FAILED",
                    "decision_version_number must be an integer of 1 or greater",
                    "decision_version_number",
                )
        if recorded_by_staff_reference is not None and not _is_str(recorded_by_staff_reference):
            return self._err(
                "VALIDATION_FAILED",
                "recorded_by_staff_reference must be a string or null",
                "recorded_by_staff_reference",
            )
        if change_reason is not None and not _is_str(change_reason):
            return self._err(
                "VALIDATION_FAILED", "change_reason must be a string or null", "change_reason"
            )
        replacement: Optional[GradingDecisionRecord] = None
        if decision_ref is not None:
            dec_key = self._decision_key(decision_ref, decision_version_number)
            replacement = self.config.grading_decisions.get(dec_key)
            if replacement is None:
                return self._err(
                    "NOT_FOUND", "no grading decision %s" % dec_key, "decision_version_number"
                )
            if replacement.standing != "RECORDED":
                return self._err(
                    "DECISION_NOT_RECORDED",
                    "decision %s is %s; only a RECORDED decision may back an entry version"
                    % (dec_key, replacement.standing),
                    "decision_version_number",
                )
            if (
                replacement.progress_case_ref != version.progress_case_ref
                or replacement.learner_reference != version.learner_reference
                or replacement.assignment_ref != version.assignment_ref
            ):
                return self._err(
                    "DECISION_CASE_MISMATCH",
                    "decision %s does not belong to case/learner/assignment of chain %s"
                    % (dec_key, gradebook_entry_ref),
                    "decision_ref",
                )
            if (
                replacement.decision_ref != version.decision_ref
                or replacement.decision_version_number != version.decision_version_number
            ):
                citing = self._entry_version_citing(
                    replacement.decision_ref, replacement.decision_version_number
                )
                if citing is not None and citing != version_number:
                    return self._err(
                        "DECISION_ALREADY_USED",
                        "decision %s already backs non-void entry version %d" % (dec_key, citing),
                        "decision_version_number",
                    )
                displaced: List[GradingDecisionRecord] = []
                own_decision = self.config.grading_decisions.get(
                    self._decision_key(version.decision_ref, version.decision_version_number)
                )
                if own_decision is not None:
                    displaced.append(own_decision)
                if version.supersedes_version_number is not None:
                    prior_version = self.config.entry_versions.get(
                        "%s#%d" % (gradebook_entry_ref, version.supersedes_version_number)
                    )
                    if prior_version is not None:
                        prior_decision = self.config.grading_decisions.get(
                            self._decision_key(
                                prior_version.decision_ref,
                                prior_version.decision_version_number,
                            )
                        )
                        if prior_decision is not None and prior_decision is not own_decision:
                            displaced.append(prior_decision)
                for anchor in displaced:
                    if not self._decision_is_later(replacement, anchor):
                        return self._err(
                            "STALE_DECISION",
                            "replacement decision %s must be strictly later than decision %s#%d it displaces"
                            % (dec_key, anchor.decision_ref, anchor.decision_version_number),
                            "decision_version_number",
                        )

        state = self._copy()
        row = state.entry_versions[version_key]
        changed: List[str] = []
        if replacement is not None:
            pairs = [
                ("decision_ref", replacement.decision_ref),
                ("decision_version_number", replacement.decision_version_number),
                ("assignment_version_label", replacement.assignment_version_label),
                ("submission_version_ref", replacement.submission_version_ref),
                ("attachment_file_name", replacement.attachment_file_name),
                ("attachment_sha256", replacement.attachment_sha256),
                ("extension_ref", replacement.extension_ref),
                ("effective_due_at", replacement.effective_due_at),
                ("lateness_label", replacement.lateness_label),
                ("result_code", replacement.result_code),
                ("total_points_awarded", replacement.total_points_awarded),
                ("total_points_possible", replacement.total_points_possible),
                ("feedback", replacement.feedback),
            ]
            for field, value in pairs:
                if getattr(row, field) != value:
                    setattr(row, field, value)
                    changed.append(field)
            new_marks = [m.model_copy(deep=True) for m in replacement.rubric_marks]
            if [self._mark_out(m) for m in row.rubric_marks] != [
                self._mark_out(m) for m in new_marks
            ]:
                row.rubric_marks = new_marks
                changed.append("rubric_marks")
        if recorded_by_staff_reference is not None and (
            row.recorded_by_staff_reference != recorded_by_staff_reference
        ):
            row.recorded_by_staff_reference = recorded_by_staff_reference
            changed.append("recorded_by_staff_reference")
        if change_reason is not None and row.change_reason != change_reason:
            row.change_reason = change_reason
            changed.append("change_reason")
        state.entry_versions[version_key] = row
        state.gradebook_entries[gradebook_entry_ref].updated_at = self._now()
        self._append_event(
            state,
            "ENTRY_CORRECTED",
            gradebook_entry_ref,
            progress_case_ref=row.progress_case_ref,
            gradebook_entry_ref=gradebook_entry_ref,
            entry_version_number=version_number,
            decision_ref=row.decision_ref,
            changed_fields=changed,
        )
        self._commit(state)
        payload = self._version_out(self.config.entry_versions[version_key])
        payload["gradebook_entry_ref"] = gradebook_entry_ref
        payload["changed_fields"] = changed
        return payload

    @tool
    def publish_result_entry(self, gradebook_entry_ref: str, version_number: int) -> dict:
        """Publish a current INTERNAL entry version as the learner-visible official result.

        Publication is a separate, once-only act: the server stamps `published_at` and sets
        `notice_type` to RESULT on the chain's first publication or CORRECTION when a prior
        publication exists. The case's mirrored enrollment must be ACTIVE.

        Args:
            gradebook_entry_ref: Chain holding the version, e.g. GB-DATA-110-EN-01-A3-NS-2026-00417.
            version_number: CURRENT internal version to publish.

        Returns:
            dict with `gradebook_entry_ref`, `entry_version_number`, `learner_reference`,
            `assignment_ref`, `result_code`, `visibility`, `published_at`,
            `published_local_time`, `entry_status` and `notice_type`, or an error envelope with
            code NOT_FOUND, VERSION_NOT_CURRENT, ALREADY_PUBLISHED or ENROLLMENT_NOT_ACTIVE.
        """
        if not _is_str(gradebook_entry_ref):
            return self._err(
                "VALIDATION_FAILED", "gradebook_entry_ref must be a string", "gradebook_entry_ref"
            )
        if not _is_int(version_number) or version_number < 1:
            return self._err(
                "VALIDATION_FAILED",
                "version_number must be an integer of 1 or greater",
                "version_number",
            )
        entry = self.config.gradebook_entries.get(gradebook_entry_ref)
        if entry is None:
            return self._err(
                "NOT_FOUND",
                "no gradebook entry chain %r" % gradebook_entry_ref,
                "gradebook_entry_ref",
            )
        version_key = "%s#%d" % (gradebook_entry_ref, version_number)
        version = self.config.entry_versions.get(version_key)
        if version is None:
            return self._err(
                "NOT_FOUND",
                "chain %s has no version %d" % (gradebook_entry_ref, version_number),
                "version_number",
            )
        if version.entry_status != "CURRENT" or entry.current_version_number != version_number:
            return self._err(
                "VERSION_NOT_CURRENT",
                "version %d of %s is %s and is not the chain's current version"
                % (version_number, gradebook_entry_ref, version.entry_status),
                "version_number",
            )
        if version.visibility == "LEARNER_VISIBLE" or version.published_at is not None:
            return self._err(
                "ALREADY_PUBLISHED",
                "version %d is already LEARNER_VISIBLE" % version_number,
                "version_number",
            )
        case = self.config.progress_cases.get(version.progress_case_ref)
        if case is None:
            return self._err(
                "NOT_FOUND",
                "progress case %r is missing" % version.progress_case_ref,
                "gradebook_entry_ref",
            )
        if case.enrollment_status != "ACTIVE":
            return self._err(
                "ENROLLMENT_NOT_ACTIVE",
                "case %s is %s; refresh the roster mirror before publishing"
                % (case.progress_case_ref, case.enrollment_status),
                "gradebook_entry_ref",
            )
        prior_publication = any(
            v.version_number != version_number
            and v.visibility == "LEARNER_VISIBLE"
            and v.published_at is not None
            for v in self._chain_versions(gradebook_entry_ref)
        )
        state = self._copy()
        now = self._now()
        row = state.entry_versions[version_key]
        row.visibility = "LEARNER_VISIBLE"
        row.published_at = now
        row.notice_type = "CORRECTION" if prior_publication else "RESULT"
        state.gradebook_entries[gradebook_entry_ref].updated_at = now
        self._append_event(
            state,
            "ENTRY_PUBLISHED",
            gradebook_entry_ref,
            progress_case_ref=row.progress_case_ref,
            gradebook_entry_ref=gradebook_entry_ref,
            entry_version_number=version_number,
            decision_ref=row.decision_ref,
            changed_fields=["visibility", "published_at", "notice_type"],
        )
        self._commit(state)
        stored = self.config.entry_versions[version_key]
        return {
            "gradebook_entry_ref": gradebook_entry_ref,
            "entry_version_number": stored.version_number,
            "learner_reference": stored.learner_reference,
            "assignment_ref": stored.assignment_ref,
            "result_code": stored.result_code,
            "visibility": stored.visibility,
            "published_at": stored.published_at,
            "published_local_time": self._local(stored.published_at),
            "entry_status": stored.entry_status,
            "notice_type": stored.notice_type,
        }

    @tool
    def void_result_entry(
        self,
        gradebook_entry_ref: str,
        version_number: int,
        void_reason_code: Literal[
            "MISTAKEN_IDENTITY",
            "WRONG_ASSIGNMENT_VERSION",
            "WRONG_SUBMISSION_VERSION",
            "DUPLICATE_ENTRY",
            "CLERICAL_ERROR",
        ],
        void_note: str,
    ) -> dict:
        """Void an entry version with a coded reason, leaving it readable to staff only.

        Content, visibility and `published_at` are untouched. When the voided version was
        current the chain has no current result until a fresh decision is recorded and a new
        version published; a voided row is never revived.

        Args:
            gradebook_entry_ref: Chain holding the version.
            version_number: Exact version to void.
            void_reason_code: MISTAKEN_IDENTITY, WRONG_ASSIGNMENT_VERSION,
                WRONG_SUBMISSION_VERSION, DUPLICATE_ENTRY or CLERICAL_ERROR.
            void_note: Short explanation retained with the voided row.

        Returns:
            dict of the voided version (`entry_status` VOID, chain counters, `voided_at`), or an
            error envelope with code NOT_FOUND, VALIDATION_FAILED or ALREADY_VOID.
        """
        if not _is_str(gradebook_entry_ref) or not _is_str(void_note):
            return self._err(
                "VALIDATION_FAILED",
                "gradebook_entry_ref and void_note must be strings",
                "gradebook_entry_ref",
            )
        if not _is_int(version_number) or version_number < 1:
            return self._err(
                "VALIDATION_FAILED",
                "version_number must be an integer of 1 or greater",
                "version_number",
            )
        if void_reason_code not in VOID_REASON_CODES:
            return self._err(
                "VALIDATION_FAILED", "void_reason_code is not a listed entry void reason", "void_reason_code"
            )
        entry = self.config.gradebook_entries.get(gradebook_entry_ref)
        if entry is None:
            return self._err(
                "NOT_FOUND",
                "no gradebook entry chain %r" % gradebook_entry_ref,
                "gradebook_entry_ref",
            )
        version_key = "%s#%d" % (gradebook_entry_ref, version_number)
        version = self.config.entry_versions.get(version_key)
        if version is None:
            return self._err(
                "NOT_FOUND",
                "chain %s has no version %d" % (gradebook_entry_ref, version_number),
                "version_number",
            )
        if version.entry_status == "VOID":
            return self._err(
                "ALREADY_VOID", "version %d is already VOID" % version_number, "version_number"
            )
        state = self._copy()
        now = self._now()
        row = state.entry_versions[version_key]
        was_current = row.entry_status == "CURRENT"
        row.entry_status = "VOID"
        row.void_reason_code = void_reason_code
        row.void_note = void_note
        row.voided_at = now
        chain_entry = state.gradebook_entries[gradebook_entry_ref]
        if was_current and chain_entry.current_version_number == version_number:
            chain_entry.current_version_number = None
        chain_entry.updated_at = now
        self._append_event(
            state,
            "ENTRY_VOIDED",
            gradebook_entry_ref,
            progress_case_ref=row.progress_case_ref,
            gradebook_entry_ref=gradebook_entry_ref,
            entry_version_number=version_number,
            decision_ref=row.decision_ref,
            changed_fields=["entry_status", "void_reason_code", "void_note"],
        )
        self._commit(state)
        stored = self.config.entry_versions[version_key]
        stored_entry = self.config.gradebook_entries[gradebook_entry_ref]
        return {
            "gradebook_entry_ref": gradebook_entry_ref,
            "version_number": stored.version_number,
            "entry_status": stored.entry_status,
            "visibility": stored.visibility,
            "published_at": stored.published_at,
            "void_reason_code": stored.void_reason_code,
            "void_note": stored.void_note,
            "latest_version_number": stored_entry.latest_version_number,
            "current_version_number": stored_entry.current_version_number,
            "voided_at": stored.voided_at,
        }

    # ------------------------------------------------------------------ #
    # reads
    # ------------------------------------------------------------------ #
    @tool
    def get_entry_chain(
        self, gradebook_entry_ref: str, limit: int = 50, offset: int = 0
    ) -> dict:
        """Return a result chain with every version, including superseded and voided rows.

        Args:
            gradebook_entry_ref: Chain identity, e.g. GB-DATA-110-EN-01-A3-NS-2026-00417.
            limit: Page size for versions, 1-200. Defaults to 50.
            offset: Zero-based version offset for paging. Defaults to 0.

        Returns:
            dict with the chain counters (`latest_version_number`, `current_version_number`)
            and `versions` ordered by `version_number`, each carrying its decision and
            submission citations, attachment evidence, result content, visibility,
            `published_at`, `entry_status`, supersession links and void fields, plus `total`.
        """
        if not _is_str(gradebook_entry_ref):
            return self._err(
                "VALIDATION_FAILED", "gradebook_entry_ref must be a string", "gradebook_entry_ref"
            )
        paging = self._paged(limit, offset)
        if isinstance(paging, dict):
            return paging
        entry = self.config.gradebook_entries.get(gradebook_entry_ref)
        if entry is None:
            return self._err(
                "NOT_FOUND",
                "no gradebook entry chain %s" % gradebook_entry_ref,
                "gradebook_entry_ref",
            )
        chain = self._chain_versions(gradebook_entry_ref)
        window = chain[offset : offset + limit]
        return {
            "gradebook_entry_ref": entry.gradebook_entry_ref,
            "progress_case_ref": entry.progress_case_ref,
            "learner_reference": entry.learner_reference,
            "assignment_ref": entry.assignment_ref,
            "latest_version_number": entry.latest_version_number,
            "current_version_number": entry.current_version_number,
            "versions": [self._version_out(v) for v in window],
            "total": len(chain),
            "limit": limit,
            "offset": offset,
        }

    @tool
    def get_progress_view(self, progress_case_ref: str) -> dict:
        """Show a case's progress: the current version of each assignment chain.

        Args:
            progress_case_ref: Case key, e.g. PC-DATA-110-EN-01-NS-2026-00417.

        Returns:
            dict with the case identity and `entries` ordered by `assignment_ref`, each holding
            chain counters and `current_version` (or null when nothing current stands), plus
            `total`. Internal versions are included and flagged `INTERNAL` so they can be
            published; superseded and voided rows appear only through get_entry_chain.
        """
        if not _is_str(progress_case_ref):
            return self._err(
                "VALIDATION_FAILED", "progress_case_ref must be a string", "progress_case_ref"
            )
        case = self.config.progress_cases.get(progress_case_ref)
        if case is None:
            return self._err(
                "NOT_FOUND", "no progress case %r" % progress_case_ref, "progress_case_ref"
            )
        entries = []
        for chain in self._case_chains(progress_case_ref):
            current = self._current_version(chain)
            summary = None
            if current is not None:
                summary = {
                    "version_number": current.version_number,
                    "result_code": current.result_code,
                    "total_points_awarded": _num(current.total_points_awarded),
                    "total_points_possible": _num(current.total_points_possible),
                    "submission_version_ref": current.submission_version_ref,
                    "visibility": current.visibility,
                    "published_at": current.published_at,
                    "entry_status": current.entry_status,
                }
            entries.append(
                {
                    "gradebook_entry_ref": chain.gradebook_entry_ref,
                    "assignment_ref": chain.assignment_ref,
                    "latest_version_number": chain.latest_version_number,
                    "current_version_number": chain.current_version_number,
                    "current_version": summary,
                }
            )
        payload = self._case_out(case)
        payload["entries"] = entries
        payload["total"] = len(entries)
        return payload

    @tool
    def get_result_standing(
        self, gradebook_entry_ref: str, cited_version_number: Optional[int] = None
    ) -> dict:
        """Report whether a chain's result and a cited version still stand for notice purposes.

        Args:
            gradebook_entry_ref: Chain identity, e.g. GB-DATA-110-EN-01-A3-NS-2026-00417.
            cited_version_number: The entry version a notice or tutor citation refers to, if
                checking that specific version.

        Returns:
            dict with `current_published_version` (or null), `standing` (CURRENT or
            NO_CURRENT_RESULT), `cited_version_standing`, `cited_version_replaced_by` and
            `notice_type_warranted` (RESULT on a first publication, CORRECTION after a
            supersession, null when nothing stands). Each version carries `decision_standing`.
        """
        if not _is_str(gradebook_entry_ref):
            return self._err(
                "VALIDATION_FAILED", "gradebook_entry_ref must be a string", "gradebook_entry_ref"
            )
        if cited_version_number is not None and (
            not _is_int(cited_version_number) or cited_version_number < 1
        ):
            return self._err(
                "VALIDATION_FAILED",
                "cited_version_number must be an integer of 1 or greater or null",
                "cited_version_number",
            )
        entry = self.config.gradebook_entries.get(gradebook_entry_ref)
        if entry is None:
            return self._err(
                "NOT_FOUND",
                "no gradebook entry chain %s" % gradebook_entry_ref,
                "gradebook_entry_ref",
            )

        def decision_standing(version: GradebookEntryVersion) -> Optional[str]:
            dec = self.config.grading_decisions.get(
                self._decision_key(version.decision_ref, version.decision_version_number)
            )
            return dec.standing if dec is not None else None

        current = self._current_version(entry)
        published = None
        if (
            current is not None
            and current.visibility == "LEARNER_VISIBLE"
            and current.published_at is not None
            and current.entry_status == "CURRENT"
        ):
            published = current
        payload = {
            "gradebook_entry_ref": entry.gradebook_entry_ref,
            "progress_case_ref": entry.progress_case_ref,
            "learner_reference": entry.learner_reference,
            "assignment_ref": entry.assignment_ref,
            "latest_version_number": entry.latest_version_number,
            "current_version_number": entry.current_version_number,
            "current_published_version": None,
            "standing": "CURRENT" if published is not None else "NO_CURRENT_RESULT",
            "cited_version_number": cited_version_number,
            "cited_version_standing": "NOT_CITED",
            "cited_version_replaced_by": None,
            "notice_type_warranted": None,
        }
        if published is not None:
            payload["current_published_version"] = {
                "version_number": published.version_number,
                "result_code": published.result_code,
                "total_points_awarded": _num(published.total_points_awarded),
                "total_points_possible": _num(published.total_points_possible),
                "submission_version_ref": published.submission_version_ref,
                "decision_ref": published.decision_ref,
                "decision_version_number": published.decision_version_number,
                "decision_standing": decision_standing(published),
                "published_at": published.published_at,
                "notice_type": published.notice_type,
            }
            payload["notice_type_warranted"] = published.notice_type
        if cited_version_number is not None:
            cited = self.config.entry_versions.get(
                "%s#%d" % (gradebook_entry_ref, cited_version_number)
            )
            if cited is None:
                payload["cited_version_standing"] = "NOT_FOUND_ON_CHAIN"
            elif cited.entry_status == "VOID":
                payload["cited_version_standing"] = "VOID"
            elif cited.entry_status == "SUPERSEDED":
                payload["cited_version_standing"] = "SUPERSEDED"
                payload["cited_version_replaced_by"] = cited.superseded_by_version_number
            elif cited.visibility != "LEARNER_VISIBLE" or cited.published_at is None:
                payload["cited_version_standing"] = "INTERNAL"
            else:
                payload["cited_version_standing"] = "CURRENT"
        return payload

    @tool
    def get_learner_results(self, learner_reference: str) -> dict:
        """Return only this learner's own published, current, learner-visible results.

        Args:
            learner_reference: The signed-in learner's own roster reference, e.g. NS-2026-00417.

        Returns:
            dict with `learner_reference`, `learner_display_name` (or null) and `results`
            ordered by `assignment_ref`, each rendering `result_code` with `result_label`,
            points, feedback, submission version, `published_at` and `published_local_time`.
            Internal, superseded and voided rows are excluded; nothing published yields an
            empty `results` array.
        """
        if not _is_str(learner_reference):
            return self._err(
                "VALIDATION_FAILED", "learner_reference must be a string", "learner_reference"
            )
        rows = [
            v
            for v in self.config.entry_versions.values()
            if v.learner_reference == learner_reference
            and v.visibility == "LEARNER_VISIBLE"
            and v.entry_status == "CURRENT"
            and v.published_at is not None
        ]
        rows.sort(key=lambda v: (v.assignment_ref, v.gradebook_entry_ref))
        display_name = None
        for case in self.config.progress_cases.values():
            if case.learner_reference == learner_reference:
                display_name = case.learner_display_name
                break
        results = [
            {
                "gradebook_entry_ref": v.gradebook_entry_ref,
                "entry_version_number": v.version_number,
                "assignment_ref": v.assignment_ref,
                "assignment_version_label": v.assignment_version_label,
                "result_code": v.result_code,
                "result_label": RESULT_CODES.get(v.result_code),
                "total_points_awarded": _num(v.total_points_awarded),
                "total_points_possible": _num(v.total_points_possible),
                "feedback": v.feedback,
                "submission_version_ref": v.submission_version_ref,
                "published_at": v.published_at,
                "published_local_time": self._local(v.published_at),
            }
            for v in rows
        ]
        return {
            "learner_reference": learner_reference,
            "learner_display_name": display_name,
            "results": results,
            "total": len(results),
        }

    @tool
    def get_event_trail(
        self,
        progress_case_ref: Optional[str] = None,
        gradebook_entry_ref: Optional[str] = None,
        decision_ref: Optional[str] = None,
        event_kind: Optional[
            Literal[
                "CASE_MIRRORED",
                "CASE_REFRESHED",
                "DECISION_RECORDED",
                "DECISION_VOIDED",
                "ENTRY_RECORDED",
                "ENTRY_CORRECTED",
                "ENTRY_PUBLISHED",
                "ENTRY_SUPERSEDED",
                "ENTRY_VOIDED",
            ]
        ] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read the append-only event ledger for a case, chain or decision, newest first.

        Args:
            progress_case_ref: Case whose events to read.
            gradebook_entry_ref: Chain whose events to read.
            decision_ref: Decision chain whose events to read.
            event_kind: Narrow to one event kind, e.g. ENTRY_PUBLISHED.
            limit: Page size, 1-200. Defaults to 50.
            offset: Zero-based row offset for paging. Defaults to 0.

        Returns:
            dict with `events` newest first, each carrying `event_ref`, `event_kind`,
            `subject_ref`, `gradebook_entry_ref`, `entry_version_number`, `decision_ref`,
            `changed_fields`, `occurred_at` and `local_time`, plus `total`, `limit`, `offset`.
            At least one subject reference is required.
        """
        for name, value in (
            ("progress_case_ref", progress_case_ref),
            ("gradebook_entry_ref", gradebook_entry_ref),
            ("decision_ref", decision_ref),
        ):
            if value is not None and not _is_str(value):
                return self._err("VALIDATION_FAILED", "%s must be a string" % name, name)
        if progress_case_ref is None and gradebook_entry_ref is None and decision_ref is None:
            return self._err(
                "VALIDATION_FAILED",
                "supply progress_case_ref, gradebook_entry_ref or decision_ref",
                "progress_case_ref",
            )
        if event_kind is not None and event_kind not in EVENT_KINDS:
            return self._err(
                "VALIDATION_FAILED", "event_kind is not a listed event kind", "event_kind"
            )
        paging = self._paged(limit, offset)
        if isinstance(paging, dict):
            return paging
        rows = list(self.config.result_events.values())
        if progress_case_ref is not None:
            rows = [r for r in rows if r.progress_case_ref == progress_case_ref]
        if gradebook_entry_ref is not None:
            rows = [r for r in rows if r.gradebook_entry_ref == gradebook_entry_ref]
        if decision_ref is not None:
            rows = [r for r in rows if r.decision_ref == decision_ref]
        if event_kind is not None:
            rows = [r for r in rows if r.event_kind == event_kind]
        rows.sort(key=lambda r: (r.occurred_at, r.event_ref), reverse=True)
        total = len(rows)
        window = rows[offset : offset + limit]
        return {
            "events": [
                {
                    "event_ref": r.event_ref,
                    "event_kind": r.event_kind,
                    "subject_ref": r.subject_ref,
                    "progress_case_ref": r.progress_case_ref,
                    "gradebook_entry_ref": r.gradebook_entry_ref,
                    "entry_version_number": r.entry_version_number,
                    "decision_ref": r.decision_ref,
                    "changed_fields": list(r.changed_fields),
                    "occurred_at": r.occurred_at,
                    "local_time": r.local_time,
                }
                for r in window
            ],
            "total": total,
            "limit": limit,
            "offset": offset,
        }


TOOL_CLASS = ResultBook
