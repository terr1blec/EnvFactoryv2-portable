"""RosterDesk — registrar-owned roster of record for Northbridge Evening School.

Adult learner identities, section enrollments, section tutor assignments and
numbered immutable roster versions that submission and grading desks cite.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Constants / closed vocabularies
# ---------------------------------------------------------------------------

IDENTITY_STATUSES = ["ACTIVE", "MERGED", "RETIRED"]
ENROLLMENT_STATUSES = ["ACTIVE", "WITHDRAWN", "COMPLETED"]
ENROLLMENT_RECORD_STATUSES = ["ACTIVE", "SUPERSEDED", "RETIRED"]
ASSIGNMENT_ROLES = ["PRIMARY", "ASSISTING"]
ASSIGNMENT_RECORD_STATUSES = ["ACTIVE", "SUPERSEDED", "WITHDRAWN"]
SESSION_TYPES = ["TERM", "SEMESTER", "SCHOOL_YEAR", "GRADING_PERIOD"]
REASON_CODES = [
    "IDENTITY_CORRECTION",
    "MIS_KEYED_REFERENCE",
    "WRONG_SECTION",
    "WRONG_TERM",
    "DUPLICATE_IDENTITY",
    "WRONG_MERGE_SPLIT",
    "TUTOR_REASSIGNED",
    "TUTOR_ASSIGNMENT_CORRECTED",
    "LEARNER_WITHDREW",
    "TERM_COMPLETED",
    "ENROLLMENT_REINSTATED",
]
EVENT_KINDS = [
    "LEARNER_REGISTERED",
    "IDENTITY_CORRECTED",
    "LEARNERS_MERGED",
    "LEARNER_SPLIT",
    "ENROLLMENT_OPENED",
    "ENROLLMENT_STATUS_CHANGED",
    "ENROLLMENT_CORRECTED",
    "TUTOR_ASSIGNED",
    "ROSTER_VERSION_ISSUED",
]

LOCAL_TZ = timezone(timedelta(hours=-4))  # America/New_York (EDT) on 2026-07-20

# Tri-state marker for optional correction fields: omitted means "leave unchanged",
# an explicit null means "clear the value".
_UNSET = "__UNCHANGED__"

OPENING_INSTANT = "2026-07-20T22:00:00+00:00"

SUMMER_SECTION = "SEC-DATA-110-EN-01-2026-SU-EVE"
SPRING_SECTION = "SEC-DATA-110-EN-01-2026-SP-EVE"


def _fmt_local(dt: datetime) -> str:
    return dt.astimezone(LOCAL_TZ).isoformat()


def _parse_instant(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        raise ValueError("instant must carry a UTC offset")
    return dt


def _parse_date(value: str) -> date:
    if not isinstance(value, str):
        raise ValueError("date must be a YYYY-MM-DD string")
    parsed = date.fromisoformat(value.strip())
    if parsed.isoformat() != value.strip():
        raise ValueError("date must be YYYY-MM-DD")
    return parsed


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------


class ExternalIdentifier(BaseModel):
    type: str = Field(description="Identifier scheme, e.g. sourcedId.")
    identifier: str = Field(description="Identifier value in that scheme.")


class ChangedField(BaseModel):
    field: str = Field(description="Name of the field that changed.")
    before: Optional[str] = Field(default=None, description="Prior value as text.")
    after: Optional[str] = Field(default=None, description="New value as text.")


class Learner(BaseModel):
    learner_reference: str = Field(description="Immutable institution reference NS-<year>-<5 digits>.")
    given_name: str = Field(description="Given name.")
    middle_name: Optional[str] = Field(default=None, description="Middle name or null.")
    family_name: str = Field(description="Family name.")
    display_name: str = Field(description="Normalized display name used in roster snapshots.")
    date_of_birth: Optional[str] = Field(default=None, description="Staff-only birth date YYYY-MM-DD.")
    institutional_email: Optional[str] = Field(default=None, description="Identity attribute only.")
    external_identifiers: List[ExternalIdentifier] = Field(
        default_factory=list, description="External identifiers used for duplicate detection."
    )
    identity_status: Literal["ACTIVE", "MERGED", "RETIRED"] = Field(
        default="ACTIVE", description="Closed identity status catalog."
    )
    merged_into_learner_reference: Optional[str] = Field(
        default=None, description="Survivor reference when MERGED."
    )
    created_at: str = Field(description="Instant the identity was registered.")
    updated_at: str = Field(description="Instant of the last identity update.")


class Tutor(BaseModel):
    tutor_reference: str = Field(description="Stable tutor reference TUT-<year>-<4 digits>.")
    given_name: str = Field(description="Tutor given name.")
    family_name: str = Field(description="Tutor family name.")
    display_name: str = Field(description="Display name copied into roster snapshots.")
    staff_status: Literal["ACTIVE", "INACTIVE"] = Field(description="Closed staff status catalog.")
    created_at: str = Field(description="Instant the tutor record was created.")
    updated_at: str = Field(description="Instant of the last tutor record update.")


class Term(BaseModel):
    term_code: str = Field(description="Stable term code.")
    title: str = Field(description="Human-readable term title.")
    session_type: Literal["TERM", "SEMESTER", "SCHOOL_YEAR", "GRADING_PERIOD"] = Field(
        description="Closed session type catalog."
    )
    start_date: str = Field(description="First local calendar date YYYY-MM-DD.")
    end_date: str = Field(description="Last local calendar date YYYY-MM-DD.")
    parent_term_code: Optional[str] = Field(default=None, description="Parent session code or null.")
    status: Literal["ACTIVE", "CLOSED"] = Field(description="Closed term status catalog.")


class Course(BaseModel):
    course_code: str = Field(description="Stable course code.")
    title: str = Field(description="Course title.")
    subject_code: str = Field(description="Subject area code.")
    status: Literal["ACTIVE", "INACTIVE"] = Field(description="Closed course status catalog.")


class Section(BaseModel):
    section_reference: str = Field(description="Stable local section reference.")
    course_code: str = Field(description="Course the section belongs to.")
    term_code: str = Field(description="Term the section belongs to.")
    section_code: str = Field(description="Section code within the course.")
    title: str = Field(description="Section title.")
    class_type: Literal["SCHEDULED", "HOMEROOM"] = Field(description="Closed class type catalog.")
    location: Optional[str] = Field(default=None, description="Room or delivery location or null.")
    status: Literal["ACTIVE", "INACTIVE"] = Field(description="Closed section status catalog.")


class SectionTutorAssignment(BaseModel):
    assignment_reference: str = Field(description="Assignment reference STA-<6 digits>.")
    section_reference: str = Field(description="Section the assignment belongs to.")
    tutor_reference: str = Field(description="Assigned tutor reference.")
    assignment_role: Literal["PRIMARY", "ASSISTING"] = Field(description="PRIMARY or ASSISTING.")
    effective_from: str = Field(description="Instant from which the assignment is in force.")
    effective_to: Optional[str] = Field(default=None, description="Instant the assignment ceased.")
    record_status: Literal["ACTIVE", "SUPERSEDED", "WITHDRAWN"] = Field(description="Record lifecycle flag.")
    reason_code: str = Field(description="Reason catalog value supplied at creation.")
    supersedes_assignment_reference: Optional[str] = Field(
        default=None, description="Prior PRIMARY assignment this one replaces."
    )
    recorded_at: str = Field(description="Instant the assignment was recorded.")


class Enrollment(BaseModel):
    enrollment_reference: str = Field(description="Enrollment reference ENR-<6 digits>.")
    learner_reference: str = Field(description="Learner the enrollment belongs to.")
    section_reference: str = Field(description="Section the learner is enrolled in.")
    term_code: str = Field(description="Term scoping the enrollment.")
    enrollment_status: Literal["ACTIVE", "WITHDRAWN", "COMPLETED"] = Field(
        description="Closed enrollment standing catalog."
    )
    status_effective_at: str = Field(description="Instant the current standing became effective.")
    enrolled_on: str = Field(description="Local calendar date the enrollment began.")
    ended_on: Optional[str] = Field(default=None, description="Local date the standing ended or null.")
    record_status: Literal["ACTIVE", "SUPERSEDED", "RETIRED"] = Field(
        description="Record lifecycle flag, distinct from enrollment_status."
    )
    reason_code: Optional[str] = Field(default=None, description="Reason for the most recent change.")
    recorded_at: str = Field(description="Instant of the most recent write.")


class EnrollmentLine(BaseModel):
    enrollment_reference: str = Field(description="Enrollment reference.")
    course_code: str = Field(description="Course code of the section.")
    section_reference: str = Field(description="Section reference.")
    section_code: str = Field(description="Section code.")
    tutor_reference: Optional[str] = Field(default=None, description="Primary tutor or null.")
    tutor_display_name: Optional[str] = Field(default=None, description="Primary tutor display name or null.")
    enrollment_status: Literal["ACTIVE", "WITHDRAWN", "COMPLETED"] = Field(description="Frozen standing.")
    status_effective_at: str = Field(description="Frozen standing effective instant.")


class RosterVersion(BaseModel):
    learner_reference: str = Field(description="Learner the snapshot describes.")
    term_code: str = Field(description="Term the snapshot is scoped to.")
    version_number: int = Field(ge=1, description="Positive, monotonic per learner per term.")
    issued_at: str = Field(description="Instant the version was issued.")
    supersedes_version_number: Optional[int] = Field(default=None, description="Version this one replaced.")
    change_reason: str = Field(description="Reason catalog value or ENROLLMENT_OPENED.")
    learner_display_name: str = Field(description="Frozen learner display name.")
    identity_status: Literal["ACTIVE", "MERGED", "RETIRED"] = Field(description="Frozen identity status.")
    enrollment_lines: List[EnrollmentLine] = Field(default_factory=list, description="Frozen enrollment lines.")


class RosterEvent(BaseModel):
    audit_reference: str = Field(description="Audit reference AUD-<8 digits> in write order.")
    occurred_at: str = Field(description="Instant of the write.")
    local_time: str = Field(description="The same instant rendered in America/New_York.")
    subject_reference: str = Field(description="Learner, section or tutor reference.")
    event_kind: str = Field(description="Closed event kind catalog.")
    reason_code: Optional[str] = Field(default=None, description="Reason catalog value or null.")
    changed_fields: List[ChangedField] = Field(default_factory=list, description="Before/after pairs.")
    resulting_roster_version: Optional[int] = Field(default=None, description="Version issued or null.")
    note: Optional[str] = Field(default=None, description="Optional caller note.")


class MainModel(BaseModel):
    current_time: str = Field(default=OPENING_INSTANT, description="Current instant, timezone-aware.")
    learners: Dict[str, Learner] = Field(default_factory=dict, description="Learner identities keyed by reference.")
    tutors: Dict[str, Tutor] = Field(default_factory=dict, description="Tutor identities keyed by reference.")
    terms: Dict[str, Term] = Field(default_factory=dict, description="Terms keyed by term_code.")
    courses: Dict[str, Course] = Field(default_factory=dict, description="Courses keyed by course_code.")
    sections: Dict[str, Section] = Field(default_factory=dict, description="Sections keyed by section_reference.")
    tutor_assignments: Dict[str, SectionTutorAssignment] = Field(
        default_factory=dict, description="Section tutor assignments keyed by assignment_reference."
    )
    enrollments: Dict[str, Enrollment] = Field(
        default_factory=dict, description="Enrollments keyed by enrollment_reference."
    )
    roster_versions: Dict[str, List[RosterVersion]] = Field(
        default_factory=dict,
        description="Issued roster versions keyed by '<learner_reference>|<term_code>', ascending version_number.",
    )
    events: List[RosterEvent] = Field(default_factory=list, description="Append-only audit rows in write order.")
    learner_seq: int = Field(default=0, description="Counter for learner references.")
    enrollment_seq: int = Field(default=0, description="Counter for enrollment references.")
    assignment_seq: int = Field(default=0, description="Counter for assignment references.")
    audit_seq: int = Field(default=0, description="Counter for audit references.")


DATABASE_SCHEMA = [
    ExternalIdentifier,
    ChangedField,
    Learner,
    Tutor,
    Term,
    Course,
    Section,
    SectionTutorAssignment,
    Enrollment,
    EnrollmentLine,
    RosterVersion,
    RosterEvent,
    MainModel,
]


# ---------------------------------------------------------------------------
# Opening fixtures
# ---------------------------------------------------------------------------


def _opening_world() -> dict:
    learner = Learner(
        learner_reference="NS-2026-00417",
        given_name="Maya",
        middle_name=None,
        family_name="Chen",
        display_name="Maya Chen",
        date_of_birth=None,
        institutional_email=None,
        external_identifiers=[ExternalIdentifier(type="sourcedId", identifier="NS-2026-00417")],
        identity_status="ACTIVE",
        merged_into_learner_reference=None,
        created_at="2026-07-02T13:05:00-04:00",
        updated_at="2026-07-02T13:05:00-04:00",
    )
    tutors = {
        "TUT-2026-0001": Tutor(
            tutor_reference="TUT-2026-0001",
            given_name="Daniel",
            family_name="Ortiz",
            display_name="Daniel Ortiz",
            staff_status="ACTIVE",
            created_at="2026-06-15T09:00:00-04:00",
            updated_at="2026-06-15T09:00:00-04:00",
        ),
        "TUT-2026-0002": Tutor(
            tutor_reference="TUT-2026-0002",
            given_name="Priya",
            family_name="Raman",
            display_name="Priya Raman",
            staff_status="ACTIVE",
            created_at="2026-06-15T09:00:00-04:00",
            updated_at="2026-06-15T09:00:00-04:00",
        ),
        "TUT-2026-0003": Tutor(
            tutor_reference="TUT-2026-0003",
            given_name="Owen",
            family_name="Baptiste",
            display_name="Owen Baptiste",
            staff_status="INACTIVE",
            created_at="2026-01-05T09:00:00-04:00",
            updated_at="2026-06-30T09:00:00-04:00",
        ),
    }
    terms = {
        "2026-SU-EVE": Term(
            term_code="2026-SU-EVE",
            title="Summer evening term 2026",
            session_type="TERM",
            start_date="2026-07-06",
            end_date="2026-08-28",
            parent_term_code=None,
            status="ACTIVE",
        ),
        "2026-SP-EVE": Term(
            term_code="2026-SP-EVE",
            title="Spring evening term 2026",
            session_type="TERM",
            start_date="2026-01-20",
            end_date="2026-05-08",
            parent_term_code=None,
            status="CLOSED",
        ),
    }
    courses = {
        "DATA-110-EN": Course(
            course_code="DATA-110-EN",
            title="Practical Data Analysis",
            subject_code="DATA",
            status="ACTIVE",
        )
    }
    sections = {
        SUMMER_SECTION: Section(
            section_reference=SUMMER_SECTION,
            course_code="DATA-110-EN",
            term_code="2026-SU-EVE",
            section_code="01",
            title="Practical Data Analysis — Section 01",
            class_type="SCHEDULED",
            location="Room 204",
            status="ACTIVE",
        ),
        "SEC-DATA-110-EN-02-2026-SU-EVE": Section(
            section_reference="SEC-DATA-110-EN-02-2026-SU-EVE",
            course_code="DATA-110-EN",
            term_code="2026-SU-EVE",
            section_code="02",
            title="Practical Data Analysis — Section 02",
            class_type="SCHEDULED",
            location="Room 207",
            status="ACTIVE",
        ),
        SPRING_SECTION: Section(
            section_reference=SPRING_SECTION,
            course_code="DATA-110-EN",
            term_code="2026-SP-EVE",
            section_code="01",
            title="Practical Data Analysis — Section 01 (Spring)",
            class_type="SCHEDULED",
            location="Room 204",
            status="ACTIVE",
        ),
    }
    assignments = {
        "STA-100001": SectionTutorAssignment(
            assignment_reference="STA-100001",
            section_reference=SUMMER_SECTION,
            tutor_reference="TUT-2026-0001",
            assignment_role="PRIMARY",
            effective_from="2026-07-01T09:00:00-04:00",
            effective_to=None,
            record_status="ACTIVE",
            reason_code="TUTOR_REASSIGNED",
            supersedes_assignment_reference=None,
            recorded_at="2026-07-01T09:00:00-04:00",
        ),
        "STA-100002": SectionTutorAssignment(
            assignment_reference="STA-100002",
            section_reference="SEC-DATA-110-EN-02-2026-SU-EVE",
            tutor_reference="TUT-2026-0002",
            assignment_role="PRIMARY",
            effective_from="2026-07-01T09:00:00-04:00",
            effective_to=None,
            record_status="ACTIVE",
            reason_code="TUTOR_REASSIGNED",
            supersedes_assignment_reference=None,
            recorded_at="2026-07-01T09:00:00-04:00",
        ),
    }
    enrollment = Enrollment(
        enrollment_reference="ENR-100001",
        learner_reference="NS-2026-00417",
        section_reference=SUMMER_SECTION,
        term_code="2026-SU-EVE",
        enrollment_status="ACTIVE",
        status_effective_at="2026-07-06T09:12:00-04:00",
        enrolled_on="2026-07-06",
        ended_on=None,
        record_status="ACTIVE",
        reason_code=None,
        recorded_at="2026-07-06T09:12:00-04:00",
    )
    version = RosterVersion(
        learner_reference="NS-2026-00417",
        term_code="2026-SU-EVE",
        version_number=1,
        issued_at="2026-07-06T09:12:00-04:00",
        supersedes_version_number=None,
        change_reason="ENROLLMENT_OPENED",
        learner_display_name="Maya Chen",
        identity_status="ACTIVE",
        enrollment_lines=[
            EnrollmentLine(
                enrollment_reference="ENR-100001",
                course_code="DATA-110-EN",
                section_reference=SUMMER_SECTION,
                section_code="01",
                tutor_reference="TUT-2026-0001",
                tutor_display_name="Daniel Ortiz",
                enrollment_status="ACTIVE",
                status_effective_at="2026-07-06T09:12:00-04:00",
            )
        ],
    )
    events = [
        RosterEvent(
            audit_reference="AUD-00000001",
            occurred_at="2026-07-02T17:05:00+00:00",
            local_time="2026-07-02T13:05:00-04:00",
            subject_reference="NS-2026-00417",
            event_kind="LEARNER_REGISTERED",
            reason_code=None,
            changed_fields=[ChangedField(field="identity_status", before=None, after="ACTIVE")],
            resulting_roster_version=None,
            note=None,
        ),
        RosterEvent(
            audit_reference="AUD-00000002",
            occurred_at="2026-07-01T13:00:00+00:00",
            local_time="2026-07-01T09:00:00-04:00",
            subject_reference=SUMMER_SECTION,
            event_kind="TUTOR_ASSIGNED",
            reason_code="TUTOR_REASSIGNED",
            changed_fields=[
                ChangedField(field="primary_tutor_reference", before=None, after="TUT-2026-0001")
            ],
            resulting_roster_version=None,
            note=None,
        ),
        RosterEvent(
            audit_reference="AUD-00000003",
            occurred_at="2026-07-06T13:12:00+00:00",
            local_time="2026-07-06T09:12:00-04:00",
            subject_reference="NS-2026-00417",
            event_kind="ENROLLMENT_OPENED",
            reason_code=None,
            changed_fields=[
                ChangedField(field="enrollment_reference", before=None, after="ENR-100001")
            ],
            resulting_roster_version=None,
            note=None,
        ),
        RosterEvent(
            audit_reference="AUD-00000004",
            occurred_at="2026-07-06T13:12:00+00:00",
            local_time="2026-07-06T09:12:00-04:00",
            subject_reference="NS-2026-00417",
            event_kind="ROSTER_VERSION_ISSUED",
            reason_code="ENROLLMENT_OPENED",
            changed_fields=[ChangedField(field="current_version_number", before=None, after="1")],
            resulting_roster_version=1,
            note=None,
        ),
    ]
    return {
        "current_time": OPENING_INSTANT,
        "learners": {"NS-2026-00417": learner},
        "tutors": tutors,
        "terms": terms,
        "courses": courses,
        "sections": sections,
        "tutor_assignments": assignments,
        "enrollments": {"ENR-100001": enrollment},
        "roster_versions": {"NS-2026-00417|2026-SU-EVE": [version]},
        "events": events,
        "learner_seq": 417,
        "enrollment_seq": 100001,
        "assignment_seq": 100002,
        "audit_seq": 4,
    }


AUTHORING_POLICY = {
    "seed": [
        "/current_time",
        "/learners",
        "/tutors",
        "/terms",
        "/courses",
        "/sections",
        "/tutor_assignments",
        "/enrollments",
        "/roster_versions",
        "/events",
    ],
    "advance": ["/current_time"],
    "protected": [
        "/learner_seq",
        "/enrollment_seq",
        "/assignment_seq",
        "/audit_seq",
    ],
    "collections": {
        "/learners": {"key": "learner_reference", "counter": "/learner_seq"},
        "/tutors": {"key": "tutor_reference"},
        "/terms": {"key": "term_code"},
        "/courses": {"key": "course_code"},
        "/sections": {"key": "section_reference"},
        "/tutor_assignments": {"key": "assignment_reference", "counter": "/assignment_seq"},
        "/enrollments": {"key": "enrollment_reference", "counter": "/enrollment_seq"},
    },
}


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class RosterDesk:
    """Registrar-owned roster of record for the Summer 2026 evening term."""

    def __init__(self, config: dict):
        self.config = MainModel(**{**_opening_world(), **(config or {})})

    # -- internals ---------------------------------------------------------

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _refuse(self, code: str, message: str, field: Optional[str] = None) -> dict:
        error = {"code": code, "message": message}
        if field is not None:
            error["field"] = field
        return {"error": error}

    def _next_learner_reference(self) -> str:
        year = self._now().astimezone(LOCAL_TZ).year
        seq = max(self.config.learner_seq, 417)
        while True:
            seq += 1
            ref = f"NS-{year}-{seq:05d}"
            if ref not in self.config.learners:
                self.config.learner_seq = seq
                return ref

    def _next_enrollment_reference(self) -> str:
        seq = max(self.config.enrollment_seq, 100001)
        while True:
            seq += 1
            ref = f"ENR-{seq:06d}"
            if ref not in self.config.enrollments:
                self.config.enrollment_seq = seq
                return ref

    def _next_assignment_reference(self) -> str:
        seq = max(self.config.assignment_seq, 100002)
        while True:
            seq += 1
            ref = f"STA-{seq:06d}"
            if ref not in self.config.tutor_assignments:
                self.config.assignment_seq = seq
                return ref

    def _event(
        self,
        subject_reference: str,
        event_kind: str,
        reason_code: Optional[str] = None,
        changed_fields: Optional[List[ChangedField]] = None,
        resulting_roster_version: Optional[int] = None,
        note: Optional[str] = None,
    ) -> str:
        self.config.audit_seq += 1
        ref = f"AUD-{self.config.audit_seq:08d}"
        now = self._now()
        self.config.events.append(
            RosterEvent(
                audit_reference=ref,
                occurred_at=now.isoformat(),
                local_time=_fmt_local(now),
                subject_reference=subject_reference,
                event_kind=event_kind,
                reason_code=reason_code,
                changed_fields=changed_fields or [],
                resulting_roster_version=resulting_roster_version,
                note=note,
            )
        )
        return ref

    def _version_key(self, learner_reference: str, term_code: str) -> str:
        return f"{learner_reference}|{term_code}"

    def _versions(self, learner_reference: str, term_code: str) -> List[RosterVersion]:
        return self.config.roster_versions.get(self._version_key(learner_reference, term_code), [])

    def _current_version(self, learner_reference: str, term_code: str) -> Optional[RosterVersion]:
        versions = self._versions(learner_reference, term_code)
        return versions[-1] if versions else None

    def _resolve(self, learner_reference: str):
        """Return (learner, resolved_reference) or (None, None)."""
        learner = self.config.learners.get(learner_reference)
        if learner is None:
            return None, None
        if learner.identity_status == "MERGED" and learner.merged_into_learner_reference:
            survivor = self.config.learners.get(learner.merged_into_learner_reference)
            if survivor is not None:
                return survivor, learner.merged_into_learner_reference
        return learner, learner.learner_reference

    def _primary_assignment(self, section_reference: str) -> Optional[SectionTutorAssignment]:
        found = [
            a
            for a in self.config.tutor_assignments.values()
            if a.section_reference == section_reference
            and a.assignment_role == "PRIMARY"
            and a.record_status == "ACTIVE"
        ]
        found.sort(key=lambda a: (a.effective_from, a.assignment_reference))
        return found[-1] if found else None

    def _tutor_of_record(self, section_reference: str):
        assignment = self._primary_assignment(section_reference)
        if assignment is None:
            return None, None, None
        tutor = self.config.tutors.get(assignment.tutor_reference)
        return assignment.tutor_reference, (tutor.display_name if tutor else None), assignment

    def _live_enrollments(self, learner_reference: str, term_code: str) -> List[Enrollment]:
        rows = [
            e
            for e in self.config.enrollments.values()
            if e.learner_reference == learner_reference
            and e.term_code == term_code
            and e.record_status != "RETIRED"
        ]
        rows.sort(key=lambda e: e.enrollment_reference)
        return rows

    def _non_retired_terms(self, learner_reference: str) -> List[str]:
        terms = sorted(
            {
                e.term_code
                for e in self.config.enrollments.values()
                if e.learner_reference == learner_reference and e.record_status != "RETIRED"
            }
        )
        return terms

    def _build_lines(self, learner_reference: str, term_code: str) -> List[EnrollmentLine]:
        lines: List[EnrollmentLine] = []
        for e in self._live_enrollments(learner_reference, term_code):
            if e.record_status == "SUPERSEDED":
                continue
            section = self.config.sections.get(e.section_reference)
            tutor_ref, tutor_name, _ = self._tutor_of_record(e.section_reference)
            lines.append(
                EnrollmentLine(
                    enrollment_reference=e.enrollment_reference,
                    course_code=section.course_code if section else "",
                    section_reference=e.section_reference,
                    section_code=section.section_code if section else "",
                    tutor_reference=tutor_ref,
                    tutor_display_name=tutor_name,
                    enrollment_status=e.enrollment_status,
                    status_effective_at=e.status_effective_at,
                )
            )
        return lines

    def _issue_version(self, learner_reference: str, term_code: str, change_reason: str) -> RosterVersion:
        learner = self.config.learners[learner_reference]
        key = self._version_key(learner_reference, term_code)
        versions = self.config.roster_versions.setdefault(key, [])
        previous = versions[-1].version_number if versions else None
        now = self._now()
        version = RosterVersion(
            learner_reference=learner_reference,
            term_code=term_code,
            version_number=(previous or 0) + 1,
            issued_at=now.isoformat(),
            supersedes_version_number=previous,
            change_reason=change_reason,
            learner_display_name=learner.display_name,
            identity_status=learner.identity_status,
            enrollment_lines=self._build_lines(learner_reference, term_code),
        )
        versions.append(version)
        self._event(
            subject_reference=learner_reference,
            event_kind="ROSTER_VERSION_ISSUED",
            reason_code=change_reason,
            changed_fields=[
                ChangedField(
                    field="current_version_number",
                    before=str(previous) if previous is not None else None,
                    after=str(version.version_number),
                )
            ],
            resulting_roster_version=version.version_number,
        )
        return version

    def _in_term_window(self, term: Term) -> bool:
        local = self._now().astimezone(LOCAL_TZ).date()
        return _parse_date(term.start_date) <= local <= _parse_date(term.end_date)

    def _learner_payload(self, learner: Learner) -> dict:
        resolved = learner.learner_reference
        if learner.identity_status == "MERGED" and learner.merged_into_learner_reference:
            resolved = learner.merged_into_learner_reference
        return {
            "learner_reference": learner.learner_reference,
            "given_name": learner.given_name,
            "middle_name": learner.middle_name,
            "family_name": learner.family_name,
            "display_name": learner.display_name,
            "date_of_birth": learner.date_of_birth,
            "institutional_email": learner.institutional_email,
            "external_identifiers": [
                {"type": x.type, "identifier": x.identifier} for x in learner.external_identifiers
            ],
            "identity_status": learner.identity_status,
            "merged_into_learner_reference": learner.merged_into_learner_reference,
            "resolved_learner_reference": resolved,
            "created_at": learner.created_at,
            "updated_at": learner.updated_at,
        }

    def _enrollment_payload(self, enrollment: Enrollment) -> dict:
        return {
            "enrollment_reference": enrollment.enrollment_reference,
            "learner_reference": enrollment.learner_reference,
            "section_reference": enrollment.section_reference,
            "term_code": enrollment.term_code,
            "enrollment_status": enrollment.enrollment_status,
            "status_effective_at": enrollment.status_effective_at,
            "enrolled_on": enrollment.enrolled_on,
            "ended_on": enrollment.ended_on,
            "record_status": enrollment.record_status,
            "reason_code": enrollment.reason_code,
            "recorded_at": enrollment.recorded_at,
        }

    def _version_payload(self, version: RosterVersion) -> dict:
        return {
            "learner_reference": version.learner_reference,
            "term_code": version.term_code,
            "version_number": version.version_number,
            "issued_at": version.issued_at,
            "supersedes_version_number": version.supersedes_version_number,
            "change_reason": version.change_reason,
            "learner_display_name": version.learner_display_name,
            "identity_status": version.identity_status,
            "enrollment_lines": [
                {
                    "enrollment_reference": line.enrollment_reference,
                    "course_code": line.course_code,
                    "section_reference": line.section_reference,
                    "section_code": line.section_code,
                    "tutor_reference": line.tutor_reference,
                    "tutor_display_name": line.tutor_display_name,
                    "enrollment_status": line.enrollment_status,
                    "status_effective_at": line.status_effective_at,
                }
                for line in version.enrollment_lines
            ],
        }

    def _assignment_payload(self, assignment: SectionTutorAssignment) -> dict:
        return {
            "assignment_reference": assignment.assignment_reference,
            "section_reference": assignment.section_reference,
            "tutor_reference": assignment.tutor_reference,
            "assignment_role": assignment.assignment_role,
            "effective_from": assignment.effective_from,
            "effective_to": assignment.effective_to,
            "record_status": assignment.record_status,
            "reason_code": assignment.reason_code,
            "supersedes_assignment_reference": assignment.supersedes_assignment_reference,
            "recorded_at": assignment.recorded_at,
        }


    # -- input validation helpers -----------------------------------------

    def _need_str(self, value, field: str) -> str:
        if not isinstance(value, str):
            raise _Refusal("INVALID_ARGUMENT", f"{field} must be a string.", field)
        return value

    def _need_int(self, value, field: str, lo: int, hi: int) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise _Refusal("INVALID_ARGUMENT", f"{field} must be an integer.", field)
        if value < lo or value > hi:
            raise _Refusal(
                "INVALID_ARGUMENT", f"{field} must be between {lo} and {hi}.", field
            )
        return value

    def _need_bool(self, value, field: str) -> bool:
        if not isinstance(value, bool):
            raise _Refusal("INVALID_ARGUMENT", f"{field} must be a boolean.", field)
        return value

    def _need_instant(self, value, field: str) -> datetime:
        text = self._need_str(value, field)
        try:
            return _parse_instant(text)
        except ValueError:
            raise _Refusal(
                "INVALID_ARGUMENT",
                f"{field} must be an RFC 3339 instant with a UTC offset, e.g. "
                "2026-07-20T18:00:00-04:00.",
                field,
            )

    def _need_date(self, value, field: str) -> date:
        text = self._need_str(value, field)
        try:
            return _parse_date(text)
        except ValueError:
            raise _Refusal(
                "INVALID_ARGUMENT", f"{field} must be a calendar date YYYY-MM-DD.", field
            )

    def _need_choice(self, value, field: str, allowed: List[str]) -> str:
        text = self._need_str(value, field)
        if text not in allowed:
            raise _Refusal(
                "INVALID_ARGUMENT",
                f"{field} '{text}' is not one of {allowed}.",
                field,
            )
        return text

    def _need_reason(self, value, field: str, allowed: Optional[List[str]] = None) -> str:
        return self._need_choice(value, field, allowed or REASON_CODES)

    # -- write helpers -----------------------------------------------------

    def _begin(self) -> MainModel:
        return self.config.model_copy(deep=True)

    def _install(self) -> None:
        self.config = MainModel(**self.config.model_dump())

    def _pick(self, value, current):
        return current if value == _UNSET else value

    def _clean_identifiers(self, raw) -> List[ExternalIdentifier]:
        if raw is None:
            return []
        if not isinstance(raw, list):
            raise _Refusal(
                "INVALID_ARGUMENT",
                "external_identifiers must be an array of {type, identifier} objects.",
                "external_identifiers",
            )
        cleaned: List[ExternalIdentifier] = []
        for item in raw:
            if not isinstance(item, dict):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "Each external identifier must be an object with type and identifier.",
                    "external_identifiers",
                )
            kind = item.get("type")
            value = item.get("identifier")
            if not isinstance(kind, str) or not isinstance(value, str):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "Each external identifier needs string type and identifier values.",
                    "external_identifiers",
                )
            cleaned.append(ExternalIdentifier(type=kind, identifier=value))
        return cleaned

    def _identifier_owner(self, identifiers: List[ExternalIdentifier], exclude: Optional[str]):
        for learner in self.config.learners.values():
            if learner.learner_reference == exclude:
                continue
            if learner.identity_status not in ("ACTIVE", "MERGED"):
                continue
            for supplied in identifiers:
                for owned in learner.external_identifiers:
                    if supplied.identifier == owned.identifier:
                        return learner, supplied
        return None, None

    @tool
    def register_learner(
        self,
        given_name: str,
        family_name: str,
        middle_name: Optional[str] = None,
        date_of_birth: Optional[str] = None,
        institutional_email: Optional[str] = None,
        external_identifiers: Optional[List[Dict[str, str]]] = None,
    ) -> dict:
        """Register an adult learner identity and issue its immutable learner reference.

        Creates no enrollment, no consent and no contact channel. Refuses an external
        identifier that already belongs to a live or merged learner, naming that learner
        so the registrar can merge instead.

        Args:
            given_name: Learner given name, e.g. Maya.
            family_name: Learner family name, e.g. Chen.
            middle_name: Optional middle name; not part of display_name.
            date_of_birth: Optional staff-only birth date as YYYY-MM-DD.
            institutional_email: Optional identity attribute, not a notice destination.
            external_identifiers: Optional list of {type, identifier} objects used for
                duplicate detection.

        Returns:
            Object with the new learner record (learner_reference, display_name,
            identity_status ACTIVE, created_at/updated_at) and the audit_reference.
        """
        original = self.config
        try:
            self.config = self._begin()
            given = self._need_str(given_name, "given_name")
            family = self._need_str(family_name, "family_name")
            if not given.strip():
                raise _Refusal("INVALID_ARGUMENT", "given_name must not be blank.", "given_name")
            if not family.strip():
                raise _Refusal("INVALID_ARGUMENT", "family_name must not be blank.", "family_name")
            middle = None
            if middle_name is not None:
                middle = self._need_str(middle_name, "middle_name")
            dob = None
            if date_of_birth is not None:
                dob = self._need_date(date_of_birth, "date_of_birth").isoformat()
            email = None
            if institutional_email is not None:
                email = self._need_str(institutional_email, "institutional_email")
            identifiers = self._clean_identifiers(external_identifiers)
            owner, clash = self._identifier_owner(identifiers, None)
            if owner is not None:
                raise _Refusal(
                    "IDENTITY_COLLISION",
                    f"External identifier {clash.type}={clash.identifier} already belongs to "
                    f"learner {owner.learner_reference} (identity_status "
                    f"{owner.identity_status}); merge the duplicate instead.",
                    "external_identifiers",
                )
            reference = self._next_learner_reference()
            now = self._now().isoformat()
            learner = Learner(
                learner_reference=reference,
                given_name=given,
                middle_name=middle,
                family_name=family,
                display_name=f"{given} {family}",
                date_of_birth=dob,
                institutional_email=email,
                external_identifiers=identifiers,
                identity_status="ACTIVE",
                merged_into_learner_reference=None,
                created_at=now,
                updated_at=now,
            )
            self.config.learners[reference] = learner
            audit = self._event(
                subject_reference=reference,
                event_kind="LEARNER_REGISTERED",
                changed_fields=[
                    ChangedField(field="identity_status", before=None, after="ACTIVE")
                ],
            )
            payload = {"learner": self._learner_payload(learner), "audit_reference": audit}
            self._install()
            return payload
        except _Refusal as exc:
            self.config = original
            return self._refuse(exc.code, exc.message, exc.field)
        except Exception as exc:  # noqa: BLE001 - refuse rather than half-write
            self.config = original
            return self._refuse("INVALID_ARGUMENT", str(exc))

    @tool
    def correct_learner_identity(
        self,
        learner_reference: str,
        expected_updated_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        reason_code: str,
        given_name: Optional[str] = None,
        family_name: Optional[str] = None,
        middle_name: Optional[str] = _UNSET,
        date_of_birth: Optional[str] = _UNSET,
        institutional_email: Optional[str] = _UNSET,
        external_identifiers: Optional[List[Dict[str, str]]] = None,
    ) -> dict:
        """Correct learner identity attributes append-only, issuing a roster version if needed.

        A name change recomputes display_name and issues the next roster version for every
        term in which the learner holds a non-retired enrollment; correcting only middle
        name, birth date, institutional email or external identifiers leaves every issued
        version untouched. expected_updated_at is an optimistic check against the stored
        updated_at.

        Args:
            learner_reference: Reference of the learner to correct, e.g. NS-2026-00417.
            expected_updated_at: The learner's current updated_at as last read.
            reason_code: IDENTITY_CORRECTION or MIS_KEYED_REFERENCE.
            given_name: Corrected given name; omit to leave unchanged.
            family_name: Corrected family name; omit to leave unchanged.
            middle_name: Corrected middle name; explicit null clears it.
            date_of_birth: Corrected birth date YYYY-MM-DD; explicit null clears it.
            institutional_email: Corrected email; explicit null clears it.
            external_identifiers: Replacement identifier list; omit to leave unchanged.

        Returns:
            Object with the corrected learner, roster_versions_issued (term_code and
            version_number pairs) and the audit_reference.
        """
        original = self.config
        try:
            self.config = self._begin()
            ref = self._need_str(learner_reference, "learner_reference")
            expected = self._need_instant(expected_updated_at, "expected_updated_at")
            reason = self._need_reason(
                reason_code, "reason_code", ["IDENTITY_CORRECTION", "MIS_KEYED_REFERENCE"]
            )
            learner = self.config.learners.get(ref)
            if learner is None:
                raise _Refusal(
                    "LEARNER_NOT_FOUND", f"No learner with reference {ref}.", "learner_reference"
                )
            if learner.identity_status == "MERGED":
                raise _Refusal(
                    "LEARNER_MERGED",
                    f"Learner {ref} is MERGED into {learner.merged_into_learner_reference}; "
                    "correct the survivor instead.",
                    "learner_reference",
                )
            if learner.identity_status != "ACTIVE":
                raise _Refusal(
                    "LEARNER_NOT_ACTIVE",
                    f"Learner {ref} has identity_status {learner.identity_status}.",
                    "learner_reference",
                )
            if _parse_instant(learner.updated_at) != expected:
                raise _Refusal(
                    "STALE_RECORD",
                    f"expected_updated_at {expected_updated_at} does not match the stored "
                    f"updated_at {learner.updated_at}; re-read the learner and retry.",
                    "expected_updated_at",
                )
            changes = []
            if given_name is not None:
                given = self._need_str(given_name, "given_name")
                if not given.strip():
                    raise _Refusal(
                        "INVALID_ARGUMENT", "given_name must not be blank.", "given_name"
                    )
                if given != learner.given_name:
                    changes.append(("given_name", learner.given_name, given))
                    learner.given_name = given
            if family_name is not None:
                family = self._need_str(family_name, "family_name")
                if not family.strip():
                    raise _Refusal(
                        "INVALID_ARGUMENT", "family_name must not be blank.", "family_name"
                    )
                if family != learner.family_name:
                    changes.append(("family_name", learner.family_name, family))
                    learner.family_name = family
            new_middle = self._pick(middle_name, learner.middle_name)
            if new_middle != learner.middle_name:
                if new_middle is not None:
                    new_middle = self._need_str(new_middle, "middle_name")
                changes.append(("middle_name", learner.middle_name, new_middle))
                learner.middle_name = new_middle
            new_dob = self._pick(date_of_birth, learner.date_of_birth)
            if new_dob != learner.date_of_birth:
                if new_dob is not None:
                    new_dob = self._need_date(new_dob, "date_of_birth").isoformat()
                changes.append(("date_of_birth", learner.date_of_birth, new_dob))
                learner.date_of_birth = new_dob
            new_email = self._pick(institutional_email, learner.institutional_email)
            if new_email != learner.institutional_email:
                if new_email is not None:
                    new_email = self._need_str(new_email, "institutional_email")
                changes.append(("institutional_email", learner.institutional_email, new_email))
                learner.institutional_email = new_email
            if external_identifiers is not None:
                new_ids = self._clean_identifiers(external_identifiers)
                owner, clash = self._identifier_owner(new_ids, ref)
                if owner is not None:
                    raise _Refusal(
                        "IDENTITY_COLLISION",
                        f"External identifier {clash.type}={clash.identifier} already belongs "
                        f"to learner {owner.learner_reference}.",
                        "external_identifiers",
                    )
                before = ",".join(f"{x.type}={x.identifier}" for x in learner.external_identifiers)
                after = ",".join(f"{x.type}={x.identifier}" for x in new_ids)
                if before != after:
                    changes.append(("external_identifiers", before or None, after or None))
                    learner.external_identifiers = new_ids
            if not changes:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "No identity field would change; supply at least one corrected field.",
                    "learner_reference",
                )
            old_display = learner.display_name
            new_display = f"{learner.given_name} {learner.family_name}"
            display_changed = new_display != old_display
            learner.display_name = new_display
            if display_changed:
                changes.append(("display_name", old_display, new_display))
            learner.updated_at = self._now().isoformat()
            issued = []
            if display_changed:
                for term_code in self._non_retired_terms(ref):
                    version = self._issue_version(ref, term_code, reason)
                    issued.append(
                        {"term_code": term_code, "version_number": version.version_number}
                    )
            audit = self._event(
                subject_reference=ref,
                event_kind="IDENTITY_CORRECTED",
                reason_code=reason,
                changed_fields=[
                    ChangedField(field=f, before=b, after=a) for f, b, a in changes
                ],
                resulting_roster_version=(issued[-1]["version_number"] if issued else None),
            )
            payload = {
                "learner": self._learner_payload(learner),
                "roster_versions_issued": issued,
                "audit_reference": audit,
            }
            self._install()
            return payload
        except _Refusal as exc:
            self.config = original
            return self._refuse(exc.code, exc.message, exc.field)
        except Exception as exc:  # noqa: BLE001
            self.config = original
            return self._refuse("INVALID_ARGUMENT", str(exc))

    # -- enrollment / tutor writes ----------------------------------------

    def _check_enrollable(self, ref: str) -> Learner:
        learner = self.config.learners.get(ref)
        if learner is None:
            raise _Refusal(
                "LEARNER_NOT_FOUND", f"No learner with reference {ref}.", "learner_reference"
            )
        if learner.identity_status == "MERGED":
            raise _Refusal(
                "LEARNER_MERGED",
                f"Learner {ref} is MERGED into {learner.merged_into_learner_reference}; use the "
                "survivor reference.",
                "learner_reference",
            )
        if learner.identity_status != "ACTIVE":
            raise _Refusal(
                "LEARNER_NOT_ACTIVE",
                f"Learner {ref} has identity_status {learner.identity_status}.",
                "learner_reference",
            )
        return learner

    @tool
    def open_enrollment(
        self, learner_reference: str, section_reference: str, term_code: str, enrolled_on: str
    ) -> dict:
        """Enroll an active learner in a term section and issue the next roster version.

        The section must belong to the named term and enrolled_on must fall inside the term
        window. A learner may hold live enrollments in several sections of one term, but only
        one per section. The issued version carries the section's primary tutor in force, or
        null when the section has no tutor of record.

        Args:
            learner_reference: Active learner to enroll, e.g. NS-2026-00417.
            section_reference: Section, e.g. SEC-DATA-110-EN-01-2026-SU-EVE.
            term_code: Term of the enrollment, e.g. 2026-SU-EVE.
            enrolled_on: Local calendar date YYYY-MM-DD within the term window.

        Returns:
            Object with the new enrollment (enrollment_reference, standing, dates), the
            roster_version issued and the audit_reference.
        """
        original = self.config
        try:
            self.config = self._begin()
            ref = self._need_str(learner_reference, "learner_reference")
            sec = self._need_str(section_reference, "section_reference")
            code = self._need_str(term_code, "term_code")
            started = self._need_date(enrolled_on, "enrolled_on")
            self._check_enrollable(ref)
            term = self.config.terms.get(code)
            if term is None:
                raise _Refusal("TERM_NOT_FOUND", f"No term with code {code}.", "term_code")
            section = self.config.sections.get(sec)
            if section is None:
                raise _Refusal(
                    "SECTION_NOT_FOUND", f"No section with reference {sec}.", "section_reference"
                )
            if section.term_code != code:
                raise _Refusal(
                    "SECTION_TERM_MISMATCH",
                    f"Section {sec} belongs to term {section.term_code}, not {code}.",
                    "section_reference",
                )
            if not (
                _parse_date(term.start_date) <= started <= _parse_date(term.end_date)
            ):
                raise _Refusal(
                    "ENROLLED_ON_OUT_OF_TERM",
                    f"enrolled_on {started.isoformat()} is outside the term window "
                    f"{term.start_date} to {term.end_date}.",
                    "enrolled_on",
                )
            for existing in self.config.enrollments.values():
                if (
                    existing.learner_reference == ref
                    and existing.section_reference == sec
                    and existing.record_status not in ("RETIRED", "SUPERSEDED")
                ):
                    raise _Refusal(
                        "DUPLICATE_ENROLLMENT",
                        f"Learner {ref} already has a live enrollment "
                        f"{existing.enrollment_reference} in this section; change its status "
                        "instead.",
                        "section_reference",
                    )
            now = self._now().isoformat()
            enrollment = Enrollment(
                enrollment_reference=self._next_enrollment_reference(),
                learner_reference=ref,
                section_reference=sec,
                term_code=code,
                enrollment_status="ACTIVE",
                status_effective_at=now,
                enrolled_on=started.isoformat(),
                ended_on=None,
                record_status="ACTIVE",
                reason_code=None,
                recorded_at=now,
            )
            self.config.enrollments[enrollment.enrollment_reference] = enrollment
            version = self._issue_version(ref, code, "ENROLLMENT_OPENED")
            audit = self._event(
                subject_reference=ref,
                event_kind="ENROLLMENT_OPENED",
                changed_fields=[
                    ChangedField(
                        field="enrollment_reference", before=None, after=enrollment.enrollment_reference
                    )
                ],
                resulting_roster_version=version.version_number,
            )
            payload = {
                "enrollment": self._enrollment_payload(enrollment),
                "roster_version": {
                    "learner_reference": version.learner_reference,
                    "term_code": version.term_code,
                    "version_number": version.version_number,
                    "issued_at": version.issued_at,
                    "supersedes_version_number": version.supersedes_version_number,
                    "change_reason": version.change_reason,
                    "enrollment_lines": self._version_payload(version)["enrollment_lines"],
                },
                "audit_reference": audit,
            }
            self._install()
            return payload
        except _Refusal as exc:
            self.config = original
            return self._refuse(exc.code, exc.message, exc.field)
        except Exception as exc:  # noqa: BLE001
            self.config = original
            return self._refuse("INVALID_ARGUMENT", str(exc))

    @tool
    def change_enrollment_status(
        self,
        enrollment_reference: str,
        enrollment_status: str,
        status_effective_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        reason_code: str,
    ) -> dict:
        """Move a live enrollment between standings and issue a new roster version.

        ACTIVE to WITHDRAWN needs LEARNER_WITHDREW, WITHDRAWN to ACTIVE needs
        ENROLLMENT_REINSTATED and ACTIVE to COMPLETED needs TERM_COMPLETED. The effective
        instant may not be later than the current instant nor earlier than the enrollment's
        last recorded write; COMPLETED may not take effect before the term end date.

        Args:
            enrollment_reference: Enrollment to change, e.g. ENR-100001.
            enrollment_status: ACTIVE, WITHDRAWN or COMPLETED.
            status_effective_at: RFC 3339 instant the new standing takes effect.
            reason_code: LEARNER_WITHDREW, ENROLLMENT_REINSTATED or TERM_COMPLETED.

        Returns:
            Object with the updated enrollment, the roster_version issued and the
            audit_reference.
        """
        original = self.config
        try:
            self.config = self._begin()
            ref = self._need_str(enrollment_reference, "enrollment_reference")
            status = self._need_choice(enrollment_status, "enrollment_status", ENROLLMENT_STATUSES)
            effective = self._need_instant(status_effective_at, "status_effective_at")
            reason = self._need_reason(reason_code, "reason_code")
            enrollment = self.config.enrollments.get(ref)
            if enrollment is None:
                raise _Refusal(
                    "ENROLLMENT_NOT_FOUND",
                    f"No enrollment with reference {ref}.",
                    "enrollment_reference",
                )
            if enrollment.record_status == "SUPERSEDED":
                raise _Refusal(
                    "ENROLLMENT_SUPERSEDED",
                    f"Enrollment {ref} was superseded by a section correction; change the "
                    "current enrollment instead.",
                    "enrollment_reference",
                )
            if enrollment.record_status == "RETIRED":
                raise _Refusal(
                    "ENROLLMENT_RETIRED",
                    f"Enrollment {ref} was retired by an identity merge; split the merge first.",
                    "enrollment_reference",
                )
            if status == enrollment.enrollment_status:
                raise _Refusal(
                    "STATUS_UNCHANGED",
                    f"Enrollment {ref} already has enrollment_status {status}.",
                    "enrollment_status",
                )
            expected_reason = {
                ("ACTIVE", "WITHDRAWN"): "LEARNER_WITHDREW",
                ("WITHDRAWN", "ACTIVE"): "ENROLLMENT_REINSTATED",
                ("ACTIVE", "COMPLETED"): "TERM_COMPLETED",
            }.get((enrollment.enrollment_status, status))
            if expected_reason is None:
                raise _Refusal(
                    "INVALID_STATUS_TRANSITION",
                    f"Enrollment {ref} cannot move from {enrollment.enrollment_status} to "
                    f"{status}.",
                    "enrollment_status",
                )
            if reason != expected_reason:
                raise _Refusal(
                    "REASON_NOT_APPLICABLE",
                    f"Transition {enrollment.enrollment_status} to {status} requires reason_code "
                    f"{expected_reason}.",
                    "reason_code",
                )
            now = self._now()
            if effective > now:
                raise _Refusal(
                    "EFFECTIVE_AT_OUT_OF_RANGE",
                    f"status_effective_at {status_effective_at} is later than the current instant "
                    f"{now.isoformat()}.",
                    "status_effective_at",
                )
            if effective < _parse_instant(enrollment.recorded_at):
                raise _Refusal(
                    "EFFECTIVE_AT_OUT_OF_RANGE",
                    f"status_effective_at {status_effective_at} precedes the enrollment's last "
                    f"recorded write {enrollment.recorded_at}.",
                    "status_effective_at",
                )
            term = self.config.terms.get(enrollment.term_code)
            if term is None:
                raise _Refusal(
                    "TERM_NOT_FOUND",
                    f"Enrollment {ref} names unknown term {enrollment.term_code}.",
                    "enrollment_reference",
                )
            local_moment = effective.astimezone(LOCAL_TZ)
            term_start = _parse_date(term.start_date)
            term_end = _parse_date(term.end_date)
            if status != "ACTIVE" and local_moment.date() < term_start:
                raise _Refusal(
                    "TERM_NOT_STARTED",
                    f"The term starts {term.start_date}; a standing change cannot take effect "
                    f"before then.",
                    "status_effective_at",
                )
            if status == "COMPLETED":
                cutoff = datetime.combine(term_end, datetime.min.time()).replace(
                    hour=23, minute=59, tzinfo=LOCAL_TZ
                )
                if local_moment < cutoff:
                    raise _Refusal(
                        "COMPLETION_BEFORE_TERM_END",
                        f"A COMPLETED standing cannot be effective before the term end date "
                        f"{term.end_date}.",
                        "status_effective_at",
                    )
            before_status = enrollment.enrollment_status
            enrollment.enrollment_status = status
            enrollment.status_effective_at = effective.isoformat()
            enrollment.reason_code = reason
            enrollment.recorded_at = now.isoformat()
            enrollment.ended_on = None if status == "ACTIVE" else local_moment.date().isoformat()
            version = self._issue_version(
                enrollment.learner_reference, enrollment.term_code, reason
            )
            audit = self._event(
                subject_reference=enrollment.learner_reference,
                event_kind="ENROLLMENT_STATUS_CHANGED",
                reason_code=reason,
                changed_fields=[
                    ChangedField(field="enrollment_status", before=before_status, after=status),
                    ChangedField(
                        field="status_effective_at",
                        before=None,
                        after=enrollment.status_effective_at,
                    ),
                ],
                resulting_roster_version=version.version_number,
            )
            payload = {
                "enrollment": self._enrollment_payload(enrollment),
                "roster_version": {
                    "learner_reference": version.learner_reference,
                    "term_code": version.term_code,
                    "version_number": version.version_number,
                    "issued_at": version.issued_at,
                    "supersedes_version_number": version.supersedes_version_number,
                    "change_reason": version.change_reason,
                    "enrollment_lines": self._version_payload(version)["enrollment_lines"],
                },
                "audit_reference": audit,
            }
            self._install()
            return payload
        except _Refusal as exc:
            self.config = original
            return self._refuse(exc.code, exc.message, exc.field)
        except Exception as exc:  # noqa: BLE001
            self.config = original
            return self._refuse("INVALID_ARGUMENT", str(exc))

    @tool
    def correct_enrollment(
        self,
        enrollment_reference: str,
        section_reference: str,
        reason_code: str,
        new_term_code: Optional[str] = None,
        effective_at: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
    ) -> dict:
        """Fix a mis-keyed section or term on a live enrollment, preserving earlier versions.

        A same-term move supersedes the old enrollment row and opens a replacement in the new
        section; a term change moves the enrollment to the corrected term when the new section
        belongs to it. New roster versions are issued on every affected learner-term chain and
        no earlier version or enrollment row is deleted.

        Args:
            enrollment_reference: Enrollment to correct, e.g. ENR-100001.
            section_reference: Corrected section; must differ from the current one.
            reason_code: WRONG_SECTION, WRONG_TERM or MIS_KEYED_REFERENCE.
            new_term_code: Corrected term code; omit for a same-term section correction.
            effective_at: Optional instant the corrected placement takes effect, defaulting to
                the current instant and never later than it.

        Returns:
            Object with superseded_enrollment, the resulting enrollment,
            roster_versions_issued and the audit_reference.
        """
        original = self.config
        try:
            self.config = self._begin()
            ref = self._need_str(enrollment_reference, "enrollment_reference")
            sec = self._need_str(section_reference, "section_reference")
            reason = self._need_reason(
                reason_code, "reason_code", ["WRONG_SECTION", "WRONG_TERM", "MIS_KEYED_REFERENCE"]
            )
            enrollment = self.config.enrollments.get(ref)
            if enrollment is None:
                raise _Refusal(
                    "ENROLLMENT_NOT_FOUND",
                    f"No enrollment with reference {ref}.",
                    "enrollment_reference",
                )
            if enrollment.record_status == "SUPERSEDED":
                raise _Refusal(
                    "ENROLLMENT_SUPERSEDED",
                    f"Enrollment {ref} was already superseded; correct the current enrollment.",
                    "enrollment_reference",
                )
            if enrollment.record_status == "RETIRED":
                raise _Refusal(
                    "ENROLLMENT_RETIRED",
                    f"Enrollment {ref} was retired by an identity merge; split the merge first.",
                    "enrollment_reference",
                )
            if sec == enrollment.section_reference:
                raise _Refusal(
                    "SAME_SECTION",
                    f"Enrollment {ref} is already in section {sec}.",
                    "section_reference",
                )
            section = self.config.sections.get(sec)
            if section is None:
                raise _Refusal(
                    "SECTION_NOT_FOUND", f"No section with reference {sec}.", "section_reference"
                )
            now = self._now()
            moment = now
            if effective_at is not None:
                moment = self._need_instant(effective_at, "effective_at")
                if moment > now:
                    raise _Refusal(
                        "EFFECTIVE_AT_OUT_OF_RANGE",
                        f"effective_at {effective_at} is later than the current instant "
                        f"{now.isoformat()}.",
                        "effective_at",
                    )
                if moment < _parse_instant(enrollment.recorded_at):
                    raise _Refusal(
                        "EFFECTIVE_AT_OUT_OF_RANGE",
                        f"effective_at {effective_at} precedes the enrollment's last recorded "
                        f"write {enrollment.recorded_at}.",
                        "effective_at",
                    )
            target_term = new_term_code if new_term_code is not None else enrollment.term_code
            target_term = self._need_str(target_term, "new_term_code")
            if target_term != section.term_code:
                raise _Refusal(
                    "SECTION_TERM_MISMATCH",
                    f"Section {sec} belongs to term {section.term_code}, not to the enrollment "
                    f"term {target_term}.",
                    "section_reference",
                )
            term = self.config.terms.get(target_term)
            if term is None:
                raise _Refusal(
                    "TERM_NOT_FOUND", f"No term with code {target_term}.", "new_term_code"
                )
            if not (
                _parse_date(term.start_date)
                <= _parse_date(enrollment.enrolled_on)
                <= _parse_date(term.end_date)
            ):
                raise _Refusal(
                    "ENROLLED_ON_OUT_OF_TERM",
                    f"enrolled_on {enrollment.enrolled_on} is outside term {target_term} "
                    f"({term.start_date} to {term.end_date}).",
                    "new_term_code",
                )
            for existing in self.config.enrollments.values():
                if (
                    existing.enrollment_reference != ref
                    and existing.learner_reference == enrollment.learner_reference
                    and existing.section_reference == sec
                    and existing.record_status not in ("RETIRED", "SUPERSEDED")
                ):
                    raise _Refusal(
                        "DUPLICATE_ENROLLMENT",
                        f"Learner {enrollment.learner_reference} already has a live enrollment "
                        f"{existing.enrollment_reference} in section {sec}.",
                        "section_reference",
                    )
            old_term = enrollment.term_code
            old_payload = {
                "enrollment_reference": enrollment.enrollment_reference,
                "section_reference": enrollment.section_reference,
                "term_code": enrollment.term_code,
                "enrollment_status": enrollment.enrollment_status,
            }
            issued = []
            if target_term == old_term:
                enrollment.record_status = "SUPERSEDED"
                enrollment.reason_code = reason
                enrollment.recorded_at = now.isoformat()
                old_payload["record_status"] = "SUPERSEDED"
                replacement = Enrollment(
                    enrollment_reference=self._next_enrollment_reference(),
                    learner_reference=enrollment.learner_reference,
                    section_reference=sec,
                    term_code=target_term,
                    enrollment_status=enrollment.enrollment_status,
                    status_effective_at=moment.isoformat(),
                    enrolled_on=enrollment.enrolled_on,
                    ended_on=enrollment.ended_on,
                    record_status="ACTIVE",
                    reason_code=reason,
                    recorded_at=now.isoformat(),
                )
                self.config.enrollments[replacement.enrollment_reference] = replacement
                result_enrollment = replacement
            else:
                enrollment.term_code = target_term
                enrollment.section_reference = sec
                enrollment.reason_code = reason
                enrollment.status_effective_at = moment.isoformat()
                enrollment.recorded_at = now.isoformat()
                result_enrollment = enrollment
                version = self._issue_version(enrollment.learner_reference, old_term, reason)
                issued.append(
                    {
                        "learner_reference": enrollment.learner_reference,
                        "term_code": old_term,
                        "version_number": version.version_number,
                    }
                )
            version = self._issue_version(
                result_enrollment.learner_reference, target_term, reason
            )
            issued.append(
                {
                    "learner_reference": result_enrollment.learner_reference,
                    "term_code": target_term,
                    "version_number": version.version_number,
                }
            )
            audit = self._event(
                subject_reference=result_enrollment.learner_reference,
                event_kind="ENROLLMENT_CORRECTED",
                reason_code=reason,
                changed_fields=[
                    ChangedField(
                        field="section_reference", before=old_payload["section_reference"], after=sec
                    ),
                    ChangedField(field="term_code", before=old_term, after=target_term),
                ],
                resulting_roster_version=version.version_number,
            )
            payload = {
                "superseded_enrollment": old_payload,
                "enrollment": self._enrollment_payload(result_enrollment),
                "roster_versions_issued": issued,
                "audit_reference": audit,
            }
            self._install()
            return payload
        except _Refusal as exc:
            self.config = original
            return self._refuse(exc.code, exc.message, exc.field)
        except Exception as exc:  # noqa: BLE001
            self.config = original
            return self._refuse("INVALID_ARGUMENT", str(exc))

    @tool
    def assign_section_tutor(
        self,
        section_reference: str,
        tutor_reference: str,
        assignment_role: str,
        effective_from: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        reason_code: str,
    ) -> dict:
        """Set or replace a section's PRIMARY tutor, or record an ASSISTING tutor.

        Replacing the PRIMARY supersedes the prior assignment (effective_to set) and issues a
        new roster version for every learner holding a non-retired enrollment in the section,
        so an assessor citing the earlier version must re-read. ASSISTING assignments never
        become the tutor of record and issue no version.

        Args:
            section_reference: Section receiving the assignment.
            tutor_reference: Tutor to assign; must exist and be staff_status ACTIVE.
            assignment_role: PRIMARY (tutor of record) or ASSISTING.
            effective_from: RFC 3339 instant the assignment is in force, not later than the
                current instant.
            reason_code: TUTOR_REASSIGNED or TUTOR_ASSIGNMENT_CORRECTED.

        Returns:
            Object with the new assignment, the superseded_assignment (null when none),
            roster_versions_issued and the audit_reference.
        """
        original = self.config
        try:
            self.config = self._begin()
            sec = self._need_str(section_reference, "section_reference")
            tutor_ref = self._need_str(tutor_reference, "tutor_reference")
            role = self._need_choice(assignment_role, "assignment_role", ASSIGNMENT_ROLES)
            effective = self._need_instant(effective_from, "effective_from")
            reason = self._need_reason(
                reason_code, "reason_code", ["TUTOR_REASSIGNED", "TUTOR_ASSIGNMENT_CORRECTED"]
            )
            section = self.config.sections.get(sec)
            if section is None:
                raise _Refusal(
                    "SECTION_NOT_FOUND", f"No section with reference {sec}.", "section_reference"
                )
            tutor = self.config.tutors.get(tutor_ref)
            if tutor is None:
                raise _Refusal(
                    "TUTOR_NOT_FOUND", f"No tutor with reference {tutor_ref}.", "tutor_reference"
                )
            if tutor.staff_status != "ACTIVE":
                raise _Refusal(
                    "TUTOR_NOT_ACTIVE",
                    f"Tutor {tutor_ref} has staff_status {tutor.staff_status} and cannot be "
                    "assigned.",
                    "tutor_reference",
                )
            now = self._now()
            if effective > now:
                raise _Refusal(
                    "EFFECTIVE_FROM_IN_FUTURE",
                    f"effective_from {effective_from} is later than the current instant "
                    f"{now.isoformat()}.",
                    "effective_from",
                )
            prior = self._primary_assignment(sec) if role == "PRIMARY" else None
            if prior is not None:
                if prior.tutor_reference == tutor_ref:
                    raise _Refusal(
                        "TUTOR_ALREADY_ASSIGNED",
                        f"Tutor {tutor_ref} is already the PRIMARY tutor of section {sec} "
                        f"(assignment {prior.assignment_reference}).",
                        "tutor_reference",
                    )
                if effective < _parse_instant(prior.effective_from):
                    raise _Refusal(
                        "EFFECTIVE_FROM_BEFORE_CURRENT",
                        f"effective_from {effective_from} precedes the current assignment's "
                        f"effective_from {prior.effective_from}.",
                        "effective_from",
                    )
            assignment = SectionTutorAssignment(
                assignment_reference=self._next_assignment_reference(),
                section_reference=sec,
                tutor_reference=tutor_ref,
                assignment_role=role,
                effective_from=effective.isoformat(),
                effective_to=None,
                record_status="ACTIVE",
                reason_code=reason,
                supersedes_assignment_reference=(
                    prior.assignment_reference if prior is not None else None
                ),
                recorded_at=now.isoformat(),
            )
            self.config.tutor_assignments[assignment.assignment_reference] = assignment
            superseded_payload = None
            if prior is not None:
                prior.record_status = "SUPERSEDED"
                prior.effective_to = effective.isoformat()
                superseded_payload = {
                    "assignment_reference": prior.assignment_reference,
                    "tutor_reference": prior.tutor_reference,
                    "record_status": prior.record_status,
                    "effective_to": prior.effective_to,
                }
            self._event(
                subject_reference=sec,
                event_kind="TUTOR_ASSIGNED",
                reason_code=reason,
                changed_fields=[
                    ChangedField(
                        field="primary_tutor_reference",
                        before=(prior.tutor_reference if prior is not None else None),
                        after=(tutor_ref if role == "PRIMARY" else None),
                    )
                ],
            )
            issued = []
            if role == "PRIMARY":
                learners = sorted(
                    {
                        e.learner_reference
                        for e in self.config.enrollments.values()
                        if e.section_reference == sec and e.record_status != "RETIRED"
                    }
                )
                for learner_ref in learners:
                    for term_code in self._non_retired_terms(learner_ref):
                        has_section = any(
                            e.section_reference == sec
                            for e in self._live_enrollments(learner_ref, term_code)
                            if e.record_status != "SUPERSEDED"
                        )
                        if not has_section:
                            continue
                        version = self._issue_version(learner_ref, term_code, reason)
                        issued.append(
                            {
                                "learner_reference": learner_ref,
                                "term_code": term_code,
                                "version_number": version.version_number,
                            }
                        )
            audit = self._event(
                subject_reference=sec,
                event_kind="TUTOR_ASSIGNED",
                reason_code=reason,
                changed_fields=[
                    ChangedField(
                        field="assignment_reference", before=None, after=assignment.assignment_reference
                    )
                ],
                resulting_roster_version=(issued[-1]["version_number"] if issued else None),
            )
            payload = {
                "assignment": self._assignment_payload(assignment),
                "superseded_assignment": superseded_payload,
                "roster_versions_issued": issued,
                "audit_reference": audit,
            }
            self._install()
            return payload
        except _Refusal as exc:
            self.config = original
            return self._refuse(exc.code, exc.message, exc.field)
        except Exception as exc:  # noqa: BLE001
            self.config = original
            return self._refuse("INVALID_ARGUMENT", str(exc))

    # -- reference data ----------------------------------------------------

    @tool
    def merge_learners(
        self,
        survivor_learner_reference: str,
        duplicate_learner_reference: str,
        reason_code: str,
        note: Optional[str] = None,
    ) -> dict:
        """Merge a duplicate learner identity into a survivor, keeping the reference resolvable.

        The duplicate becomes MERGED and redirects to the survivor; its non-retired
        enrollments are retired and a MERGED version is issued on its own chain for each
        affected term. The survivor keeps its identity, enrollments and versions unchanged.
        split_learner is the recovery path for a wrong merge.

        Args:
            survivor_learner_reference: Learner that keeps its identity, e.g. NS-2026-00417.
            duplicate_learner_reference: Learner that becomes MERGED, e.g. NS-2026-00419.
            reason_code: DUPLICATE_IDENTITY.
            note: Optional registrar note kept on the audit row only.

        Returns:
            Object with survivor and duplicate identity summaries,
            retired_enrollment_references, roster_versions_issued and the audit_reference.
        """
        original = self.config
        try:
            self.config = self._begin()
            survivor_ref = self._need_str(survivor_learner_reference, "survivor_learner_reference")
            dup_ref = self._need_str(duplicate_learner_reference, "duplicate_learner_reference")
            reason = self._need_reason(reason_code, "reason_code", ["DUPLICATE_IDENTITY"])
            if note is not None:
                note = self._need_str(note, "note")
            if survivor_ref == dup_ref:
                raise _Refusal(
                    "SELF_MERGE",
                    f"Learner {survivor_ref} cannot be merged into itself.",
                    "duplicate_learner_reference",
                )
            survivor = self.config.learners.get(survivor_ref)
            duplicate = self.config.learners.get(dup_ref)
            if survivor is None:
                raise _Refusal(
                    "LEARNER_NOT_FOUND",
                    f"No learner with reference {survivor_ref}.",
                    "survivor_learner_reference",
                )
            if duplicate is None:
                raise _Refusal(
                    "LEARNER_NOT_FOUND",
                    f"No learner with reference {dup_ref}.",
                    "duplicate_learner_reference",
                )
            if duplicate.identity_status == "MERGED":
                raise _Refusal(
                    "MERGE_CHAIN_UNSUPPORTED",
                    f"{dup_ref} is already merged into "
                    f"{duplicate.merged_into_learner_reference}; split it first to change "
                    "the merge.",
                    "duplicate_learner_reference",
                )
            for label, learner in (("survivor", survivor), ("duplicate", duplicate)):
                if learner.identity_status != "ACTIVE":
                    raise _Refusal(
                        "LEARNER_NOT_ACTIVE",
                        f"The {label} learner {learner.learner_reference} has identity_status "
                        f"{learner.identity_status}; only ACTIVE learners can be merged.",
                        (
                            "survivor_learner_reference"
                            if label == "survivor"
                            else "duplicate_learner_reference"
                        ),
                    )
            retired = []
            affected_terms = []
            for ref in sorted(self.config.enrollments):
                enrollment = self.config.enrollments[ref]
                if enrollment.learner_reference != dup_ref:
                    continue
                if enrollment.record_status == "RETIRED":
                    continue
                enrollment.record_status = "RETIRED"
                enrollment.recorded_at = self._now().isoformat()
                retired.append(ref)
                if enrollment.term_code not in affected_terms:
                    affected_terms.append(enrollment.term_code)
            duplicate.identity_status = "MERGED"
            duplicate.merged_into_learner_reference = survivor_ref
            duplicate.updated_at = self._now().isoformat()
            known = {(x.type, x.identifier) for x in survivor.external_identifiers}
            for identifier in duplicate.external_identifiers:
                if (identifier.type, identifier.identifier) not in known:
                    survivor.external_identifiers.append(identifier)
                    known.add((identifier.type, identifier.identifier))
            issued = []
            for term_code in sorted(affected_terms):
                version = self._issue_version(dup_ref, term_code, reason)
                issued.append(
                    {
                        "learner_reference": dup_ref,
                        "term_code": term_code,
                        "version_number": version.version_number,
                    }
                )
            audit = self._event(
                subject_reference=dup_ref,
                event_kind="LEARNERS_MERGED",
                reason_code=reason,
                changed_fields=[
                    ChangedField(field="identity_status", before="ACTIVE", after="MERGED"),
                    ChangedField(
                        field="merged_into_learner_reference", before=None, after=survivor_ref
                    ),
                ],
                resulting_roster_version=(issued[-1]["version_number"] if issued else None),
                note=note,
            )
            payload = {
                "survivor": {
                    "learner_reference": survivor.learner_reference,
                    "display_name": survivor.display_name,
                    "identity_status": survivor.identity_status,
                    "merged_into_learner_reference": survivor.merged_into_learner_reference,
                },
                "duplicate": {
                    "learner_reference": duplicate.learner_reference,
                    "display_name": duplicate.display_name,
                    "identity_status": duplicate.identity_status,
                    "merged_into_learner_reference": duplicate.merged_into_learner_reference,
                },
                "retired_enrollment_references": retired,
                "roster_versions_issued": issued,
                "audit_reference": audit,
            }
            self._install()
            return payload
        except _Refusal as exc:
            self.config = original
            return self._refuse(exc.code, exc.message, exc.field)
        except Exception as exc:  # noqa: BLE001
            self.config = original
            return self._refuse("INVALID_ARGUMENT", str(exc))

    @tool
    def split_learner(
        self,
        duplicate_learner_reference: str,
        survivor_learner_reference: str,
        reason_code: str,
        note: Optional[str] = None,
    ) -> dict:
        """Undo a wrong merge: restore the duplicate's identity and enrollments.

        The duplicate returns to ACTIVE with its redirect cleared and the enrollments the
        merge retired become non-retired again with their prior standing intact; new roster
        versions are issued for the duplicate and the survivor in each affected term. The
        merge audit row stays readable.

        Args:
            duplicate_learner_reference: Merged learner to restore, e.g. NS-2026-00419.
            survivor_learner_reference: Reference it was merged into; must match the redirect.
            reason_code: WRONG_MERGE_SPLIT.
            note: Optional registrar note kept on the audit row only.

        Returns:
            Object with restored_learner, survivor, restored_enrollment_references,
            roster_versions_issued and the audit_reference.
        """
        original = self.config
        try:
            self.config = self._begin()
            dup_ref = self._need_str(duplicate_learner_reference, "duplicate_learner_reference")
            survivor_ref = self._need_str(survivor_learner_reference, "survivor_learner_reference")
            reason = self._need_reason(reason_code, "reason_code", ["WRONG_MERGE_SPLIT"])
            if note is not None:
                note = self._need_str(note, "note")
            duplicate = self.config.learners.get(dup_ref)
            if duplicate is None:
                raise _Refusal(
                    "LEARNER_NOT_FOUND",
                    f"No learner with reference {dup_ref}.",
                    "duplicate_learner_reference",
                )
            if duplicate.identity_status != "MERGED":
                raise _Refusal(
                    "NOT_MERGED",
                    f"{dup_ref} is not a merged learner; there is no redirect to clear.",
                    "duplicate_learner_reference",
                )
            if duplicate.merged_into_learner_reference != survivor_ref:
                raise _Refusal(
                    "SURVIVOR_MISMATCH",
                    f"{dup_ref} is merged into "
                    f"{duplicate.merged_into_learner_reference}, not {survivor_ref}.",
                    "survivor_learner_reference",
                )
            survivor = self.config.learners.get(survivor_ref)
            if survivor is None:
                raise _Refusal(
                    "LEARNER_NOT_FOUND",
                    f"No learner with reference {survivor_ref}.",
                    "survivor_learner_reference",
                )
            restored = []
            affected_terms = []
            for ref in sorted(self.config.enrollments):
                enrollment = self.config.enrollments[ref]
                if enrollment.learner_reference != dup_ref:
                    continue
                if enrollment.record_status != "RETIRED":
                    continue
                enrollment.record_status = "ACTIVE"
                enrollment.recorded_at = self._now().isoformat()
                restored.append(ref)
                if enrollment.term_code not in affected_terms:
                    affected_terms.append(enrollment.term_code)
            duplicate.identity_status = "ACTIVE"
            duplicate.merged_into_learner_reference = None
            duplicate.updated_at = self._now().isoformat()
            survivor.updated_at = self._now().isoformat()
            issued = []
            for term_code in sorted(affected_terms):
                version = self._issue_version(dup_ref, term_code, reason)
                issued.append(
                    {
                        "learner_reference": dup_ref,
                        "term_code": term_code,
                        "version_number": version.version_number,
                    }
                )
            for term_code in self._non_retired_terms(survivor_ref):
                version = self._issue_version(survivor_ref, term_code, reason)
                issued.append(
                    {
                        "learner_reference": survivor_ref,
                        "term_code": term_code,
                        "version_number": version.version_number,
                    }
                )
            audit = self._event(
                subject_reference=dup_ref,
                event_kind="LEARNER_SPLIT",
                reason_code=reason,
                changed_fields=[
                    ChangedField(field="identity_status", before="MERGED", after="ACTIVE"),
                    ChangedField(
                        field="merged_into_learner_reference", before=survivor_ref, after=None
                    ),
                ],
                resulting_roster_version=(issued[-1]["version_number"] if issued else None),
                note=note,
            )
            payload = {
                "restored_learner": {
                    "learner_reference": duplicate.learner_reference,
                    "display_name": duplicate.display_name,
                    "identity_status": duplicate.identity_status,
                    "merged_into_learner_reference": duplicate.merged_into_learner_reference,
                },
                "survivor": {
                    "learner_reference": survivor.learner_reference,
                    "display_name": survivor.display_name,
                    "identity_status": survivor.identity_status,
                },
                "restored_enrollment_references": restored,
                "roster_versions_issued": issued,
                "audit_reference": audit,
            }
            self._install()
            return payload
        except _Refusal as exc:
            self.config = original
            return self._refuse(exc.code, exc.message, exc.field)
        except Exception as exc:  # noqa: BLE001
            self.config = original
            return self._refuse("INVALID_ARGUMENT", str(exc))

    @tool
    def get_reference_data(self) -> dict:
        """Return the closed catalogs and reference records before any write.

        Returns every term (including the closed Spring 2026 term), course, section
        with its current PRIMARY tutor, and tutor, plus the closed status, role,
        reason and event-kind vocabularies and the date, instant and timezone rules.
        """
        sections = []
        for ref in sorted(self.config.sections):
            section = self.config.sections[ref]
            tutor_ref, _, _ = self._tutor_of_record(ref)
            sections.append(
                {
                    "section_reference": section.section_reference,
                    "course_code": section.course_code,
                    "term_code": section.term_code,
                    "section_code": section.section_code,
                    "title": section.title,
                    "class_type": section.class_type,
                    "location": section.location,
                    "status": section.status,
                    "primary_tutor_reference": tutor_ref,
                }
            )
        return {
            "terms": [
                {
                    "term_code": self.config.terms[c].term_code,
                    "title": self.config.terms[c].title,
                    "session_type": self.config.terms[c].session_type,
                    "start_date": self.config.terms[c].start_date,
                    "end_date": self.config.terms[c].end_date,
                    "parent_term_code": self.config.terms[c].parent_term_code,
                    "status": self.config.terms[c].status,
                }
                for c in sorted(self.config.terms, reverse=True)
            ],
            "courses": [
                {
                    "course_code": self.config.courses[c].course_code,
                    "title": self.config.courses[c].title,
                    "subject_code": self.config.courses[c].subject_code,
                    "status": self.config.courses[c].status,
                }
                for c in sorted(self.config.courses)
            ],
            "sections": sections,
            "tutors": [
                {
                    "tutor_reference": self.config.tutors[t].tutor_reference,
                    "given_name": self.config.tutors[t].given_name,
                    "family_name": self.config.tutors[t].family_name,
                    "display_name": self.config.tutors[t].display_name,
                    "staff_status": self.config.tutors[t].staff_status,
                }
                for t in sorted(self.config.tutors)
            ],
            "catalogs": {
                "assignment_roles": list(ASSIGNMENT_ROLES),
                "enrollment_statuses": list(ENROLLMENT_STATUSES),
                "identity_statuses": list(IDENTITY_STATUSES),
                "record_statuses": ["ACTIVE", "SUPERSEDED", "RETIRED", "WITHDRAWN"],
                "session_types": list(SESSION_TYPES),
                "reason_codes": list(REASON_CODES),
                "event_kinds": list(EVENT_KINDS),
            },
            "rules": {
                "timezone": "America/New_York",
                "date_rule": "term, section and enrollment dates are local calendar dates",
                "instant_rule": "stored instants are RFC 3339 with offset",
                "learner_reference_format": "NS-<year>-<5 digits>",
                "version_scope": "monotonic per learner per term",
            },
        }

    @tool
    def list_learners(
        self,
        learner_reference: Optional[str] = None,
        name_fragment: Optional[str] = None,
        external_identifier: Optional[str] = None,
        section_reference: Optional[str] = None,
        identity_status: Optional[str] = None,
        include_merged: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Search learner identities by reference, name, identifier, section or status.

        Args:
            learner_reference: Exact reference such as NS-2026-00417; matches even a
                merged or retired identity.
            name_fragment: Case-insensitive substring of given, family or display name.
            external_identifier: Value matched against any external identifier entry.
            section_reference: Returns learners holding a non-retired enrollment there.
            identity_status: ACTIVE, MERGED or RETIRED.
            include_merged: When true, merged identities also appear in name, identifier
                and section searches, with their redirect target.
            limit: Page size, 1 to 200. Defaults to 50.
            offset: Rows to skip. Defaults to 0.

        Returns:
            Object with learners (each row carrying resolved_learner_reference), total,
            limit and offset. No match is an empty list, never a refusal.
        """
        try:
            page = self._need_int(limit, "limit", 1, 200)
            skip = self._need_int(offset, "offset", 0, 1_000_000)
            include = self._need_bool(include_merged, "include_merged")
            status_filter = None
            if identity_status is not None:
                status_filter = self._need_choice(identity_status, "identity_status", IDENTITY_STATUSES)
            ref_filter = None
            if learner_reference is not None:
                ref_filter = self._need_str(learner_reference, "learner_reference")
            fragment = None
            if name_fragment is not None:
                fragment = self._need_str(name_fragment, "name_fragment").lower()
            ext = None
            if external_identifier is not None:
                ext = self._need_str(external_identifier, "external_identifier")
            sec = None
            if section_reference is not None:
                sec = self._need_str(section_reference, "section_reference")

            if ref_filter is not None:
                found = self.config.learners.get(ref_filter)
                candidates = [found] if found is not None else []
            else:
                candidates = [self.config.learners[r] for r in sorted(self.config.learners)]

            rows = []
            for learner in candidates:
                if ref_filter is None and learner.identity_status == "MERGED" and not include:
                    continue
                if status_filter is not None and learner.identity_status != status_filter:
                    continue
                if fragment is not None:
                    haystack = " ".join(
                        [learner.given_name, learner.family_name, learner.display_name]
                    ).lower()
                    if fragment not in haystack:
                        continue
                if ext is not None:
                    if not any(x.identifier == ext for x in learner.external_identifiers):
                        continue
                if sec is not None:
                    if not any(
                        e.learner_reference == learner.learner_reference
                        and e.section_reference == sec
                        and e.record_status != "RETIRED"
                        for e in self.config.enrollments.values()
                    ):
                        continue
                rows.append(self._learner_payload(learner))

            total = len(rows)
            return {
                "learners": rows[skip : skip + page],
                "total": total,
                "limit": page,
                "offset": skip,
            }
        except _Refusal as exc:
            return self._refuse(exc.code, exc.message, exc.field)

    @tool
    def get_learner_roster(
        self, learner_reference: str, term_code: Optional[str] = None
    ) -> dict:
        """Read the learner's current roster version for a term, with derived active flag.

        Args:
            learner_reference: Reference cited by the peer, e.g. NS-2026-00417; a merged
                reference is redirected to its survivor.
            term_code: Term whose roster is cited, e.g. 2026-SU-EVE. Omit only when the
                learner holds enrollments in exactly one term.

        Returns:
            Object with the resolved learner, term window, current_version_number,
            issued_at, identity status, active_for_submission, evaluated_at and each
            enrollment line with its tutor of record and active_for_assessment.
        """
        try:
            ref = self._need_str(learner_reference, "learner_reference")
            requested = ref
            learner, resolved = self._resolve(ref)
            if learner is None:
                return self._refuse(
                    "LEARNER_NOT_FOUND",
                    f"No learner with reference {ref}.",
                    "learner_reference",
                )
            terms = self._non_retired_terms(resolved)
            term = None
            if term_code is not None:
                code = self._need_str(term_code, "term_code")
                term = self.config.terms.get(code)
                if term is None:
                    return self._refuse(
                        "TERM_NOT_FOUND",
                        f"No term with code {code}.",
                        "term_code",
                    )
                if code not in terms:
                    return self._refuse(
                        "ROSTER_NOT_FOUND",
                        f"Learner {resolved} has no enrollment in term {code}.",
                        "term_code",
                    )
            else:
                if not terms:
                    return self._refuse(
                        "ROSTER_NOT_FOUND",
                        f"Learner {resolved} has no enrollment in any term.",
                        "learner_reference",
                    )
                if len(terms) > 1:
                    return self._refuse(
                        "TERM_REQUIRED",
                        "The learner holds enrollments in more than one term; supply term_code.",
                        "term_code",
                    )
                term = self.config.terms[terms[0]]
            version = self._current_version(resolved, term.term_code)
            if version is None:
                return self._refuse(
                    "ROSTER_NOT_FOUND",
                    f"No roster version has been issued for learner {resolved} in term "
                    f"{term.term_code}.",
                    "term_code",
                )
            within = self._in_term_window(term)
            lines = []
            for line in version.enrollment_lines:
                lines.append(
                    {
                        "enrollment_reference": line.enrollment_reference,
                        "course_code": line.course_code,
                        "section_reference": line.section_reference,
                        "section_code": line.section_code,
                        "tutor_reference": line.tutor_reference,
                        "tutor_display_name": line.tutor_display_name,
                        "enrollment_status": line.enrollment_status,
                        "status_effective_at": line.status_effective_at,
                        "active_for_assessment": bool(
                            line.enrollment_status == "ACTIVE" and within
                        ),
                    }
                )
            return {
                "requested_learner_reference": requested,
                "learner_reference": resolved,
                "resolved_from_learner_reference": (
                    resolved if requested != resolved else None
                ),
                "term_code": term.term_code,
                "term_start_date": term.start_date,
                "term_end_date": term.end_date,
                "current_version_number": version.version_number,
                "issued_at": version.issued_at,
                "learner_display_name": version.learner_display_name,
                "identity_status": version.identity_status,
                "active_for_submission": bool(
                    within and any(l["enrollment_status"] == "ACTIVE" for l in lines)
                ),
                "evaluated_at": _fmt_local(self._now()),
                "enrollments": lines,
            }
        except _Refusal as exc:
            return self._refuse(exc.code, exc.message, exc.field)

    @tool
    def get_roster_version(self, learner_reference: str, version_number: int) -> dict:
        """Read one exact frozen roster version and whether it has been superseded.

        Args:
            learner_reference: Reference the version was issued under, e.g. NS-2026-00417.
            version_number: Exact positive version number cited by the caller.

        Returns:
            The frozen snapshot verbatim plus is_current, superseded_by_version_number,
            current_version_number and merged_into_learner_reference. An unknown pair is
            refused, never silently replaced by the current version.
        """
        try:
            ref = self._need_str(learner_reference, "learner_reference")
            number = self._need_int(version_number, "version_number", 1, 1_000_000)
            chain_key = None
            chain = None
            for key in sorted(self.config.roster_versions):
                if not key.startswith(ref + "|"):
                    continue
                for candidate in self.config.roster_versions[key]:
                    if candidate.version_number == number:
                        chain_key = key
                        chain = self.config.roster_versions[key]
                        break
                if chain is not None:
                    break
            if chain is None or chain_key is None:
                return self._refuse(
                    "ROSTER_VERSION_NOT_FOUND",
                    f"No roster version {number} exists for learner {ref} in any term.",
                    "version_number",
                )
            version = next(v for v in chain if v.version_number == number)
            current = chain[-1]
            superseded_by = None
            for candidate in chain:
                if candidate.supersedes_version_number == number:
                    superseded_by = candidate.version_number
                    break
            learner = self.config.learners.get(ref)
            payload = self._version_payload(version)
            payload.update(
                {
                    "merged_into_learner_reference": (
                        learner.merged_into_learner_reference if learner else None
                    ),
                    "is_current": version.version_number == current.version_number,
                    "superseded_by_version_number": superseded_by,
                    "current_version_number": current.version_number,
                }
            )
            return payload
        except _Refusal as exc:
            return self._refuse(exc.code, exc.message, exc.field)

    @tool
    def check_tutor_assignment(
        self,
        learner_reference: str,
        tutor_reference: str,
        term_code: str,
        section_reference: Optional[str] = None,
        version_number: Optional[int] = None,
    ) -> dict:
        """Grading gate: is this tutor the tutor of record for the learner at that version?

        Args:
            learner_reference: Learner being assessed, e.g. NS-2026-00417; a merged
                reference is redirected to its survivor.
            tutor_reference: Tutor claiming the assessment right, e.g. TUT-2026-0001.
            term_code: Term whose roster version is checked, e.g. 2026-SU-EVE.
            section_reference: Section of the assignment; omit to match any section.
            version_number: Version the caller read and is citing; omit for the current one.

        Returns:
            Object with authorized, mismatch_reason, checked_version_number,
            current_version_number, cited_version_stale, the matching line's
            enrollment_status and tutor of record, and the assignment in force.
        """
        try:
            requested = self._need_str(learner_reference, "learner_reference")
            tutor_ref = self._need_str(tutor_reference, "tutor_reference")
            code = self._need_str(term_code, "term_code")
            sec = None
            if section_reference is not None:
                sec = self._need_str(section_reference, "section_reference")
            cited = None
            if version_number is not None:
                cited = self._need_int(version_number, "version_number", 1, 1_000_000)
            if tutor_ref not in self.config.tutors:
                return self._refuse(
                    "TUTOR_NOT_FOUND", f"No tutor with reference {tutor_ref}.", "tutor_reference"
                )
            learner, resolved = self._resolve(requested)
            if learner is None:
                return self._refuse(
                    "LEARNER_NOT_FOUND",
                    f"No learner with reference {requested}.",
                    "learner_reference",
                )
            if code not in self.config.terms:
                return self._refuse(
                    "TERM_NOT_FOUND", f"No term with code {code}.", "term_code"
                )
            chain = self._versions(resolved, code)
            if not chain:
                return self._refuse(
                    "ROSTER_NOT_FOUND",
                    f"No roster version has been issued for learner {resolved} in term {code}.",
                    "term_code",
                )
            current = chain[-1]
            if cited is not None:
                match = next((v for v in chain if v.version_number == cited), None)
                if match is None:
                    if any(
                        v.version_number == cited
                        for key in self.config.roster_versions
                        if key.startswith(resolved + "|")
                        for v in self.config.roster_versions[key]
                    ):
                        return self._refuse(
                            "TERM_MISMATCH",
                            f"Roster version {cited} for learner {resolved} does not belong to "
                            f"term {code}.",
                            "version_number",
                        )
                    return self._refuse(
                        "ROSTER_VERSION_NOT_FOUND",
                        f"No roster version {cited} exists for learner {resolved} in term {code}.",
                        "version_number",
                    )
                version = match
            else:
                version = current

            line = None
            for candidate in version.enrollment_lines:
                if sec is not None and candidate.section_reference != sec:
                    continue
                if candidate.tutor_reference == tutor_ref:
                    line = candidate
                    break
            authorized = bool(line is not None and line.enrollment_status == "ACTIVE")
            if authorized:
                mismatch_reason = None
            elif line is not None:
                mismatch_reason = (
                    f"The snapshot lists this tutor but the enrollment status is "
                    f"{line.enrollment_status}, not ACTIVE."
                )
            elif sec is not None:
                mismatch_reason = (
                    "The checked roster version does not list this tutor as the tutor of record "
                    "for the requested section."
                )
            else:
                mismatch_reason = (
                    "The checked roster version lists no enrollment line with this tutor."
                )

            assignment = self._primary_assignment(sec) if sec is not None else None
            return {
                "learner_reference": resolved,
                "resolved_from_learner_reference": (
                    resolved if requested != resolved else None
                ),
                "term_code": code,
                "section_reference": sec if sec is not None else (
                    line.section_reference if line is not None else None
                ),
                "tutor_reference": tutor_ref,
                "authorized": authorized,
                "mismatch_reason": mismatch_reason,
                "checked_version_number": version.version_number,
                "current_version_number": current.version_number,
                "cited_version_stale": bool(
                    cited is not None and version.version_number != current.version_number
                ),
                "enrollment_status": line.enrollment_status if line is not None else None,
                "tutor_of_record_reference": line.tutor_reference if line is not None else None,
                "assignment_reference": (
                    assignment.assignment_reference if assignment is not None else None
                ),
                "assignment_role": assignment.assignment_role if assignment is not None else None,
                "effective_from": assignment.effective_from if assignment is not None else None,
                "effective_to": assignment.effective_to if assignment is not None else None,
                "checked_at": _fmt_local(self._now()),
            }
        except _Refusal as exc:
            return self._refuse(exc.code, exc.message, exc.field)

    @tool
    def list_section_roster(
        self,
        section_reference: str,
        include_inactive: bool = True,
        limit: int = 100,
        offset: int = 0,
    ) -> dict:
        """Read a section's enrolled learners with each learner's current roster version.

        Args:
            section_reference: Section to read, e.g. SEC-DATA-110-EN-01-2026-SU-EVE.
            include_inactive: When true (default) learners whose enrollment is WITHDRAWN
                or COMPLETED are listed with their standing; false returns only ACTIVE.
            limit: Page size, 1 to 200. Defaults to 100.
            offset: Rows to skip. Defaults to 0.

        Returns:
            Object with the section, its primary tutor assignment, learners ordered by
            reference (each with enrollment_reference, standing, current_version_number
            and active_for_assessment), total, limit and offset.
        """
        try:
            sec = self._need_str(section_reference, "section_reference")
            include = self._need_bool(include_inactive, "include_inactive")
            page = self._need_int(limit, "limit", 1, 200)
            skip = self._need_int(offset, "offset", 0, 1_000_000)
            section = self.config.sections.get(sec)
            if section is None:
                return self._refuse(
                    "SECTION_NOT_FOUND",
                    f"No section with reference {sec}.",
                    "section_reference",
                )
            term = self.config.terms.get(section.term_code)
            within = self._in_term_window(term) if term is not None else False
            rows = []
            for e in self.config.enrollments.values():
                if e.section_reference != sec or e.record_status in ("RETIRED", "SUPERSEDED"):
                    continue
                if not include and e.enrollment_status != "ACTIVE":
                    continue
                learner = self.config.learners.get(e.learner_reference)
                if learner is None or learner.identity_status == "MERGED":
                    continue
                version = self._current_version(e.learner_reference, section.term_code)
                rows.append(
                    {
                        "learner_reference": e.learner_reference,
                        "display_name": learner.display_name,
                        "identity_status": learner.identity_status,
                        "enrollment_reference": e.enrollment_reference,
                        "enrollment_status": e.enrollment_status,
                        "status_effective_at": e.status_effective_at,
                        "current_version_number": (
                            version.version_number if version is not None else None
                        ),
                        "active_for_assessment": bool(
                            e.enrollment_status == "ACTIVE" and within
                        ),
                    }
                )
            rows.sort(key=lambda r: r["learner_reference"])
            tutor_ref, tutor_name, assignment = self._tutor_of_record(sec)
            return {
                "section": {
                    "section_reference": section.section_reference,
                    "course_code": section.course_code,
                    "term_code": section.term_code,
                    "section_code": section.section_code,
                    "title": section.title,
                },
                "primary_tutor": (
                    {
                        "tutor_reference": tutor_ref,
                        "display_name": tutor_name,
                        "assignment_reference": assignment.assignment_reference,
                        "effective_from": assignment.effective_from,
                    }
                    if assignment is not None
                    else None
                ),
                "learners": rows[skip : skip + page],
                "total": len(rows),
                "limit": page,
                "offset": skip,
            }
        except _Refusal as exc:
            return self._refuse(exc.code, exc.message, exc.field)

    @tool
    def list_roster_events(
        self,
        subject_reference: Optional[str] = None,
        event_kind: Optional[str] = None,
        occurred_from: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
        occurred_to: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read the append-only roster audit trail in ascending audit order.

        Args:
            subject_reference: Learner, section or tutor reference to trace.
            event_kind: One of the closed event kinds, e.g. ENROLLMENT_OPENED.
            occurred_from: Inclusive lower bound on occurred_at as an RFC 3339 instant.
            occurred_to: Inclusive upper bound on occurred_at as an RFC 3339 instant.
            limit: Page size, 1 to 200. Defaults to 50.
            offset: Rows to skip. Defaults to 0.

        Returns:
            Object with events (each carrying occurred_at, local_time, changed_fields and
            resulting_roster_version), total, limit and offset.
        """
        try:
            subject = None
            if subject_reference is not None:
                subject = self._need_str(subject_reference, "subject_reference")
            kind = None
            if event_kind is not None:
                kind = self._need_str(event_kind, "event_kind")
                if kind not in EVENT_KINDS:
                    return self._refuse(
                        "INVALID_EVENT_KIND",
                        f"{kind} is not in the event-kind catalog.",
                        "event_kind",
                    )
            lower = None
            if occurred_from is not None:
                lower = self._need_instant(occurred_from, "occurred_from")
            upper = None
            if occurred_to is not None:
                upper = self._need_instant(occurred_to, "occurred_to")
            page = self._need_int(limit, "limit", 1, 200)
            skip = self._need_int(offset, "offset", 0, 1_000_000)
            rows = []
            for event in sorted(self.config.events, key=lambda e: e.audit_reference):
                if subject is not None and event.subject_reference != subject:
                    continue
                if kind is not None and event.event_kind != kind:
                    continue
                if lower is not None or upper is not None:
                    moment = _parse_instant(event.occurred_at)
                    if lower is not None and moment < lower:
                        continue
                    if upper is not None and moment > upper:
                        continue
                rows.append(
                    {
                        "audit_reference": event.audit_reference,
                        "occurred_at": event.occurred_at,
                        "local_time": event.local_time,
                        "subject_reference": event.subject_reference,
                        "event_kind": event.event_kind,
                        "reason_code": event.reason_code,
                        "changed_fields": [
                            {"field": c.field, "before": c.before, "after": c.after}
                            for c in event.changed_fields
                        ],
                        "resulting_roster_version": event.resulting_roster_version,
                        "note": event.note,
                    }
                )
            return {
                "events": rows[skip : skip + page],
                "total": len(rows),
                "limit": page,
                "offset": skip,
            }
        except _Refusal as exc:
            return self._refuse(exc.code, exc.message, exc.field)


class _Refusal(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


TOOL_CLASS = RosterDesk


def advance(state: dict, new_time: str) -> dict:
    """Runtime clock advance hook: only the clock changes."""
    updated = dict(state)
    updated["current_time"] = new_time
    return updated


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants the WorldAuthor cannot check by path alone."""
    learners = after.get("learners", {}) or {}
    sections = after.get("sections", {}) or {}
    terms = after.get("terms", {}) or {}
    enrollments = after.get("enrollments", {}) or {}
    assignments = after.get("tutor_assignments", {}) or {}

    for ref, learner in learners.items():
        if learner.get("learner_reference") != ref:
            raise ValueError(
                f"Learner {ref}: learner_reference field must equal its key '{ref}'."
            )
        status = learner.get("identity_status")
        if status not in IDENTITY_STATUSES:
            raise ValueError(
                f"Learner {ref}: identity_status '{status}' is not one of {IDENTITY_STATUSES}."
            )
        target = learner.get("merged_into_learner_reference")
        if status == "MERGED":
            if not target or target not in learners:
                raise ValueError(
                    f"Learner {ref}: a MERGED learner needs merged_into_learner_reference "
                    f"naming an existing learner; got '{target}'."
                )
        elif target is not None:
            raise ValueError(
                f"Learner {ref}: merged_into_learner_reference must be null unless "
                f"identity_status is MERGED (got '{status}')."
            )

    for ref, section in sections.items():
        term = terms.get(section.get("term_code"))
        if term is None:
            raise ValueError(
                f"Section {ref}: term_code '{section.get('term_code')}' does not exist; "
                f"accepted terms are {sorted(terms)}."
            )

    for ref, enrollment in enrollments.items():
        if enrollment.get("enrollment_reference") != ref:
            raise ValueError(f"Enrollment {ref}: enrollment_reference must equal its key '{ref}'.")
        learner_ref = enrollment.get("learner_reference")
        if learner_ref not in learners:
            raise ValueError(
                f"Enrollment {ref}: learner_reference '{learner_ref}' does not exist; "
                f"accepted references are {sorted(learners)}."
            )
        section = sections.get(enrollment.get("section_reference"))
        if section is None:
            raise ValueError(
                f"Enrollment {ref}: section_reference '{enrollment.get('section_reference')}' "
                f"does not exist; accepted sections are {sorted(sections)}."
            )
        if section.get("term_code") != enrollment.get("term_code"):
            raise ValueError(
                f"Enrollment {ref}: term_code '{enrollment.get('term_code')}' must equal the "
                f"section's term '{section.get('term_code')}'."
            )
        if enrollment.get("enrollment_status") not in ENROLLMENT_STATUSES:
            raise ValueError(
                f"Enrollment {ref}: enrollment_status '{enrollment.get('enrollment_status')}' "
                f"is not one of {ENROLLMENT_STATUSES}."
            )
        if enrollment.get("record_status") not in ENROLLMENT_RECORD_STATUSES:
            raise ValueError(
                f"Enrollment {ref}: record_status '{enrollment.get('record_status')}' is not "
                f"one of {ENROLLMENT_RECORD_STATUSES}."
            )

    primaries: Dict[str, List[str]] = {}
    for ref, assignment in assignments.items():
        if assignment.get("assignment_reference") != ref:
            raise ValueError(f"Assignment {ref}: assignment_reference must equal its key '{ref}'.")
        if assignment.get("section_reference") not in sections:
            raise ValueError(
                f"Assignment {ref}: section_reference '{assignment.get('section_reference')}' "
                f"does not exist; accepted sections are {sorted(sections)}."
            )
        if assignment.get("record_status") not in ASSIGNMENT_RECORD_STATUSES:
            raise ValueError(
                f"Assignment {ref}: record_status '{assignment.get('record_status')}' is not "
                f"one of {ASSIGNMENT_RECORD_STATUSES}."
            )
        if assignment.get("assignment_role") not in ASSIGNMENT_ROLES:
            raise ValueError(
                f"Assignment {ref}: assignment_role '{assignment.get('assignment_role')}' is "
                f"not one of {ASSIGNMENT_ROLES}."
            )
        if assignment.get("assignment_role") == "PRIMARY" and assignment.get("record_status") == "ACTIVE":
            primaries.setdefault(assignment["section_reference"], []).append(ref)
    for section_ref, refs in primaries.items():
        if len(refs) > 1:
            raise ValueError(
                f"Section {section_ref}: only one PRIMARY assignment may be in force; found {refs}."
            )

    if mode == "seed":
        return
