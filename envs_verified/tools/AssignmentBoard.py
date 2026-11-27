"""AssignmentBoard - tutor-side assignment publishing desk for Northbridge Evening School.

Owns numbered, frozen assignment versions (brief file, rubric, base due instant and
submission window) for the Summer 2026 evening term, and serves the citable marking
basis that submission and grading peers read.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - the tz database is normally present
    from zoneinfo import ZoneInfo

    _NY_TZ = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    _NY_TZ = timezone(timedelta(hours=-4))

SCHOOL_TIME_ZONE = "America/New_York"
PUBLISHER_STAFF_REF = "STF-DORTIZ"
OPENING_INSTANT = "2026-07-20T22:00:00+00:00"
DUE_NOTE = (
    "due_at is the assignment base deadline; the learner's effective due instant is "
    "ExtensionDesk's decision and is not returned here."
)

WorkTypeCode = Literal["ASSIGNMENT", "SHORT_ANSWER_QUESTION", "MULTIPLE_CHOICE_QUESTION"]
GradingSchemeCode = Literal["PASS_FAIL_INCOMPLETE", "POINTS"]
AttachmentRoleCode = Literal["BRIEF", "RUBRIC_SHEET", "DATASET", "TEMPLATE", "OTHER"]
WithdrawalReasonCode = Literal[
    "WRONG_ATTACHMENT",
    "WRONG_RUBRIC",
    "WRONG_DUE_DATE",
    "WRONG_INSTRUCTIONS",
    "DUPLICATE_VERSION",
    "ASSIGNMENT_CANCELLED",
]
AssignmentStatusCode = Literal["DRAFT", "PUBLISHED", "CLOSED"]
VersionStatusCode = Literal["DRAFT", "PUBLISHED", "SUPERSEDED", "WITHDRAWN"]

ASSIGNMENT_STATUSES = ["DRAFT", "PUBLISHED", "CLOSED"]
VERSION_STATUSES = ["DRAFT", "PUBLISHED", "SUPERSEDED", "WITHDRAWN"]
WORK_TYPES = ["ASSIGNMENT", "SHORT_ANSWER_QUESTION", "MULTIPLE_CHOICE_QUESTION"]
GRADING_SCHEMES = ["PASS_FAIL_INCOMPLETE", "POINTS"]
ATTACHMENT_ROLES = ["BRIEF", "RUBRIC_SHEET", "DATASET", "TEMPLATE", "OTHER"]
WITHDRAWAL_REASONS = [
    "WRONG_ATTACHMENT",
    "WRONG_RUBRIC",
    "WRONG_DUE_DATE",
    "WRONG_INSTRUCTIONS",
    "DUPLICATE_VERSION",
    "ASSIGNMENT_CANCELLED",
]

LevelInput = Dict[str, Union[str, float, int, None]]
CriterionInput = Dict[str, Union[str, float, int, None, List[LevelInput]]]

# Sentinel distinguishing "argument omitted" from an explicit null window bound.
_KEEP = "\u0000__KEEP__"


# ---------------------------------------------------------------------------
# small pure helpers
# ---------------------------------------------------------------------------
def _parse_instant_text(value: str) -> Optional[datetime]:
    """Parse an ISO-8601 instant that must carry an explicit UTC offset."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    candidate = text
    if candidate.endswith("Z") or candidate.endswith("z"):
        candidate = candidate[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed


def _dec_of(value) -> Optional[Decimal]:
    """Convert a JSON number to Decimal from its decimal text, never a binary float."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        converted = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if not converted.is_finite():
        return None
    return converted


def _at_most_two_dp(value: Decimal) -> bool:
    try:
        return value == value.quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return False


def _is_hex64(value: str, lowercase_only: bool) -> bool:
    if not isinstance(value, str) or len(value) != 64:
        return False
    digits = "0123456789abcdef" if lowercase_only else "0123456789abcdefABCDEF"
    return all(ch in digits for ch in value)


def _section_key(course_code: str, section_code: str) -> str:
    return f"{course_code}/{section_code}"


# ---------------------------------------------------------------------------
# state models
# ---------------------------------------------------------------------------
class SectionReference(BaseModel):
    course_code: str = Field(description='Course identifier, e.g. "DATA-110-EN".')
    section_code: str = Field(description='Section identifier within the course, e.g. "01".')
    course_title: str = Field(description='Human title, e.g. "Practical Data Analysis".')
    term_code: str = Field(description='Term code, e.g. "SUMMER-2026".')
    term_start_date: str = Field(description="First day of the term, America/New_York calendar date.")
    term_end_date: str = Field(description="Last day of the term, America/New_York calendar date.")
    time_zone: str = Field(description='IANA zone deadline comparisons use, "America/New_York".')


class SectionKey(BaseModel):
    course_code: str = Field(description="Course code copied from the section catalogue.")
    section_code: str = Field(description="Section code copied from the section catalogue.")


class RubricLevel(BaseModel):
    level_label: str = Field(description="Performance level label, e.g. \"Exemplary\".")
    points: float = Field(ge=0, description="Points awarded at this level.")
    description: Optional[str] = Field(default=None, description="Level descriptor.")


class RubricCriterion(BaseModel):
    criterion_ref: str = Field(description='Criterion identifier, e.g. "A3-v1-c1".')
    assignment_ref: str = Field(description="Owning assignment identity.")
    version_number: int = Field(ge=1, description="Owning version number.")
    version_label: str = Field(description='Owning version label, e.g. "A3-v1".')
    position: int = Field(ge=1, description="1-based order of the criterion.")
    description: str = Field(description="What the criterion assesses.")
    points: float = Field(ge=0, description="Points available for this criterion.")
    levels: List[RubricLevel] = Field(default_factory=list, description="Ordered performance levels.")


class AssignmentAttachment(BaseModel):
    attachment_ref: str = Field(description='Minted identifier, e.g. "ATT-A3-01".')
    assignment_ref: str = Field(description="Owning assignment identity.")
    version_number: int = Field(ge=1, description="Version this file is bound to.")
    version_label: str = Field(description='Version label this file is bound to, e.g. "A3-v1".')
    role_code: AttachmentRoleCode = Field(description="BRIEF, RUBRIC_SHEET, DATASET, TEMPLATE or OTHER.")
    file_name: str = Field(description='Declared file name, e.g. "a3_brief.pdf".')
    content_type: str = Field(description='Declared MIME type, e.g. "application/pdf".')
    byte_size: int = Field(ge=0, description="Declared size in bytes.")
    sha256: str = Field(description="Lowercase 64-hex declared digest.")
    registered_at: str = Field(description="Offset-bearing instant the record was created.")


class AssignmentVersion(BaseModel):
    assignment_ref: str = Field(description="Owning assignment identity.")
    version_number: int = Field(ge=1, description="Monotonic version number, no gaps.")
    version_label: str = Field(description='Version label, e.g. "A3-v1".')
    status: VersionStatusCode = Field(description="DRAFT, PUBLISHED, SUPERSEDED or WITHDRAWN.")
    title: str = Field(description="Version title.")
    instructions: Optional[str] = Field(default=None, description="Brief text typed by the tutor.")
    due_at: Optional[str] = Field(default=None, description="Assignment base deadline, offset-bearing.")
    due_time_zone: str = Field(default=SCHOOL_TIME_ZONE, description="Zone the deadline is expressed in.")
    submission_window_open_at: Optional[str] = Field(default=None, description="Window open instant or null.")
    submission_window_close_at: Optional[str] = Field(default=None, description="Window close instant or null.")
    max_points: Optional[float] = Field(default=None, description="Positive maximum score, 2 dp.")
    grading_scheme: GradingSchemeCode = Field(default="PASS_FAIL_INCOMPLETE", description="Grading scheme code.")
    change_note: Optional[str] = Field(default=None, description="Why this version exists.")
    published_at: Optional[str] = Field(default=None, description="Instant this version was published.")
    published_by: Optional[str] = Field(default=None, description="Staff reference that published it.")
    supersedes_version_number: Optional[int] = Field(default=None, description="Replaced version number or null.")
    superseded_by_version_number: Optional[int] = Field(default=None, description="Replacing version number or null.")
    withdrawn_at: Optional[str] = Field(default=None, description="Withdrawal instant or null.")
    withdrawal_reason_code: Optional[WithdrawalReasonCode] = Field(default=None, description="Withdrawal reason or null.")
    withdrawal_note: Optional[str] = Field(default=None, description="Free-text withdrawal note or null.")
    created_at: str = Field(description="Instant the version record was created.")
    updated_at: str = Field(description="Instant of the last edit or lifecycle stamp.")


class Assignment(BaseModel):
    assignment_ref: str = Field(description='Stable identity, e.g. "A3".')
    section: SectionKey = Field(description="Course/section copied from the catalogue at creation.")
    title: str = Field(description="Header title mirroring the highest live version title.")
    work_type: WorkTypeCode = Field(default="ASSIGNMENT", description="Work type code fixed at creation.")
    publisher_staff_ref: str = Field(description="Staff reference of the publishing tutor.")
    status: AssignmentStatusCode = Field(description="DRAFT, PUBLISHED or CLOSED.")
    current_published_version_number: Optional[int] = Field(default=None, description="Citable marking basis or null.")
    open_draft_version_number: Optional[int] = Field(default=None, description="The one editable version or null.")
    latest_version_number: int = Field(default=0, ge=0, description="Highest live version number; 0 when none.")
    created_at: str = Field(description="Instant the assignment was created.")
    updated_at: str = Field(description="Instant of the last header change.")


# ---------------------------------------------------------------------------
# opening fixtures (shared facts, fixed by the brief)
# ---------------------------------------------------------------------------
def _opening_sections() -> Dict[str, SectionReference]:
    record = SectionReference(
        course_code="DATA-110-EN",
        section_code="01",
        course_title="Practical Data Analysis",
        term_code="SUMMER-2026",
        term_start_date="2026-07-06",
        term_end_date="2026-08-28",
        time_zone=SCHOOL_TIME_ZONE,
    )
    return {_section_key(record.course_code, record.section_code): record}


def _opening_assignments() -> Dict[str, Assignment]:
    record = Assignment(
        assignment_ref="A3",
        section=SectionKey(course_code="DATA-110-EN", section_code="01"),
        title="Cleaning a Public Dataset",
        work_type="ASSIGNMENT",
        publisher_staff_ref=PUBLISHER_STAFF_REF,
        status="PUBLISHED",
        current_published_version_number=1,
        open_draft_version_number=None,
        latest_version_number=1,
        created_at="2026-07-13T09:05:00-04:00",
        updated_at="2026-07-13T09:05:00-04:00",
    )
    return {"A3": record}


def _opening_versions() -> Dict[str, AssignmentVersion]:
    record = AssignmentVersion(
        assignment_ref="A3",
        version_number=1,
        version_label="A3-v1",
        status="PUBLISHED",
        title="Cleaning a Public Dataset",
        instructions="Clean the supplied extract and justify each transformation.",
        due_at="2026-07-24T23:59:00-04:00",
        due_time_zone=SCHOOL_TIME_ZONE,
        submission_window_open_at="2026-07-13T00:00:00-04:00",
        submission_window_close_at=None,
        max_points=40.0,
        grading_scheme="PASS_FAIL_INCOMPLETE",
        change_note="Initial publication",
        published_at="2026-07-13T09:05:00-04:00",
        published_by=PUBLISHER_STAFF_REF,
        supersedes_version_number=None,
        superseded_by_version_number=None,
        withdrawn_at=None,
        withdrawal_reason_code=None,
        withdrawal_note=None,
        created_at="2026-07-13T09:04:00-04:00",
        updated_at="2026-07-13T09:05:00-04:00",
    )
    return {"A3-v1": record}


def _opening_criteria() -> Dict[str, RubricCriterion]:
    specs = [
        (
            1,
            "Data cleaning completeness",
            [("Exemplary", 10.0, "Every documented defect handled"), ("Developing", 6.0, "Most defects handled")],
        ),
        (2, "Reproducibility of the steps", []),
        (3, "Interpretation of results", []),
        (4, "Presentation of the cleaned extract", []),
    ]
    out: Dict[str, RubricCriterion] = {}
    for position, description, levels in specs:
        ref = f"A3-v1-c{position}"
        out[ref] = RubricCriterion(
            criterion_ref=ref,
            assignment_ref="A3",
            version_number=1,
            version_label="A3-v1",
            position=position,
            description=description,
            points=10.0,
            levels=[RubricLevel(level_label=lbl, points=pts, description=desc) for lbl, pts, desc in levels],
        )
    return out


def _opening_attachments() -> Dict[str, AssignmentAttachment]:
    brief = AssignmentAttachment(
        attachment_ref="ATT-A3-01",
        assignment_ref="A3",
        version_number=1,
        version_label="A3-v1",
        role_code="BRIEF",
        file_name="a3_brief.pdf",
        content_type="application/pdf",
        byte_size=184320,
        sha256="9f2c1d7b0a4e5c6d8f9012345678abcd0123456789abcdef0123456789abcdef",
        registered_at="2026-07-13T09:04:00-04:00",
    )
    sheet = AssignmentAttachment(
        attachment_ref="ATT-A3-02",
        assignment_ref="A3",
        version_number=1,
        version_label="A3-v1",
        role_code="RUBRIC_SHEET",
        file_name="a3_rubric.pdf",
        content_type="application/pdf",
        byte_size=96256,
        sha256="3a7f0c9e1b2d4f6a8c0e2d4b6f8a0c2e4d6b8f0a2c4e6d8b0f2a4c6e8d0b2f4a",
        registered_at="2026-07-13T09:04:30-04:00",
    )
    return {brief.attachment_ref: brief, sheet.attachment_ref: sheet}


# ---------------------------------------------------------------------------
# authoring policy
# ---------------------------------------------------------------------------
AUTHORING_POLICY = {
    "seed": ["/assignments", "/versions", "/attachments", "/rubric_criteria"],
    "advance": [],
    "protected": [
        "/assignments/*/assignment_ref",
        "/assignments/*/section",
        "/assignments/*/work_type",
        "/assignments/*/publisher_staff_ref",
        "/assignments/*/created_at",
        "/versions/*/assignment_ref",
        "/versions/*/version_number",
        "/versions/*/version_label",
        "/versions/*/created_at",
        "/attachments/*/attachment_ref",
        "/attachments/*/assignment_ref",
        "/attachments/*/version_number",
        "/attachments/*/version_label",
        "/rubric_criteria/*/criterion_ref",
        "/rubric_criteria/*/assignment_ref",
        "/rubric_criteria/*/version_label",
        "/rubric_criteria/*/version_number",
    ],
    "collections": {
        "/assignments": {"key": "assignment_ref"},
        "/versions": {"key": "version_label"},
        "/attachments": {"key": "attachment_ref"},
        "/rubric_criteria": {"key": "criterion_ref"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the domain invariants a Seed or Advance author could break."""
    sections = after.get("sections") or {}
    assignments = after.get("assignments") or {}
    versions = after.get("versions") or {}
    criteria = after.get("rubric_criteria") or {}
    attachments = after.get("attachments") or {}

    for ref, record in assignments.items():
        section = record.get("section") or {}
        key = _section_key(section.get("course_code"), section.get("section_code"))
        if key not in sections:
            raise ValueError(
                f'assignment "{ref}" field "section" references unknown section "{key}"; '
                f"accepted sections: {sorted(sections)}"
            )
        if record.get("work_type") not in WORK_TYPES:
            raise ValueError(
                f'assignment "{ref}" field "work_type" is {record.get("work_type")!r}; '
                f"accepted values: {WORK_TYPES}"
            )
        if record.get("status") not in ASSIGNMENT_STATUSES:
            raise ValueError(
                f'assignment "{ref}" field "status" is {record.get("status")!r}; '
                f"accepted values: {ASSIGNMENT_STATUSES}"
            )

    for label, version in versions.items():
        aref = version.get("assignment_ref")
        if aref not in assignments:
            raise ValueError(
                f'version "{label}" field "assignment_ref" references unknown assignment "{aref}"; '
                f"accepted assignments: {sorted(assignments)}"
            )
        expected = f"{aref}-v{version.get('version_number')}"
        if label != expected or version.get("version_label") != expected:
            raise ValueError(
                f'version "{label}" field "version_label" must be "{expected}" for assignment "{aref}" '
                f"version {version.get('version_number')}"
            )
        if version.get("status") not in VERSION_STATUSES:
            raise ValueError(
                f'version "{label}" field "status" is {version.get("status")!r}; '
                f"accepted values: {VERSION_STATUSES}"
            )
        if version.get("status") != "DRAFT":
            total = Decimal("0")
            for cref, criterion in criteria.items():
                if criterion.get("version_label") == label:
                    total += _dec_of(criterion.get("points")) or Decimal("0")
            max_points = _dec_of(version.get("max_points"))
            if max_points is None:
                raise ValueError(f'version "{label}" field "max_points" is required once published')
            if total != max_points:
                raise ValueError(
                    f'version "{label}" rubric total {total} does not equal field "max_points" {max_points}'
                )

    for cref, criterion in criteria.items():
        label = criterion.get("version_label")
        if label not in versions:
            raise ValueError(
                f'criterion "{cref}" field "version_label" references unknown version "{label}"; '
                f"accepted versions: {sorted(versions)}"
            )
        points = _dec_of(criterion.get("points")) or Decimal("0")
        for level in criterion.get("levels") or []:
            lpoints = _dec_of(level.get("points")) or Decimal("0")
            if lpoints > points:
                raise ValueError(
                    f'criterion "{cref}" level "{level.get("level_label")}" points {lpoints} exceed '
                    f'field "points" {points}'
                )

    for aref, attachment in attachments.items():
        label = attachment.get("version_label")
        if label not in versions:
            raise ValueError(
                f'attachment "{aref}" field "version_label" references unknown version "{label}"; '
                f"accepted versions: {sorted(versions)}"
            )
        if attachment.get("assignment_ref") != versions[label].get("assignment_ref"):
            raise ValueError(
                f'attachment "{aref}" field "assignment_ref" must be '
                f'"{versions[label].get("assignment_ref")}" for version "{label}"'
            )

    for ref, record in assignments.items():
        numbers = [v.get("version_number") for v in versions.values() if v.get("assignment_ref") == ref]
        latest = record.get("latest_version_number")
        expected_latest = max(numbers) if numbers else 0
        if latest != expected_latest:
            raise ValueError(
                f'assignment "{ref}" field "latest_version_number" is {latest}; '
                f"accepted value: {expected_latest}"
            )
        current = record.get("current_published_version_number")
        if current is not None:
            label = f"{ref}-v{current}"
            if versions.get(label, {}).get("status") != "PUBLISHED":
                raise ValueError(
                    f'assignment "{ref}" field "current_published_version_number" points at "{label}", '
                    f'which is {versions.get(label, {}).get("status")!r}; accepted: a PUBLISHED version of "{ref}"'
                )
        if record.get("status") == "PUBLISHED" and current is None:
            raise ValueError(
                f'assignment "{ref}" field "status" is PUBLISHED but "current_published_version_number" is null; '
                f"accepted: a version number of a PUBLISHED version"
            )
        if record.get("status") == "DRAFT" and current is not None:
            raise ValueError(
                f'assignment "{ref}" field "status" is DRAFT but "current_published_version_number" is {current}; '
                f"accepted: null while DRAFT"
            )
        open_draft = record.get("open_draft_version_number")
        if open_draft is not None:
            label = f"{ref}-v{open_draft}"
            if versions.get(label, {}).get("status") != "DRAFT":
                raise ValueError(
                    f'assignment "{ref}" field "open_draft_version_number" points at "{label}", '
                    f'which is {versions.get(label, {}).get("status")!r}; accepted: a DRAFT version of "{ref}"'
                )


# ---------------------------------------------------------------------------
# main model
# ---------------------------------------------------------------------------
class MainModel(BaseModel):
    current_time: str = Field(default=OPENING_INSTANT, description="Current instant, ISO-8601 with offset.")
    sections: Dict[str, SectionReference] = Field(
        default_factory=_opening_sections, description="Read-only section catalogue."
    )
    assignments: Dict[str, Assignment] = Field(default_factory=_opening_assignments, description="Assignments by ref.")
    versions: Dict[str, AssignmentVersion] = Field(
        default_factory=_opening_versions, description="Assignment versions by version_label."
    )
    rubric_criteria: Dict[str, RubricCriterion] = Field(
        default_factory=_opening_criteria, description="Rubric criteria by criterion_ref."
    )
    attachments: Dict[str, AssignmentAttachment] = Field(
        default_factory=_opening_attachments, description="Attachment evidence by attachment_ref."
    )


DATABASE_SCHEMA = [
    SectionReference,
    SectionKey,
    RubricLevel,
    RubricCriterion,
    AssignmentAttachment,
    AssignmentVersion,
    Assignment,
    MainModel,
]


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------
class AssignmentBoard:
    """Tutor-side assignment publishing desk for Northbridge Evening School."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internals ---------------------------------------------------------
    def _now_local(self) -> str:
        try:
            parsed = datetime.fromisoformat(self.config.current_time)
        except (TypeError, ValueError):
            return self.config.current_time
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(_NY_TZ).isoformat()

    @staticmethod
    def _err(code: str, message: str, field: Optional[str] = None) -> dict:
        error = {"code": code, "message": message}
        if field:
            error["field"] = field
        return {"error": error}

    def _assignment(self, assignment_ref: str) -> Optional[Assignment]:
        return self.config.assignments.get(assignment_ref)

    def _versions_of(self, assignment_ref: str) -> List[AssignmentVersion]:
        rows = [v for v in self.config.versions.values() if v.assignment_ref == assignment_ref]
        rows.sort(key=lambda v: v.version_number)
        return rows

    def _version(self, assignment_ref: str, version_number: int) -> Optional[AssignmentVersion]:
        if not isinstance(version_number, int) or isinstance(version_number, bool):
            return None
        return self.config.versions.get(f"{assignment_ref}-v{version_number}")

    def _criteria_for(self, version_label: str) -> List[RubricCriterion]:
        rows = [c for c in self.config.rubric_criteria.values() if c.version_label == version_label]
        rows.sort(key=lambda c: (c.position, c.criterion_ref))
        return rows

    def _attachments_for(self, version_label: str) -> List[AssignmentAttachment]:
        rows = [a for a in self.config.attachments.values() if a.version_label == version_label]
        rows.sort(key=lambda a: a.attachment_ref)
        return rows

    def _rubric_total(self, version_label: str) -> Decimal:
        total = Decimal("0")
        for criterion in self._criteria_for(version_label):
            total += _dec_of(criterion.points) or Decimal("0")
        return total

    def _blockers(self, version: AssignmentVersion) -> List[str]:
        blockers: List[str] = []
        if not version.due_at:
            blockers.append("due_at not set")
        if version.max_points is None:
            blockers.append("max_points not set")
        else:
            points = _dec_of(version.max_points)
            if points is None or points <= 0:
                blockers.append("max_points must be positive")
        criteria = self._criteria_for(version.version_label)
        if not criteria:
            blockers.append("no rubric criteria")
        elif version.max_points is not None:
            total = self._rubric_total(version.version_label)
            points = _dec_of(version.max_points)
            if points is not None and total != points:
                blockers.append(
                    f"rubric total {total:.2f} does not equal max_points {points:.2f}"
                )
        if not any(a.role_code == "BRIEF" for a in self._attachments_for(version.version_label)):
            blockers.append("no BRIEF attachment")
        return blockers

    def _current_version(self, assignment: Assignment) -> Optional[AssignmentVersion]:
        number = assignment.current_published_version_number
        if number is None:
            return None
        candidate = self._version(assignment.assignment_ref, number)
        if candidate is None or candidate.status != "PUBLISHED":
            return None
        return candidate

    def _next_version_number(self, assignment: Assignment) -> int:
        numbers = [v.version_number for v in self._versions_of(assignment.assignment_ref)]
        numbers.append(assignment.latest_version_number or 0)
        return max(numbers) + 1

    def _next_attachment_ref(self, assignment_ref: str) -> str:
        prefix = f"ATT-{assignment_ref}-"
        used = set()
        for ref in self.config.attachments:
            if ref.startswith(prefix):
                suffix = ref[len(prefix):]
                if suffix.isdigit():
                    used.add(int(suffix))
        sequence = 1
        while sequence in used:
            sequence += 1
        return f"{prefix}{sequence:02d}"

    def _cleanup_version(self, version_label: str) -> None:
        for ref in [r for r, c in self.config.rubric_criteria.items() if c.version_label == version_label]:
            del self.config.rubric_criteria[ref]
        for ref in [r for r, a in self.config.attachments.items() if a.version_label == version_label]:
            del self.config.attachments[ref]
        self.config.versions.pop(version_label, None)

    def _recompute_latest(self, assignment: Assignment) -> None:
        numbers = [v.version_number for v in self._versions_of(assignment.assignment_ref)]
        assignment.latest_version_number = max(numbers) if numbers else 0

    def _replacement_label(self, assignment: Assignment, version: AssignmentVersion) -> Optional[str]:
        if version.superseded_by_version_number is not None:
            replacement = self._version(assignment.assignment_ref, version.superseded_by_version_number)
            if replacement is not None:
                return replacement.version_label
        current = self._current_version(assignment)
        if current is not None and current.version_number > version.version_number:
            return current.version_label
        return None

    def _standing(self, assignment: Assignment, version: AssignmentVersion) -> dict:
        current = self._current_version(assignment)
        is_citable = current is not None and current.version_number == version.version_number
        reason: Optional[str] = None
        if is_citable:
            reason = None
        elif version.status == "DRAFT":
            reason = "DRAFT"
        elif version.status == "WITHDRAWN":
            reason = "WITHDRAWN"
        elif version.status == "SUPERSEDED":
            reason = "SUPERSEDED"
        elif assignment.status == "DRAFT":
            reason = "ASSIGNMENT_DRAFT"
        else:
            reason = "NOT_CURRENT"
        return {
            "is_citable_basis": is_citable,
            "reason": reason,
            "replaced_by_version_label": self._replacement_label(assignment, version),
            "assignment_status": assignment.status,
        }

    # -- serializers -------------------------------------------------------
    def _criterion_out(self, criterion: RubricCriterion) -> dict:
        return {
            "criterion_ref": criterion.criterion_ref,
            "position": criterion.position,
            "description": criterion.description,
            "points": criterion.points,
            "levels": [
                {
                    "level_label": level.level_label,
                    "points": level.points,
                    "description": level.description,
                }
                for level in criterion.levels
            ],
        }

    def _attachment_out(self, attachment: AssignmentAttachment, with_registered_at: bool = False) -> dict:
        out = {
            "attachment_ref": attachment.attachment_ref,
            "role_code": attachment.role_code,
            "file_name": attachment.file_name,
            "content_type": attachment.content_type,
            "byte_size": attachment.byte_size,
            "sha256": attachment.sha256,
        }
        if with_registered_at:
            out["registered_at"] = attachment.registered_at
        return out

    def _version_out(self, version: AssignmentVersion, with_registered_at: bool = False) -> dict:
        return {
            "assignment_ref": version.assignment_ref,
            "version_number": version.version_number,
            "version_label": version.version_label,
            "status": version.status,
            "title": version.title,
            "instructions": version.instructions,
            "due_at": version.due_at,
            "due_time_zone": version.due_time_zone,
            "submission_window_open_at": version.submission_window_open_at,
            "submission_window_close_at": version.submission_window_close_at,
            "max_points": version.max_points,
            "grading_scheme": version.grading_scheme,
            "change_note": version.change_note,
            "published_at": version.published_at,
            "published_by": version.published_by,
            "supersedes_version_number": version.supersedes_version_number,
            "superseded_by_version_number": version.superseded_by_version_number,
            "withdrawn_at": version.withdrawn_at,
            "withdrawal_reason_code": version.withdrawal_reason_code,
            "withdrawal_note": version.withdrawal_note,
            "created_at": version.created_at,
            "updated_at": version.updated_at,
            "rubric_criteria": [self._criterion_out(c) for c in self._criteria_for(version.version_label)],
            "attachments": [
                self._attachment_out(a, with_registered_at)
                for a in self._attachments_for(version.version_label)
            ],
        }

    def _header_out(self, assignment: Assignment) -> dict:
        current = self._current_version(assignment)
        return {
            "assignment_ref": assignment.assignment_ref,
            "section": assignment.section.model_dump(),
            "title": assignment.title,
            "work_type": assignment.work_type,
            "publisher_staff_ref": assignment.publisher_staff_ref,
            "status": assignment.status,
            "current_published_version_number": assignment.current_published_version_number,
            "current_version_label": current.version_label if current else None,
            "open_draft_version_number": assignment.open_draft_version_number,
            "latest_version_number": assignment.latest_version_number,
            "created_at": assignment.created_at,
            "updated_at": assignment.updated_at,
        }

    def _draft_summary(self, version: AssignmentVersion) -> dict:
        return {
            "version_number": version.version_number,
            "version_label": version.version_label,
            "status": version.status,
            "change_note": version.change_note,
            "due_at": version.due_at,
            "max_points": version.max_points,
            "grading_scheme": version.grading_scheme,
            "attachment_count": len(self._attachments_for(version.version_label)),
            "rubric_criterion_count": len(self._criteria_for(version.version_label)),
            "publish_blockers": self._blockers(version),
        }

    def _draft_out(self, version: AssignmentVersion) -> dict:
        return {
            "assignment_ref": version.assignment_ref,
            "version_number": version.version_number,
            "version_label": version.version_label,
            "status": version.status,
            "title": version.title,
            "instructions": version.instructions,
            "due_at": version.due_at,
            "due_time_zone": version.due_time_zone,
            "submission_window_open_at": version.submission_window_open_at,
            "submission_window_close_at": version.submission_window_close_at,
            "max_points": version.max_points,
            "grading_scheme": version.grading_scheme,
            "change_note": version.change_note,
            "supersedes_version_number": version.supersedes_version_number,
            "created_at": version.created_at,
            "updated_at": version.updated_at,
            "rubric_criteria": [self._criterion_out(c) for c in self._criteria_for(version.version_label)],
            "attachments": [
                self._attachment_out(a)
                for a in self._attachments_for(version.version_label)
            ],
            "publish_blockers": self._blockers(version),
        }

    # -- reference read ----------------------------------------------------
    @tool
    def get_reference_data(self) -> dict:
        """Return the closed code sets, section catalogue, time-zone convention and current local clock.

        Read-only. Use it to choose a legal course/section pair, work type, grading scheme,
        attachment role or withdrawal reason before any write, and to read the current instant
        in the school time zone.

        Returns:
            dict: time_zone, current_time_local, section_catalog, codes for every closed set,
            the defaults applied when a write omits work_type or grading_scheme, and
            defaults.due_time_zone.
        """
        return {
            "time_zone": SCHOOL_TIME_ZONE,
            "current_time_local": self._now_local(),
            "section_catalog": [s.model_dump() for s in self.config.sections.values()],
            "codes": {
                "assignment_status": list(ASSIGNMENT_STATUSES),
                "version_status": list(VERSION_STATUSES),
                "work_type": list(WORK_TYPES),
                "grading_scheme": list(GRADING_SCHEMES),
                "attachment_role": list(ATTACHMENT_ROLES),
                "withdrawal_reason": list(WITHDRAWAL_REASONS),
            },
            "defaults": {
                "work_type": "ASSIGNMENT",
                "grading_scheme": "PASS_FAIL_INCOMPLETE",
                "due_time_zone": SCHOOL_TIME_ZONE,
            },
        }

    # -- create ------------------------------------------------------------
    @tool
    def create_assignment(
        self,
        assignment_ref: str,
        course_code: str,
        section_code: str,
        title: str,
        work_type: Optional[str] = None,
    ) -> dict:
        """Open a new assignment identity in DRAFT with version 1 already editable.

        Validates the course/section pair against the section catalogue and that
        assignment_ref is unused school-wide. Nothing downstream can read the draft until
        publish_version succeeds.

        Args:
            assignment_ref: Stable identity the ecosystem cites, e.g. "A3"; unique school-wide.
            course_code: Course code from the section catalogue, e.g. "DATA-110-EN".
            section_code: Section code within that course, e.g. "01".
            title: Assignment title, also copied onto version 1.
            work_type: ASSIGNMENT (default), SHORT_ANSWER_QUESTION or MULTIPLE_CHOICE_QUESTION.

        Returns:
            dict: the assignment header plus draft_version with version_label, change_note and
            publish_blockers; refusals return an error envelope and change nothing.
        """
        if not isinstance(assignment_ref, str) or not assignment_ref.strip():
            return self._err("INVALID_ASSIGNMENT_REF", "assignment_ref must be a non-empty string.", "assignment_ref")
        if not isinstance(course_code, str) or not isinstance(section_code, str):
            return self._err("INVALID_SECTION", "course_code and section_code must be strings.", "course_code")
        key = _section_key(course_code, section_code)
        if key not in self.config.sections:
            return self._err(
                "SECTION_NOT_FOUND",
                f'No section "{key}" in the catalogue; supply a course_code/section_code pair from get_reference_data.',
                "section_code",
            )
        if not isinstance(title, str) or not title.strip():
            return self._err("INVALID_TITLE", "title must be a non-empty string.", "title")
        resolved_work_type = "ASSIGNMENT" if work_type is None else work_type
        if not isinstance(resolved_work_type, str) or resolved_work_type not in WORK_TYPES:
            return self._err(
                "INVALID_WORK_TYPE",
                "work_type must be ASSIGNMENT, SHORT_ANSWER_QUESTION or MULTIPLE_CHOICE_QUESTION.",
                "work_type",
            )
        if assignment_ref in self.config.assignments:
            return self._err(
                "DUPLICATE_ASSIGNMENT_REF",
                f'assignment_ref "{assignment_ref}" is already used by another assignment.',
                "assignment_ref",
            )

        now = self._now_local()
        assignment = Assignment(
            assignment_ref=assignment_ref,
            section=SectionKey(course_code=course_code, section_code=section_code),
            title=title,
            work_type=resolved_work_type,
            publisher_staff_ref=PUBLISHER_STAFF_REF,
            status="DRAFT",
            current_published_version_number=None,
            open_draft_version_number=1,
            latest_version_number=1,
            created_at=now,
            updated_at=now,
        )
        version = AssignmentVersion(
            assignment_ref=assignment_ref,
            version_number=1,
            version_label=f"{assignment_ref}-v1",
            status="DRAFT",
            title=title,
            instructions=None,
            due_at=None,
            due_time_zone=SCHOOL_TIME_ZONE,
            submission_window_open_at=None,
            submission_window_close_at=None,
            max_points=None,
            grading_scheme="PASS_FAIL_INCOMPLETE",
            change_note="Initial draft",
            published_at=None,
            published_by=None,
            supersedes_version_number=None,
            superseded_by_version_number=None,
            withdrawn_at=None,
            withdrawal_reason_code=None,
            withdrawal_note=None,
            created_at=now,
            updated_at=now,
        )

        candidate = self.config.model_copy(deep=True)
        candidate.assignments[assignment_ref] = assignment
        candidate.versions[version.version_label] = version
        self.config = MainModel(**candidate.model_dump())

        header = self._header_out(self.config.assignments[assignment_ref])
        header.pop("current_version_label", None)
        header["draft_version"] = self._draft_summary(self.config.versions[version.version_label])
        return header

    # -- draft editing -----------------------------------------------------
    def _open_draft(self, assignment_ref: str, version_number: int):
        """Return (assignment, version) when version_number is the open draft, else an error dict."""
        assignment = self._assignment(assignment_ref) if isinstance(assignment_ref, str) else None
        if assignment is None:
            return None, None, self._err(
                "ASSIGNMENT_NOT_FOUND", f'No assignment with ref "{assignment_ref}".', "assignment_ref"
            )
        if not isinstance(version_number, int) or isinstance(version_number, bool):
            return None, None, self._err(
                "INVALID_VERSION_NUMBER", "version_number must be an integer.", "version_number"
            )
        version = self._version(assignment_ref, version_number)
        if version is None:
            return None, None, self._err(
                "VERSION_NOT_FOUND",
                f'{assignment_ref} has no version {version_number}.',
                "version_number",
            )
        if assignment.status == "CLOSED":
            return None, None, self._err(
                "ASSIGNMENT_CLOSED",
                f"{assignment_ref} is CLOSED; reopen it with status PUBLISHED before editing drafts.",
                "assignment_ref",
            )
        if version.status != "DRAFT" or assignment.open_draft_version_number != version.version_number:
            return None, None, self._err(
                "VERSION_NOT_DRAFT",
                f"{version.version_label} is {version.status}; published versions are frozen — open a revision instead.",
                "version_number",
            )
        return assignment, version, None

    @tool
    def update_draft_version(
        self,
        assignment_ref: str,
        version_number: int,
        title: Optional[str] = None,
        instructions: Optional[str] = None,
        due_at: Optional[str] = None,
        submission_window_open_at: Optional[str] = _KEEP,
        submission_window_close_at: Optional[str] = _KEEP,
        max_points: Optional[float] = None,
        grading_scheme: Optional[str] = None,
        change_note: Optional[str] = None,
    ) -> dict:
        """Edit the one open DRAFT version of an assignment before it is frozen as a marking basis.

        Only the open draft of a non-CLOSED assignment may be edited; only supplied fields are
        applied. due_at is the assignment's own base deadline, never an extension or a
        per-learner date. Omitting a window bound keeps its current value; passing null clears it.

        Args:
            assignment_ref: Assignment identity, e.g. "A3".
            version_number: The open draft version number, as returned by get_assignment.
            title: New version title; must be non-empty.
            instructions: Brief text for learners; null clears it.
            due_at: Base deadline as an offset-bearing instant, e.g. "2026-07-24T23:59:00-04:00".
            submission_window_open_at: Offset-bearing window open instant; null clears it.
            submission_window_close_at: Offset-bearing window close instant; null clears it.
            max_points: Positive maximum score with at most 2 decimal places.
            grading_scheme: PASS_FAIL_INCOMPLETE or POINTS.
            change_note: Why this version exists; retained and readable once published.

        Returns:
            dict: the draft version with rubric_criteria, attachments and publish_blockers so
            readiness is answerable before publish_version; refusals return an error envelope.
        """
        assignment, version, failure = self._open_draft(assignment_ref, version_number)
        if failure is not None:
            return failure

        working = version.model_copy(deep=True)
        touched = False
        if title is not None:
            if not isinstance(title, str) or not title.strip():
                return self._err("INVALID_TITLE", "title must be a non-empty string.", "title")
            working.title = title
            touched = True
        if instructions is not None:
            if not isinstance(instructions, str):
                return self._err("INVALID_INSTRUCTIONS", "instructions must be a string or null.", "instructions")
            working.instructions = instructions
            touched = True
        if due_at is not None:
            if _parse_instant_text(due_at) is None:
                return self._err(
                    "INVALID_DUE_AT",
                    "due_at must be an ISO-8601 instant carrying an explicit UTC offset, e.g. 2026-07-24T23:59:00-04:00.",
                    "due_at",
                )
            working.due_at = due_at.strip()
            touched = True
        if submission_window_open_at is not _KEEP:
            if submission_window_open_at is None:
                working.submission_window_open_at = None
            elif _parse_instant_text(submission_window_open_at) is None:
                return self._err(
                    "INVALID_WINDOW_OPEN_AT",
                    "submission_window_open_at must be an offset-bearing instant or null.",
                    "submission_window_open_at",
                )
            else:
                working.submission_window_open_at = submission_window_open_at.strip()
            touched = True
        if submission_window_close_at is not _KEEP:
            if submission_window_close_at is None:
                working.submission_window_close_at = None
            elif _parse_instant_text(submission_window_close_at) is None:
                return self._err(
                    "INVALID_WINDOW_CLOSE_AT",
                    "submission_window_close_at must be an offset-bearing instant or null.",
                    "submission_window_close_at",
                )
            else:
                working.submission_window_close_at = submission_window_close_at.strip()
            touched = True
        if max_points is not None:
            points = _dec_of(max_points)
            if points is None or points <= 0:
                return self._err("INVALID_MAX_POINTS", "max_points must be a positive number.", "max_points")
            if not _at_most_two_dp(points):
                return self._err(
                    "INVALID_MAX_POINTS", "max_points must have at most 2 decimal places.", "max_points"
                )
            working.max_points = float(points)
            touched = True
        if grading_scheme is not None:
            if not isinstance(grading_scheme, str) or grading_scheme not in GRADING_SCHEMES:
                return self._err(
                    "INVALID_GRADING_SCHEME",
                    "grading_scheme must be PASS_FAIL_INCOMPLETE or POINTS.",
                    "grading_scheme",
                )
            working.grading_scheme = grading_scheme
            touched = True
        if change_note is not None:
            if not isinstance(change_note, str):
                return self._err("INVALID_CHANGE_NOTE", "change_note must be a string or null.", "change_note")
            working.change_note = change_note
            touched = True

        if not touched:
            return self._err(
                "NO_EDITABLE_FIELD",
                "Supply at least one of title, instructions, due_at, submission_window_open_at, "
                "submission_window_close_at, max_points, grading_scheme or change_note.",
                "assignment_ref",
            )

        due = _parse_instant_text(working.due_at) if working.due_at else None
        opened = (
            _parse_instant_text(working.submission_window_open_at)
            if working.submission_window_open_at
            else None
        )
        closed = (
            _parse_instant_text(working.submission_window_close_at)
            if working.submission_window_close_at
            else None
        )
        if opened is not None and closed is not None and opened > closed:
            return self._err(
                "INVALID_SUBMISSION_WINDOW",
                "submission_window_open_at must not be later than submission_window_close_at.",
                "submission_window_open_at",
            )
        if opened is not None and due is not None and opened > due:
            return self._err(
                "INVALID_SUBMISSION_WINDOW",
                "submission_window_open_at must not be later than due_at.",
                "submission_window_open_at",
            )
        if closed is not None and due is not None and closed < due:
            return self._err(
                "INVALID_SUBMISSION_WINDOW",
                "submission_window_close_at must not be earlier than due_at.",
                "submission_window_close_at",
            )

        now = self._now_local()
        working.updated_at = now
        self.config.versions[working.version_label] = working
        stored_assignment = self.config.assignments[working.assignment_ref]
        stored_assignment.title = working.title
        stored_assignment.updated_at = now
        self.config = MainModel(**self.config.model_dump())
        return self._draft_out(self.config.versions[working.version_label])

    @tool
    def set_rubric_criteria(
        self,
        assignment_ref: str,
        version_number: int,
        criteria: List[CriterionInput],
    ) -> dict:
        """Replace the whole rubric of the open DRAFT version with an ordered criteria list.

        max_points must already be set on the draft. Each criterion is
        {criterion_ref (optional), description, points, levels (optional list of
        {level_label, points, description})}. The unrounded sum of criterion points must equal
        max_points exactly, and no level may exceed its criterion's points.

        Args:
            assignment_ref: Assignment identity, e.g. "A3".
            version_number: The open draft version number.
            criteria: Full ordered criteria list replacing any existing criteria on this draft.

        Returns:
            dict: rubric_criteria with rubric_total, rubric_total vs max_points and the
            recalculated publish_blockers; refusals return an error envelope and change nothing.
        """
        assignment, version, failure = self._open_draft(assignment_ref, version_number)
        if failure is not None:
            return failure
        if version.max_points is None:
            return self._err(
                "MAX_POINTS_NOT_SET",
                f"{version.version_label} has no max_points; set it with update_draft_version first.",
                "criteria",
            )
        if not isinstance(criteria, list) or not criteria:
            return self._err("INVALID_CRITERIA", "criteria must be a non-empty list.", "criteria")

        prepared: List[dict] = []
        seen_refs = set()
        total = Decimal("0")
        for index, raw in enumerate(criteria, start=1):
            if not isinstance(raw, dict):
                return self._err(
                    "INVALID_CRITERION", f"criterion {index} must be an object.", "criteria"
                )
            description = raw.get("description")
            if not isinstance(description, str) or not description.strip():
                return self._err(
                    "INVALID_CRITERION",
                    f"criterion {index} field \"description\" must be a non-empty string.",
                    "criteria",
                )
            points = _dec_of(raw.get("points"))
            if points is None or points < 0:
                return self._err(
                    "INVALID_CRITERION",
                    f"criterion {index} field \"points\" must be a number >= 0.",
                    "criteria",
                )
            if not _at_most_two_dp(points):
                return self._err(
                    "INVALID_CRITERION",
                    f"criterion {index} field \"points\" must have at most 2 decimal places.",
                    "criteria",
                )
            raw_levels = raw.get("levels")
            if raw_levels is None:
                raw_levels = []
            if not isinstance(raw_levels, list):
                return self._err(
                    "INVALID_CRITERION",
                    f"criterion {index} field \"levels\" must be a list.",
                    "criteria",
                )
            levels: List[dict] = []
            for lindex, level in enumerate(raw_levels, start=1):
                if not isinstance(level, dict):
                    return self._err(
                        "INVALID_LEVEL",
                        f"criterion {index} level {lindex} must be an object.",
                        "criteria",
                    )
                label = level.get("level_label")
                if not isinstance(label, str) or not label.strip():
                    return self._err(
                        "INVALID_LEVEL",
                        f"criterion {index} level {lindex} field \"level_label\" must be a non-empty string.",
                        "criteria",
                    )
                lpoints = _dec_of(level.get("points"))
                if lpoints is None or lpoints < 0:
                    return self._err(
                        "INVALID_LEVEL",
                        f"criterion {index} level {lindex} field \"points\" must be a number >= 0.",
                        "criteria",
                    )
                if not _at_most_two_dp(lpoints):
                    return self._err(
                        "INVALID_LEVEL",
                        f"criterion {index} level {lindex} field \"points\" must have at most 2 decimal places.",
                        "criteria",
                    )
                if lpoints > points:
                    return self._err(
                        "LEVEL_POINTS_EXCEED_CRITERION",
                        f"criterion {index} level \"{label}\" points {lpoints} exceed the criterion points {points}.",
                        "criteria",
                    )
                ldesc = level.get("description")
                if ldesc is not None and not isinstance(ldesc, str):
                    return self._err(
                        "INVALID_LEVEL",
                        f"criterion {index} level {lindex} field \"description\" must be a string or null.",
                        "criteria",
                    )
                levels.append(
                    {"level_label": label, "points": float(lpoints), "description": ldesc}
                )
            ref = raw.get("criterion_ref")
            if ref is None:
                ref = f"{version.version_label}-c{index}"
            if not isinstance(ref, str) or not ref.strip():
                return self._err(
                    "INVALID_CRITERION",
                    f"criterion {index} field \"criterion_ref\" must be a non-empty string.",
                    "criteria",
                )
            if ref in seen_refs:
                return self._err(
                    "DUPLICATE_CRITERION_REF",
                    f"criterion_ref \"{ref}\" is supplied more than once.",
                    "criteria",
                )
            seen_refs.add(ref)
            total += points
            prepared.append(
                {
                    "criterion_ref": ref,
                    "position": index,
                    "description": description,
                    "points": float(points),
                    "levels": levels,
                }
            )

        max_points = _dec_of(version.max_points) or Decimal("0")
        if total != max_points:
            return self._err(
                "RUBRIC_TOTAL_MISMATCH",
                f"Rubric criteria total {total:.2f} does not equal max_points {max_points:.2f}.",
                "criteria",
            )

        for ref in [r for r, c in self.config.rubric_criteria.items() if c.version_label == version.version_label]:
            del self.config.rubric_criteria[ref]
        for row in prepared:
            self.config.rubric_criteria[row["criterion_ref"]] = RubricCriterion(
                criterion_ref=row["criterion_ref"],
                assignment_ref=version.assignment_ref,
                version_number=version.version_number,
                version_label=version.version_label,
                position=row["position"],
                description=row["description"],
                points=row["points"],
                levels=[RubricLevel(**level) for level in row["levels"]],
            )
        now = self._now_local()
        version.updated_at = now
        assignment.updated_at = now
        self.config = MainModel(**self.config.model_dump())

        stored = self.config.versions[version.version_label]
        rubric_total = self._rubric_total(stored.version_label)
        return {
            "assignment_ref": stored.assignment_ref,
            "version_number": stored.version_number,
            "version_label": stored.version_label,
            "max_points": stored.max_points,
            "rubric_total": float(rubric_total),
            "rubric_criteria": [self._criterion_out(c) for c in self._criteria_for(stored.version_label)],
            "updated_at": stored.updated_at,
            "publish_blockers": self._blockers(stored),
        }

    @tool
    def attach_file(
        self,
        assignment_ref: str,
        version_number: int,
        role_code: str,
        file_name: str,
        content_type: str,
        byte_size: int,
        sha256: str,
    ) -> dict:
        """Register a declared file against the open DRAFT version and return its attachment_ref.

        Bytes are never uploaded: the tutor declares the file facts. At least one BRIEF
        attachment is required before the version can publish. A published version's
        attachments are frozen, so a wrong file is corrected by a new version.

        Args:
            assignment_ref: Assignment identity, e.g. "A3".
            version_number: The open draft version number.
            role_code: BRIEF, RUBRIC_SHEET, DATASET, TEMPLATE or OTHER.
            file_name: Declared file name, e.g. "a3_brief.pdf"; unique within the version.
            content_type: Declared MIME type, e.g. "application/pdf".
            byte_size: Declared size in bytes; a non-negative integer.
            sha256: Declared SHA-256 digest, exactly 64 lowercase hexadecimal characters.

        Returns:
            dict: the attachment record with registered_at plus the recalculated
            publish_blockers; refusals return an error envelope and change nothing.
        """
        assignment, version, failure = self._open_draft(assignment_ref, version_number)
        if failure is not None:
            return failure
        if not isinstance(role_code, str) or role_code not in ATTACHMENT_ROLES:
            return self._err(
                "INVALID_ROLE_CODE",
                "role_code must be BRIEF, RUBRIC_SHEET, DATASET, TEMPLATE or OTHER.",
                "role_code",
            )
        if not isinstance(file_name, str) or not file_name.strip():
            return self._err("INVALID_FILE_NAME", "file_name must be a non-empty string.", "file_name")
        existing = {a.file_name for a in self._attachments_for(version.version_label)}
        if file_name in existing:
            return self._err(
                "DUPLICATE_FILE_NAME",
                f'file_name "{file_name}" is already attached to {version.version_label}; '
                f"accepted: a name not already used on this version.",
                "file_name",
            )
        if not isinstance(content_type, str) or not content_type.strip():
            return self._err(
                "INVALID_CONTENT_TYPE", "content_type must be a non-empty string.", "content_type"
            )
        if not isinstance(byte_size, int) or isinstance(byte_size, bool) or byte_size < 0:
            return self._err(
                "INVALID_BYTE_SIZE", "byte_size must be a non-negative integer.", "byte_size"
            )
        if not _is_hex64(sha256, lowercase_only=True):
            return self._err(
                "INVALID_SHA256",
                "sha256 must be exactly 64 lowercase hexadecimal characters.",
                "sha256",
            )

        now = self._now_local()
        attachment = AssignmentAttachment(
            attachment_ref=self._next_attachment_ref(assignment.assignment_ref),
            assignment_ref=assignment.assignment_ref,
            version_number=version.version_number,
            version_label=version.version_label,
            role_code=role_code,
            file_name=file_name,
            content_type=content_type,
            byte_size=byte_size,
            sha256=sha256,
            registered_at=now,
        )
        self.config.attachments[attachment.attachment_ref] = attachment
        version.updated_at = now
        assignment.updated_at = now
        self.config = MainModel(**self.config.model_dump())

        stored_version = self.config.versions[version.version_label]
        out = self._attachment_out(self.config.attachments[attachment.attachment_ref], True)
        out["publish_blockers"] = self._blockers(stored_version)
        return out

    @tool
    def remove_draft_attachment(self, attachment_ref: str) -> dict:
        """Delete a wrongly attached file from an open DRAFT version before it is frozen.

        Only attachments of the open draft can be removed; a file bound to a PUBLISHED,
        SUPERSEDED or WITHDRAWN version is frozen and must be corrected by a new version.

        Args:
            attachment_ref: Attachment identifier from attach_file or get_assignment_version,
                e.g. "ATT-A3-03".

        Returns:
            dict: removed_attachment_ref, the remaining attachments of the version and the
            recalculated publish_blockers; refusals return an error envelope.
        """
        if not isinstance(attachment_ref, str) or attachment_ref not in self.config.attachments:
            return self._err(
                "ATTACHMENT_NOT_FOUND",
                f'No attachment with ref "{attachment_ref}".',
                "attachment_ref",
            )
        attachment = self.config.attachments[attachment_ref]
        version = self.config.versions.get(attachment.version_label)
        assignment = self._assignment(attachment.assignment_ref)
        if version is None or assignment is None:
            return self._err(
                "ATTACHMENT_NOT_FOUND",
                f'attachment "{attachment_ref}" has no owning version.',
                "attachment_ref",
            )
        if version.status != "DRAFT":
            return self._err(
                "ATTACHMENT_FROZEN",
                f"{attachment_ref} belongs to {version.status.lower()} version {version.version_label} "
                f"and cannot be removed; publish a new version instead.",
                "attachment_ref",
            )
        if assignment.status == "CLOSED":
            return self._err(
                "ASSIGNMENT_CLOSED",
                f"{assignment.assignment_ref} is CLOSED; reopen it with status PUBLISHED before editing drafts.",
                "attachment_ref",
            )

        del self.config.attachments[attachment_ref]
        now = self._now_local()
        version.updated_at = now
        assignment.updated_at = now
        self.config = MainModel(**self.config.model_dump())

        stored = self.config.versions[version.version_label]
        return {
            "removed_attachment_ref": attachment_ref,
            "assignment_ref": stored.assignment_ref,
            "version_number": stored.version_number,
            "attachments": [self._attachment_out(a) for a in self._attachments_for(stored.version_label)],
            "publish_blockers": self._blockers(stored),
        }

    @tool
    def verify_attachment_checksum(self, attachment_ref: str, sha256: str) -> dict:
        """Compare a recomputed SHA-256 digest with the digest stored for an attachment.

        Read-only proof that the file a reader holds is the one registered for that version.
        A mismatch is a successful call reporting matched false; nothing is recorded.

        Args:
            attachment_ref: Attachment identifier, e.g. "ATT-A3-01".
            sha256: Digest the caller recomputed over the file it holds, 64 hex characters.

        Returns:
            dict: attachment_ref, version_label, file_name, stored_sha256, provided_sha256 and
            matched; an unknown attachment or malformed digest returns an error envelope.
        """
        if not isinstance(attachment_ref, str) or attachment_ref not in self.config.attachments:
            return self._err(
                "ATTACHMENT_NOT_FOUND",
                f'No attachment with ref "{attachment_ref}".',
                "attachment_ref",
            )
        if not _is_hex64(sha256, lowercase_only=False):
            return self._err(
                "INVALID_SHA256",
                "sha256 must be exactly 64 hexadecimal characters.",
                "sha256",
            )
        attachment = self.config.attachments[attachment_ref]
        provided = sha256.lower()
        return {
            "attachment_ref": attachment.attachment_ref,
            "assignment_ref": attachment.assignment_ref,
            "version_number": attachment.version_number,
            "version_label": attachment.version_label,
            "file_name": attachment.file_name,
            "stored_sha256": attachment.sha256,
            "provided_sha256": provided,
            "matched": provided == attachment.sha256,
        }

    @tool
    def publish_version(self, assignment_ref: str, version_number: int) -> dict:
        """Freeze the open DRAFT as the citable marking basis, superseding the previous version.

        Readiness is checked against the complete draft — due_at set, at least one BRIEF
        attachment, at least one rubric criterion whose total equals max_points, and positive
        max_points. published_at is stamped from the current instant, never supplied by the
        caller. All content fields are immutable afterwards.

        Args:
            assignment_ref: Assignment identity, e.g. "A3".
            version_number: The open draft version number to freeze.

        Returns:
            dict: the published version in full, superseded_version_number (null on a first
            publish) and the assignment header; refusals list every remaining blocker.
        """
        assignment, version, failure = self._open_draft(assignment_ref, version_number)
        if failure is not None:
            return failure
        blockers = self._blockers(version)
        if blockers:
            return self._err(
                "DRAFT_NOT_READY",
                f"{version.version_label} cannot be published: " + "; ".join(blockers) + ".",
                "version_number",
            )

        now = self._now_local()
        previous = self._current_version(assignment)
        previous_number: Optional[int] = None
        if previous is not None and previous.version_number != version.version_number:
            previous_number = previous.version_number
            previous.status = "SUPERSEDED"
            previous.superseded_by_version_number = version.version_number
            previous.updated_at = now
        version.status = "PUBLISHED"
        version.published_at = now
        version.published_by = PUBLISHER_STAFF_REF
        version.supersedes_version_number = previous_number
        version.updated_at = now
        assignment.current_published_version_number = version.version_number
        assignment.open_draft_version_number = None
        assignment.status = "PUBLISHED"
        assignment.title = version.title
        assignment.updated_at = now
        self.config = MainModel(**self.config.model_dump())

        stored = self.config.versions[version.version_label]
        out = self._version_out(stored)
        out["superseded_version_number"] = previous_number
        header = self._header_out(self.config.assignments[assignment.assignment_ref])
        out["assignment"] = {
            "assignment_ref": header["assignment_ref"],
            "status": header["status"],
            "current_published_version_number": header["current_published_version_number"],
            "open_draft_version_number": header["open_draft_version_number"],
            "latest_version_number": header["latest_version_number"],
            "updated_at": header["updated_at"],
        }
        return out

    @tool
    def open_revision(
        self,
        assignment_ref: str,
        copy_from_version_number: Optional[int] = None,
        change_note: Optional[str] = None,
    ) -> dict:
        """Open the next numbered DRAFT as a copy of an earlier version, leaving the live basis intact.

        The only way to correct a published title, instructions, due_at, window, max_points,
        grading scheme, rubric or attachment set: the source version stays citable until the
        new draft publishes. Rubric criteria and attachments are copied as fresh records with
        new refs and the same declared file facts and digests. When the assignment has no live
        version at all (its only draft was discarded), a fresh version 1 draft is opened instead,
        so the released number is reused and the identity stays workable.

        Args:
            assignment_ref: Assignment identity, e.g. "A3".
            copy_from_version_number: Published, superseded or withdrawn version to copy; defaults
                to the current published version, else the highest such version.
            change_note: Why the revision exists; retained on the published version.

        Returns:
            dict: the new draft with rubric_criteria, attachments and publish_blockers, plus
            copied_from_version_label and the assignment header; refusals change nothing.
        """
        assignment = self._assignment(assignment_ref) if isinstance(assignment_ref, str) else None
        if assignment is None:
            return self._err(
                "ASSIGNMENT_NOT_FOUND", f'No assignment with ref "{assignment_ref}".', "assignment_ref"
            )
        if assignment.status == "CLOSED":
            return self._err(
                "ASSIGNMENT_CLOSED",
                f"{assignment_ref} is CLOSED; reopen it with status PUBLISHED before opening a revision.",
                "assignment_ref",
            )
        open_number = assignment.open_draft_version_number
        if open_number is not None:
            open_version = self._version(assignment.assignment_ref, open_number)
            if open_version is not None:
                return self._err(
                    "DRAFT_ALREADY_OPEN",
                    f"{open_version.version_label} is already an open draft; edit, discard or publish it first.",
                    "assignment_ref",
                )
        if change_note is not None and not isinstance(change_note, str):
            return self._err("INVALID_CHANGE_NOTE", "change_note must be a string or null.", "change_note")

        copyable = [v for v in self._versions_of(assignment.assignment_ref) if v.status in ("PUBLISHED", "SUPERSEDED", "WITHDRAWN")]
        source: Optional[AssignmentVersion] = None
        fresh = False
        if copy_from_version_number is None:
            current = self._current_version(assignment)
            if current is not None:
                source = current
            elif copyable:
                source = copyable[-1]
            elif not self._versions_of(assignment.assignment_ref):
                # Every version so far was discarded: reopen the released number as a fresh
                # version 1 draft rather than leaving the assignment identity permanently dead.
                fresh = True
        else:
            if not isinstance(copy_from_version_number, int) or isinstance(copy_from_version_number, bool):
                return self._err(
                    "INVALID_VERSION_NUMBER", "copy_from_version_number must be an integer.", "copy_from_version_number"
                )
            candidate = self._version(assignment.assignment_ref, copy_from_version_number)
            if candidate is None or candidate.status not in ("PUBLISHED", "SUPERSEDED", "WITHDRAWN"):
                return self._err(
                    "SOURCE_VERSION_NOT_COPYABLE",
                    f"{assignment_ref} has no published, superseded or withdrawn version "
                    f"{copy_from_version_number} to copy.",
                    "copy_from_version_number",
                )
            source = candidate
        if source is None and not fresh:
            return self._err(
                "NO_SOURCE_VERSION",
                f"{assignment_ref} has no published, superseded or withdrawn version to copy; "
                f"use create_assignment for a first version.",
                "copy_from_version_number",
            )

        now = self._now_local()
        number = self._next_version_number(assignment)
        label = f"{assignment.assignment_ref}-v{number}"
        if source is None:
            new_version = AssignmentVersion(
                assignment_ref=assignment.assignment_ref,
                version_number=number,
                version_label=label,
                status="DRAFT",
                title=assignment.title,
                instructions=None,
                due_at=None,
                due_time_zone=SCHOOL_TIME_ZONE,
                submission_window_open_at=None,
                submission_window_close_at=None,
                max_points=None,
                grading_scheme="PASS_FAIL_INCOMPLETE",
                change_note=change_note if change_note is not None else "Initial draft",
                published_at=None,
                published_by=None,
                supersedes_version_number=None,
                superseded_by_version_number=None,
                withdrawn_at=None,
                withdrawal_reason_code=None,
                withdrawal_note=None,
                created_at=now,
                updated_at=now,
            )
        else:
            new_version = AssignmentVersion(
                assignment_ref=assignment.assignment_ref,
                version_number=number,
                version_label=label,
                status="DRAFT",
                title=source.title,
                instructions=source.instructions,
                due_at=source.due_at,
                due_time_zone=source.due_time_zone,
                submission_window_open_at=source.submission_window_open_at,
                submission_window_close_at=source.submission_window_close_at,
                max_points=source.max_points,
                grading_scheme=source.grading_scheme,
                change_note=change_note if change_note is not None else source.change_note,
                published_at=None,
                published_by=None,
                supersedes_version_number=source.version_number,
                superseded_by_version_number=None,
                withdrawn_at=None,
                withdrawal_reason_code=None,
                withdrawal_note=None,
                created_at=now,
                updated_at=now,
            )

        new_criteria = []
        for criterion in (self._criteria_for(source.version_label) if source is not None else []):
            new_criteria.append(
                RubricCriterion(
                    criterion_ref=f"{label}-c{criterion.position}",
                    assignment_ref=assignment.assignment_ref,
                    version_number=number,
                    version_label=label,
                    position=criterion.position,
                    description=criterion.description,
                    points=criterion.points,
                    levels=[
                        RubricLevel(
                            level_label=level.level_label,
                            points=level.points,
                            description=level.description,
                        )
                        for level in criterion.levels
                    ],
                )
            )

        candidate_config = self.config.model_copy(deep=True)
        candidate_config.versions[label] = new_version
        for criterion in new_criteria:
            candidate_config.rubric_criteria[criterion.criterion_ref] = criterion
        for attachment in (self._attachments_for(source.version_label) if source is not None else []):
            ref = self._next_attachment_ref(assignment.assignment_ref)
            while ref in candidate_config.attachments:
                prefix = f"ATT-{assignment.assignment_ref}-"
                ref = f"{prefix}{int(ref[len(prefix):]) + 1:02d}"
            candidate_config.attachments[ref] = AssignmentAttachment(
                attachment_ref=ref,
                assignment_ref=assignment.assignment_ref,
                version_number=number,
                version_label=label,
                role_code=attachment.role_code,
                file_name=attachment.file_name,
                content_type=attachment.content_type,
                byte_size=attachment.byte_size,
                sha256=attachment.sha256,
                registered_at=now,
            )
        candidate_config.assignments[assignment.assignment_ref].open_draft_version_number = number
        candidate_config.assignments[assignment.assignment_ref].latest_version_number = number
        candidate_config.assignments[assignment.assignment_ref].updated_at = now
        self.config = MainModel(**candidate_config.model_dump())

        stored = self.config.versions[label]
        out = self._draft_out(stored)
        out["copied_from_version_label"] = source.version_label if source is not None else None
        header = self._header_out(self.config.assignments[assignment.assignment_ref])
        out["assignment"] = {
            "assignment_ref": header["assignment_ref"],
            "status": header["status"],
            "current_published_version_number": header["current_published_version_number"],
            "open_draft_version_number": header["open_draft_version_number"],
            "latest_version_number": header["latest_version_number"],
            "updated_at": header["updated_at"],
        }
        return out

    @tool
    def withdraw_version(
        self,
        assignment_ref: str,
        version_number: int,
        withdrawal_reason_code: str,
        withdrawal_note: Optional[str] = None,
    ) -> dict:
        """Retire a PUBLISHED version with a coded reason so it stops being a citable marking basis.

        The withdrawn record, its rubric and attachments stay readable. No earlier version is
        restored: the assignment is left DRAFT with no citable basis until open_revision and a
        fresh publish_version repair it. A CLOSED assignment must be reopened first.

        Args:
            assignment_ref: Assignment identity, e.g. "A3".
            version_number: The PUBLISHED version number to withdraw.
            withdrawal_reason_code: WRONG_ATTACHMENT, WRONG_RUBRIC, WRONG_DUE_DATE,
                WRONG_INSTRUCTIONS, DUPLICATE_VERSION or ASSIGNMENT_CANCELLED.
            withdrawal_note: Optional free text explaining the withdrawal.

        Returns:
            dict: the withdrawn version record and the assignment header; refusals change nothing.
        """
        assignment = self._assignment(assignment_ref) if isinstance(assignment_ref, str) else None
        if assignment is None:
            return self._err(
                "ASSIGNMENT_NOT_FOUND", f'No assignment with ref "{assignment_ref}".', "assignment_ref"
            )
        if assignment.status == "CLOSED":
            return self._err(
                "ASSIGNMENT_CLOSED",
                f"{assignment_ref} is CLOSED; reopen it with status PUBLISHED before withdrawing a version.",
                "assignment_ref",
            )
        if not isinstance(version_number, int) or isinstance(version_number, bool):
            return self._err(
                "INVALID_VERSION_NUMBER", "version_number must be an integer.", "version_number"
            )
        version = self._version(assignment.assignment_ref, version_number)
        if version is None:
            return self._err(
                "VERSION_NOT_FOUND", f"{assignment_ref} has no version {version_number}.", "version_number"
            )
        if version.status != "PUBLISHED":
            return self._err(
                "VERSION_NOT_PUBLISHED",
                f"{version.version_label} is {version.status}; only a PUBLISHED version can be withdrawn.",
                "version_number",
            )
        if not isinstance(withdrawal_reason_code, str) or withdrawal_reason_code not in WITHDRAWAL_REASONS:
            return self._err(
                "INVALID_WITHDRAWAL_REASON",
                "withdrawal_reason_code must be WRONG_ATTACHMENT, WRONG_RUBRIC, WRONG_DUE_DATE, "
                "WRONG_INSTRUCTIONS, DUPLICATE_VERSION or ASSIGNMENT_CANCELLED.",
                "withdrawal_reason_code",
            )
        if withdrawal_note is not None and not isinstance(withdrawal_note, str):
            return self._err(
                "INVALID_WITHDRAWAL_NOTE", "withdrawal_note must be a string or null.", "withdrawal_note"
            )

        now = self._now_local()
        version.status = "WITHDRAWN"
        version.withdrawn_at = now
        version.withdrawal_reason_code = withdrawal_reason_code
        version.withdrawal_note = withdrawal_note
        version.updated_at = now
        if assignment.current_published_version_number == version.version_number:
            assignment.current_published_version_number = None
            remaining = [v for v in self._versions_of(assignment.assignment_ref) if v.status == "PUBLISHED"]
            if not remaining:
                assignment.status = "DRAFT"
        assignment.updated_at = now
        self.config = MainModel(**self.config.model_dump())

        stored = self.config.versions[version.version_label]
        header = self._header_out(self.config.assignments[assignment.assignment_ref])
        return {
            "assignment_ref": stored.assignment_ref,
            "version_number": stored.version_number,
            "version_label": stored.version_label,
            "status": stored.status,
            "withdrawn_at": stored.withdrawn_at,
            "withdrawal_reason_code": stored.withdrawal_reason_code,
            "withdrawal_note": stored.withdrawal_note,
            "superseded_by_version_number": stored.superseded_by_version_number,
            "assignment": {
                "assignment_ref": header["assignment_ref"],
                "status": header["status"],
                "current_published_version_number": header["current_published_version_number"],
                "open_draft_version_number": header["open_draft_version_number"],
                "latest_version_number": header["latest_version_number"],
                "updated_at": header["updated_at"],
            },
        }

    @tool
    def discard_draft_version(self, assignment_ref: str, version_number: int) -> dict:
        """Delete an open DRAFT version so its number is released and the chain keeps no gaps.

        The draft's rubric criteria and attachments are deleted with it. The next open_revision
        reuses the released number. Only the open draft can be discarded; a published version
        is corrected through open_revision instead.

        Args:
            assignment_ref: Assignment identity, e.g. "A3".
            version_number: The open draft version number to discard.

        Returns:
            dict: discarded_version_number, released_version_label, next_version_number and the
            assignment header; refusals change nothing.
        """
        assignment = self._assignment(assignment_ref) if isinstance(assignment_ref, str) else None
        if assignment is None:
            return self._err(
                "ASSIGNMENT_NOT_FOUND", f'No assignment with ref "{assignment_ref}".', "assignment_ref"
            )
        if not isinstance(version_number, int) or isinstance(version_number, bool):
            return self._err(
                "INVALID_VERSION_NUMBER", "version_number must be an integer.", "version_number"
            )
        version = self._version(assignment.assignment_ref, version_number)
        if version is None:
            return self._err(
                "VERSION_NOT_FOUND", f"{assignment_ref} has no version {version_number}.", "version_number"
            )
        if version.status != "DRAFT":
            return self._err(
                "VERSION_NOT_DRAFT",
                f"{version.version_label} is {version.status} and cannot be discarded.",
                "version_number",
            )
        if assignment.status == "CLOSED":
            return self._err(
                "ASSIGNMENT_CLOSED",
                f"{assignment_ref} is CLOSED; reopen it with status PUBLISHED before discarding a draft.",
                "assignment_ref",
            )

        now = self._now_local()
        label = version.version_label
        self._cleanup_version(label)
        assignment.open_draft_version_number = None
        self._recompute_latest(assignment)
        assignment.updated_at = now
        next_number = self._next_version_number(assignment)
        self.config = MainModel(**self.config.model_dump())

        header = self._header_out(self.config.assignments[assignment.assignment_ref])
        return {
            "assignment_ref": assignment.assignment_ref,
            "discarded_version_number": version_number,
            "released_version_label": label,
            "next_version_number": next_number,
            "assignment": {
                "assignment_ref": header["assignment_ref"],
                "status": header["status"],
                "current_published_version_number": header["current_published_version_number"],
                "open_draft_version_number": header["open_draft_version_number"],
                "latest_version_number": header["latest_version_number"],
                "updated_at": header["updated_at"],
            },
        }

    @tool
    def set_assignment_status(self, assignment_ref: str, status: str) -> dict:
        """Close an assignment, or reopen a closed one, without disturbing the marking basis.

        CLOSED requires a current published version and blocks drafting, revising and
        publishing while that version stays citable for work already received. PUBLISHED
        reopens a closed assignment and requires a current published version. DRAFT is not
        operator-selectable.

        Args:
            assignment_ref: Assignment identity, e.g. "A3".
            status: CLOSED or PUBLISHED (reopen); DRAFT is refused.

        Returns:
            dict: the assignment header with current_version_label and the version standing;
            refusals change nothing.
        """
        assignment = self._assignment(assignment_ref) if isinstance(assignment_ref, str) else None
        if assignment is None:
            return self._err(
                "ASSIGNMENT_NOT_FOUND", f'No assignment with ref "{assignment_ref}".', "assignment_ref"
            )
        if not isinstance(status, str) or status not in ("CLOSED", "PUBLISHED"):
            return self._err(
                "INVALID_STATUS",
                "status must be CLOSED or PUBLISHED; DRAFT is not operator-selectable.",
                "status",
            )
        current = self._current_version(assignment)
        if status == "CLOSED":
            if assignment.status == "DRAFT" or current is None:
                return self._err(
                    "NO_CITABLE_VERSION",
                    f"{assignment_ref} has no current published version, so there is nothing to close.",
                    "status",
                )
            if assignment.status == "CLOSED":
                return self._err(
                    "STATUS_UNCHANGED",
                    f"{assignment_ref} is already CLOSED.",
                    "status",
                )
            assignment.status = "CLOSED"
        else:
            if current is None:
                return self._err(
                    "NO_CITABLE_VERSION",
                    f"{assignment_ref} has no current published version to reopen with.",
                    "status",
                )
            if assignment.status == "PUBLISHED":
                return self._err(
                    "STATUS_UNCHANGED",
                    f"{assignment_ref} is already PUBLISHED.",
                    "status",
                )
            assignment.status = "PUBLISHED"
        now = self._now_local()
        assignment.updated_at = now
        self.config = MainModel(**self.config.model_dump())

        stored = self.config.assignments[assignment.assignment_ref]
        header = self._header_out(stored)
        current = self._current_version(stored)
        header["current_version_standing"] = (
            self._standing(stored, current) if current is not None else None
        )
        return header

    # -- reads -------------------------------------------------------------
    @tool
    def get_assignment(self, assignment_ref: str) -> dict:
        """Read one assignment header with a compact version-chain map.

        Read-only. Shows the current marking basis, the open draft and every earlier number
        with its status and supersession/withdrawal links, so a reader can choose what to open.

        Args:
            assignment_ref: Assignment identity, e.g. "A3".

        Returns:
            dict: the assignment header plus versions ordered oldest first, each with
            version_number, version_label, status, is_current_basis, published_at and links;
            an unknown ref returns an error envelope.
        """
        assignment = self._assignment(assignment_ref) if isinstance(assignment_ref, str) else None
        if assignment is None:
            return self._err(
                "ASSIGNMENT_NOT_FOUND", f'No assignment with ref "{assignment_ref}".', "assignment_ref"
            )
        current = self._current_version(assignment)
        out = self._header_out(assignment)
        rows = []
        for version in self._versions_of(assignment.assignment_ref):
            rows.append(
                {
                    "version_number": version.version_number,
                    "version_label": version.version_label,
                    "status": version.status,
                    "is_current_basis": current is not None
                    and current.version_number == version.version_number,
                    "due_at": version.due_at,
                    "published_at": version.published_at,
                    "supersedes_version_number": version.supersedes_version_number,
                    "superseded_by_version_number": version.superseded_by_version_number,
                    "withdrawal_reason_code": version.withdrawal_reason_code,
                }
            )
        out["versions"] = rows
        return out

    @tool
    def list_assignments(
        self,
        course_code: Optional[str] = None,
        section_code: Optional[str] = None,
        status: Optional[str] = None,
        title_contains: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List assignment headers, filtered by section, status or title fragment.

        Read-only. Supply course_code and section_code together to filter by section. Results
        are ordered by assignment_ref ascending and paginated.

        Args:
            course_code: Course code filter, e.g. "DATA-110-EN"; requires section_code.
            section_code: Section code filter, e.g. "01"; requires course_code.
            status: DRAFT, PUBLISHED or CLOSED.
            title_contains: Case-insensitive substring of the assignment title.
            page: 1-based page number; defaults to 1.
            page_size: Rows per page, 1 to 100; defaults to 20.

        Returns:
            dict: page, page_size, total, has_more and assignments, each row carrying
            assignment_ref, section, title, status and the current/open version numbers.
        """
        if status is not None and (not isinstance(status, str) or status not in ASSIGNMENT_STATUSES):
            return self._err(
                "INVALID_STATUS_FILTER", "status must be one of DRAFT, PUBLISHED, CLOSED.", "status"
            )
        if (course_code is None) != (section_code is None):
            return self._err(
                "INVALID_SECTION_FILTER",
                "Supply course_code and section_code together to filter by section.",
                "section_code",
            )
        if course_code is not None and not isinstance(course_code, str):
            return self._err("INVALID_SECTION_FILTER", "course_code must be a string.", "course_code")
        if section_code is not None and not isinstance(section_code, str):
            return self._err("INVALID_SECTION_FILTER", "section_code must be a string.", "section_code")
        if title_contains is not None and not isinstance(title_contains, str):
            return self._err("INVALID_TITLE_FILTER", "title_contains must be a string.", "title_contains")
        if not isinstance(page, int) or isinstance(page, bool) or page < 1:
            return self._err("INVALID_PAGE", "page must be an integer >= 1.", "page")
        if not isinstance(page_size, int) or isinstance(page_size, bool) or not 1 <= page_size <= 100:
            return self._err("INVALID_PAGE_SIZE", "page_size must be an integer between 1 and 100.", "page_size")

        rows = []
        for ref in sorted(self.config.assignments):
            assignment = self.config.assignments[ref]
            if course_code is not None and (
                assignment.section.course_code != course_code or assignment.section.section_code != section_code
            ):
                continue
            if status is not None and assignment.status != status:
                continue
            if title_contains is not None and title_contains.lower() not in assignment.title.lower():
                continue
            header = self._header_out(assignment)
            rows.append(
                {
                    "assignment_ref": header["assignment_ref"],
                    "section": header["section"],
                    "title": header["title"],
                    "work_type": header["work_type"],
                    "status": header["status"],
                    "current_published_version_number": header["current_published_version_number"],
                    "current_version_label": header["current_version_label"],
                    "open_draft_version_number": header["open_draft_version_number"],
                    "latest_version_number": header["latest_version_number"],
                    "updated_at": header["updated_at"],
                }
            )
        total = len(rows)
        start = (page - 1) * page_size
        window = rows[start : start + page_size]
        return {
            "page": page,
            "page_size": page_size,
            "total": total,
            "has_more": start + len(window) < total,
            "assignments": window,
        }

    @tool
    def list_assignment_versions(
        self,
        assignment_ref: str,
        status: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List one assignment's version chain, newest first, optionally filtered by status.

        Read-only. Each row shows whether the version is the current citable basis, its base
        due instant, publication and supersession links and its attachment count.

        Args:
            assignment_ref: Assignment identity, e.g. "A3".
            status: DRAFT, PUBLISHED, SUPERSEDED or WITHDRAWN.
            page: 1-based page number; defaults to 1.
            page_size: Rows per page, 1 to 100; defaults to 20.

        Returns:
            dict: assignment_ref, page, page_size, total, has_more and versions; an unknown
            assignment or invalid status filter returns an error envelope.
        """
        assignment = self._assignment(assignment_ref) if isinstance(assignment_ref, str) else None
        if assignment is None:
            return self._err(
                "ASSIGNMENT_NOT_FOUND", f'No assignment with ref "{assignment_ref}".', "assignment_ref"
            )
        if status is not None and (not isinstance(status, str) or status not in VERSION_STATUSES):
            return self._err(
                "INVALID_STATUS_FILTER",
                "status must be one of DRAFT, PUBLISHED, SUPERSEDED, WITHDRAWN.",
                "status",
            )
        if not isinstance(page, int) or isinstance(page, bool) or page < 1:
            return self._err("INVALID_PAGE", "page must be an integer >= 1.", "page")
        if not isinstance(page_size, int) or isinstance(page_size, bool) or not 1 <= page_size <= 100:
            return self._err("INVALID_PAGE_SIZE", "page_size must be an integer between 1 and 100.", "page_size")

        current = self._current_version(assignment)
        rows = []
        for version in reversed(self._versions_of(assignment.assignment_ref)):
            if status is not None and version.status != status:
                continue
            rows.append(
                {
                    "version_number": version.version_number,
                    "version_label": version.version_label,
                    "status": version.status,
                    "is_current_basis": current is not None
                    and current.version_number == version.version_number,
                    "due_at": version.due_at,
                    "published_at": version.published_at,
                    "supersedes_version_number": version.supersedes_version_number,
                    "superseded_by_version_number": version.superseded_by_version_number,
                    "withdrawal_reason_code": version.withdrawal_reason_code,
                    "attachment_count": len(self._attachments_for(version.version_label)),
                }
            )
        total = len(rows)
        start = (page - 1) * page_size
        window = rows[start : start + page_size]
        return {
            "assignment_ref": assignment.assignment_ref,
            "page": page,
            "page_size": page_size,
            "total": total,
            "has_more": start + len(window) < total,
            "versions": window,
        }

    @tool
    def get_assignment_version(self, assignment_ref: str, version_number: int) -> dict:
        """Read one exact frozen snapshot: instructions, due instant, window, rubric and attachments.

        Read-only. Returns every content and lifecycle field of the version, its rubric criteria
        with levels, its attachments with digests, and basis_standing saying whether it is the
        current citable marking basis or why not.

        Args:
            assignment_ref: Assignment identity, e.g. "A3".
            version_number: Version number to read, e.g. 1 for A3-v1.

        Returns:
            dict: the full version record plus basis_standing and effective_due_note; an unknown
            assignment or version returns an error envelope.
        """
        assignment = self._assignment(assignment_ref) if isinstance(assignment_ref, str) else None
        if assignment is None:
            return self._err(
                "ASSIGNMENT_NOT_FOUND", f'No assignment with ref "{assignment_ref}".', "assignment_ref"
            )
        if not isinstance(version_number, int) or isinstance(version_number, bool):
            return self._err(
                "INVALID_VERSION_NUMBER", "version_number must be an integer.", "version_number"
            )
        version = self._version(assignment.assignment_ref, version_number)
        if version is None:
            return self._err(
                "VERSION_NOT_FOUND",
                f"{assignment_ref} has no version {version_number}.",
                "version_number",
            )
        out = self._version_out(version, with_registered_at=True)
        out["basis_standing"] = self._standing(assignment, version)
        out["effective_due_note"] = DUE_NOTE
        return out

    @tool
    def get_marking_basis(
        self,
        assignment_ref: str,
        bound_version_number: Optional[int] = None,
    ) -> dict:
        """Read the current published version, rubric, base due instant and submission window.

        Read-only, and the single read submission and grading peers use. A closed assignment
        still returns its current version as the marking basis but flags submission_open false.
        When bound_version_number is supplied, that version's standing and replacement are
        reported so a peer holding an older label knows whether to re-pin.

        Args:
            assignment_ref: Assignment identity, e.g. "A3".
            bound_version_number: Optional version a submission or assessment is pinned to.

        Returns:
            dict: assignment_status, basis_state, basis_unavailable_reason, submission_open,
            marking_basis (or null), bound_version (or null) and effective_due_note.
        """
        assignment = self._assignment(assignment_ref) if isinstance(assignment_ref, str) else None
        if assignment is None:
            return self._err(
                "ASSIGNMENT_NOT_FOUND", f'No assignment with ref "{assignment_ref}".', "assignment_ref"
            )
        bound: Optional[AssignmentVersion] = None
        if bound_version_number is not None:
            if not isinstance(bound_version_number, int) or isinstance(bound_version_number, bool):
                return self._err(
                    "INVALID_VERSION_NUMBER", "bound_version_number must be an integer.", "bound_version_number"
                )
            bound = self._version(assignment.assignment_ref, bound_version_number)
            if bound is None:
                return self._err(
                    "VERSION_NOT_FOUND",
                    f"{assignment_ref} has no version {bound_version_number}.",
                    "bound_version_number",
                )

        current = self._current_version(assignment)
        if current is not None:
            basis_state = "AVAILABLE"
            reason: Optional[str] = "ASSIGNMENT_CLOSED" if assignment.status == "CLOSED" else None
            marking = {
                "version_number": current.version_number,
                "version_label": current.version_label,
                "title": current.title,
                "instructions": current.instructions,
                "due_at": current.due_at,
                "due_time_zone": current.due_time_zone,
                "submission_window_open_at": current.submission_window_open_at,
                "submission_window_close_at": current.submission_window_close_at,
                "max_points": current.max_points,
                "grading_scheme": current.grading_scheme,
                "published_at": current.published_at,
                "rubric_criteria": [self._criterion_out(c) for c in self._criteria_for(current.version_label)],
                "attachments": [
                    self._attachment_out(a) for a in self._attachments_for(current.version_label)
                ],
            }
        else:
            basis_state = "UNAVAILABLE"
            withdrawn_current = any(
                v.status == "WITHDRAWN" and v.withdrawn_at is not None
                for v in self._versions_of(assignment.assignment_ref)
            )
            if assignment.status == "DRAFT" and withdrawn_current:
                reason = "CURRENT_VERSION_WITHDRAWN"
            elif assignment.status == "DRAFT":
                reason = "ASSIGNMENT_DRAFT"
            else:
                reason = "NO_PUBLISHED_VERSION"
            marking = None

        bound_out = None
        if bound is not None:
            standing = self._standing(assignment, bound)
            bound_out = {
                "version_number": bound.version_number,
                "version_label": bound.version_label,
                "status": bound.status,
                "is_citable_basis": standing["is_citable_basis"],
                "replacement_version_label": standing["replaced_by_version_label"],
                "withdrawal_reason_code": bound.withdrawal_reason_code,
            }

        return {
            "assignment_ref": assignment.assignment_ref,
            "section": assignment.section.model_dump(),
            "assignment_status": assignment.status,
            "basis_state": basis_state,
            "basis_unavailable_reason": reason,
            "submission_open": assignment.status == "PUBLISHED" and current is not None,
            "marking_basis": marking,
            "bound_version": bound_out,
            "effective_due_note": DUE_NOTE,
        }

    @tool
    def verify_version_standing(self, assignment_ref: str, version_number: int) -> dict:
        """Tell a peer holding a version label whether it is still citable and what replaced it.

        Read-only. citable is true only for the current published version of a PUBLISHED or
        CLOSED assignment. A superseded or withdrawn version reports its status, reason and the
        replacement version label so a peer knows when to re-pin.

        Args:
            assignment_ref: Assignment identity, e.g. "A3".
            version_number: Version number to check, e.g. 1 for A3-v1.

        Returns:
            dict: version_status, assignment_status, citable, reason, current_basis_version_label,
            replacement_version_label and withdrawal_reason_code; unknown refs are refused.
        """
        assignment = self._assignment(assignment_ref) if isinstance(assignment_ref, str) else None
        if assignment is None:
            return self._err(
                "ASSIGNMENT_NOT_FOUND", f'No assignment with ref "{assignment_ref}".', "assignment_ref"
            )
        if not isinstance(version_number, int) or isinstance(version_number, bool):
            return self._err(
                "INVALID_VERSION_NUMBER", "version_number must be an integer.", "version_number"
            )
        version = self._version(assignment.assignment_ref, version_number)
        if version is None:
            return self._err(
                "VERSION_NOT_FOUND",
                f"{assignment_ref} has no version {version_number}.",
                "version_number",
            )

        current = self._current_version(assignment)
        citable = (
            current is not None
            and current.version_number == version.version_number
            and assignment.status in ("PUBLISHED", "CLOSED")
        )
        replacement = self._replacement_label(assignment, version)
        reason: Optional[str] = None
        if citable:
            reason = None
        elif version.status == "DRAFT":
            reason = "DRAFT"
        elif version.status == "WITHDRAWN":
            reason = "WITHDRAWN" if replacement is not None else "VERSION_WITHDRAWN_NO_REPLACEMENT"
        elif version.status == "SUPERSEDED":
            reason = "SUPERSEDED"
        elif assignment.status == "DRAFT":
            reason = "ASSIGNMENT_DRAFT"
        else:
            reason = "ASSIGNMENT_CLOSED_NO_BASIS"

        return {
            "assignment_ref": assignment.assignment_ref,
            "version_number": version.version_number,
            "version_label": version.version_label,
            "version_status": version.status,
            "assignment_status": assignment.status,
            "citable": citable,
            "reason": reason,
            "current_basis_version_label": current.version_label if current is not None else None,
            "replacement_version_label": replacement,
            "withdrawal_reason_code": version.withdrawal_reason_code,
        }


TOOL_CLASS = AssignmentBoard
