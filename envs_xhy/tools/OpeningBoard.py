"""OpeningBoard - the candidate-facing job board of the HiringOffice agency."""

from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
import math
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


EMPLOYMENT_TYPES: List[str] = [
    "FULL_TIME",
    "PART_TIME",
    "CONTRACTOR",
    "TEMPORARY",
    "INTERN",
    "VOLUNTEER",
    "PER_DIEM",
    "OTHER",
]
PAY_UNITS: List[str] = ["HOUR", "DAY", "WEEK", "MONTH", "YEAR"]
STATUS_LABELS: List[str] = [
    "submitted",
    "screening",
    "interview scheduled",
    "offer extended",
    "hired",
    "closed",
]
FORWARD_ORDER: Dict[str, int] = {
    "submitted": 0,
    "screening": 1,
    "interview scheduled": 2,
    "offer extended": 3,
    "hired": 4,
}
CLOSED_REASONS: List[str] = [
    "withdrawn by candidate",
    "offer withdrawn",
    "not selected",
    "opening closed",
]
PEER_CLOSED_REASONS: List[str] = ["offer withdrawn", "not selected", "opening closed"]
WITHDRAWAL_REASONS: List[str] = [
    "accepted other offer",
    "schedule changed",
    "pay below expectation",
    "no longer interested",
    "other",
]
SOURCE_DESKS: List[str] = ["ApplicationDesk", "InterviewDesk", "PlacementDesk"]

EmploymentType = Literal[
    "FULL_TIME",
    "PART_TIME",
    "CONTRACTOR",
    "TEMPORARY",
    "INTERN",
    "VOLUNTEER",
    "PER_DIEM",
    "OTHER",
]
PayUnit = Literal["HOUR", "DAY", "WEEK", "MONTH", "YEAR"]
StatusLabel = Literal[
    "submitted",
    "screening",
    "interview scheduled",
    "offer extended",
    "hired",
    "closed",
]
ClosedReason = Literal[
    "withdrawn by candidate",
    "offer withdrawn",
    "not selected",
    "opening closed",
]
PeerClosedReason = Literal["offer withdrawn", "not selected", "opening closed"]
WithdrawalReason = Literal[
    "accepted other offer",
    "schedule changed",
    "pay below expectation",
    "no longer interested",
    "other",
]
SourceDesk = Literal["ApplicationDesk", "InterviewDesk", "PlacementDesk"]
DesiredShift = Literal["day", "evening"]
ContactMethod = Literal["text", "email", "phone"]


# ---------------------------------------------------------------------------
# calendar / clock helpers (America/Boise, Mountain Time, no wall clock)
# ---------------------------------------------------------------------------


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _mountain_tz(dt_utc: datetime) -> timezone:
    year = dt_utc.year
    dst_start = datetime.combine(
        _nth_sunday(year, 3, 2), time(2, 0), tzinfo=timezone(timedelta(hours=-7))
    ).astimezone(timezone.utc)
    dst_end = datetime.combine(
        _nth_sunday(year, 11, 1), time(2, 0), tzinfo=timezone(timedelta(hours=-6))
    ).astimezone(timezone.utc)
    if dst_start <= dt_utc < dst_end:
        return timezone(timedelta(hours=-6))
    return timezone(timedelta(hours=-7))


def _parse_iso(value: str) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _parse_date_strict(value: str) -> Optional[date]:
    if not isinstance(value, str):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    if parsed.isoformat() != value:
        return None
    return parsed


def _parse_month_strict(value: str) -> bool:
    if not isinstance(value, str) or len(value) != 7 or value[4] != "-":
        return False
    year_part, month_part = value[:4], value[5:]
    if not (year_part.isdigit() and month_part.isdigit()):
        return False
    month = int(month_part)
    return 1 <= month <= 12


def _local_to_utc(naive: datetime) -> datetime:
    for hours in (6, 7):
        candidate = naive.replace(tzinfo=timezone(timedelta(hours=-hours))).astimezone(
            timezone.utc
        )
        if _mountain_tz(candidate) == timezone(timedelta(hours=-hours)):
            return candidate
    return naive.replace(tzinfo=timezone(timedelta(hours=-7))).astimezone(timezone.utc)


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


_STATE_CODES = {"idaho": "ID", "oregon": "OR", "utah": "UT", "washington": "WA"}
_COUNTRY_CODES = {"usa": "US", "us": "US", "united states": "US"}


def _job_location(work_location: str) -> dict:
    parts = [part.strip() for part in work_location.split(",") if part.strip()]
    locality = parts[0] if parts else ""
    region = parts[1] if len(parts) > 1 else ""
    country = parts[2] if len(parts) > 2 else ""
    return {
        "addressLocality": locality,
        "addressRegion": _STATE_CODES.get(region.lower(), region),
        "addressCountry": _COUNTRY_CODES.get(country.lower(), country),
    }


def _salary_payload(salary: "BaseSalary", with_type: bool) -> dict:
    payload = {
        "currency": salary.currency,
        "value": {
            "minValue": salary.value.minValue,
            "maxValue": salary.value.maxValue,
            "unitText": salary.value.unitText,
        },
    }
    if with_type:
        return {"@type": "MonetaryAmount", **payload}
    return payload


# ---------------------------------------------------------------------------
# state models
# ---------------------------------------------------------------------------


class ResumeBasics(BaseModel):
    name: str = Field(default="", description="Full name on the resume.")
    label: str = Field(default="", description="Professional label.")
    email: str = Field(default="", description="Contact email.")
    phone: str = Field(default="", description="Contact phone.")
    location: str = Field(default="", description="Stated location.")


class ResumeWork(BaseModel):
    employer: str = Field(description="Employer name.")
    title: str = Field(description="Job title held.")
    start_date: str = Field(description="Start month, YYYY-MM.")
    end_date: Optional[str] = Field(default=None, description="End month YYYY-MM or null.")


class ResumeCertificate(BaseModel):
    name: str = Field(description="Certificate name.")
    issuer: str = Field(description="Issuing body.")
    date: str = Field(description="Issue date, YYYY-MM-DD.")
    expires: Optional[str] = Field(default=None, description="Expiry date YYYY-MM-DD or null.")


class ResumeEducation(BaseModel):
    institution: str = Field(description="Institution name.")
    credential: str = Field(description="Credential earned.")
    date: str = Field(description="Completion date, YYYY-MM-DD.")


class ResumeContent(BaseModel):
    basics: ResumeBasics = Field(default_factory=ResumeBasics)
    work: List[ResumeWork] = Field(default_factory=list)
    skills: List[str] = Field(default_factory=list)
    certificates: List[ResumeCertificate] = Field(default_factory=list)
    education: List[ResumeEducation] = Field(default_factory=list)


class ResumeVersion(BaseModel):
    candidate_reference: str
    version: int = Field(ge=1)
    created_at: str
    change_reason: str
    supersedes_version: Optional[int] = None
    content: ResumeContent = Field(default_factory=ResumeContent)


class ResumeDraft(BaseModel):
    candidate_reference: str
    based_on_version: int = Field(ge=1)
    content: ResumeContent = Field(default_factory=ResumeContent)
    updated_at: str


class MinHourlyRate(BaseModel):
    amount: float = Field(ge=0, description="Lowest acceptable hourly rate in USD.")
    currency: Literal["USD"] = "USD"
    unit: Literal["HOUR"] = "HOUR"


class PreferenceVersion(BaseModel):
    candidate_reference: str
    version: int = Field(ge=1)
    created_at: str
    change_reason: str
    supersedes_version: Optional[int] = None
    desired_shift: Optional[DesiredShift] = None
    max_commute_minutes: Optional[int] = Field(default=None, ge=0)
    min_hourly_rate: Optional[MinHourlyRate] = None
    contact_method: Optional[ContactMethod] = None


class CandidateAccount(BaseModel):
    candidate_reference: str
    full_name: str
    email: str
    phone: str
    location: str
    account_status: Literal["active"] = "active"
    current_resume_version: int = Field(ge=1)
    current_preference_version: Optional[int] = Field(default=None, ge=1)
    created_at: str


class SalaryValue(BaseModel):
    minValue: float = Field(ge=0)
    maxValue: float = Field(ge=0)
    unitText: PayUnit


class BaseSalary(BaseModel):
    currency: Literal["USD"] = "USD"
    value: SalaryValue


class Opening(BaseModel):
    opening_reference: str
    requisition_reference: str
    released_version: int = Field(ge=1)
    announcement_reference: Optional[str] = None
    title: str
    employer_name: str
    employment_type: EmploymentType
    work_location: str
    shift: str
    base_salary: BaseSalary
    requirements: List[str] = Field(default_factory=list)
    date_posted: str
    valid_through: str
    target_start_date: str
    description: str = ""


class Withdrawal(BaseModel):
    withdrawn_at: str
    reason_code: WithdrawalReason
    withdrawn_by: Literal["candidate"] = "candidate"


class Application(BaseModel):
    application_reference: str
    candidate_reference: str
    opening_reference: str
    requisition_reference: str
    submitted_requisition_version: int = Field(ge=1)
    submitted_resume_version: int = Field(ge=1)
    submitted_preference_version: Optional[int] = Field(default=None, ge=1)
    submitted_at: str
    status_label: StatusLabel
    status_updated_at: str
    closed_reason: Optional[ClosedReason] = None
    withdrawal: Optional[Withdrawal] = None


class ApplicationStatusNotice(BaseModel):
    notice_reference: str
    application_reference: str
    source_desk: SourceDesk
    status_label: StatusLabel
    public_reason: Optional[PeerClosedReason] = None
    received_at: str
    applied: bool
    ignored_reason: Optional[str] = None


# ---------------------------------------------------------------------------
# opening world
# ---------------------------------------------------------------------------


def _seed_candidate() -> CandidateAccount:
    return CandidateAccount(
        candidate_reference="CND-1042",
        full_name="Maya Chen",
        email="maya.chen@example.com",
        phone="+12085550143",
        location="Boise, Idaho, USA",
        account_status="active",
        current_resume_version=1,
        current_preference_version=None,
        created_at="2026-06-02T09:12:00-06:00",
    )


def _seed_resume_versions() -> Dict[str, ResumeVersion]:
    version_one = ResumeVersion(
        candidate_reference="CND-1042",
        version=1,
        created_at="2026-06-02T09:20:00-06:00",
        change_reason="Initial resume",
        supersedes_version=None,
        content=ResumeContent(
            basics=ResumeBasics(
                name="Maya Chen",
                label="Line Cook",
                email="maya.chen@example.com",
                phone="+12085550143",
                location="Boise, Idaho, USA",
            ),
            work=[
                ResumeWork(
                    employer="Fork & Fennel",
                    title="Line Cook",
                    start_date="2023-05",
                    end_date=None,
                )
            ],
            skills=["Saute", "Grill"],
            certificates=[],
            education=[],
        ),
    )
    return {"1": version_one}


def _seed_openings() -> Dict[str, Opening]:
    cedar_bench = Opening(
        opening_reference="OPN-2210",
        requisition_reference="REQ-26-0142",
        released_version=1,
        announcement_reference="ANN-2026-0714-CBK",
        title="Evening Line Cook",
        employer_name="Cedar Bench Kitchen",
        employment_type="PART_TIME",
        work_location="Boise, Idaho, USA",
        shift="Evening, 15:00-23:00",
        base_salary=BaseSalary(
            currency="USD",
            value=SalaryValue(minValue=21.0, maxValue=24.0, unitText="HOUR"),
        ),
        requirements=[
            "Current Idaho food-handler certification",
            "Two years line-cook experience",
        ],
        date_posted="2026-07-20",
        valid_through="2026-08-03",
        target_start_date="2026-08-17",
        description="Evening service line cook for a downtown Boise restaurant, 15:00-23:00.",
    )
    catering = Opening(
        opening_reference="OPN-2211",
        requisition_reference="REQ-26-0151",
        released_version=1,
        announcement_reference=None,
        title="Weekend Prep Cook",
        employer_name="Treasure Valley Catering",
        employment_type="PART_TIME",
        work_location="Boise, Idaho, USA",
        shift="Weekend, 09:00-15:00",
        base_salary=BaseSalary(
            currency="USD",
            value=SalaryValue(minValue=18.0, maxValue=20.0, unitText="HOUR"),
        ),
        requirements=["Food-handler certification"],
        date_posted="2026-07-18",
        valid_through="2026-07-31",
        target_start_date="2026-08-10",
        description="Weekend prep cook for catered events across the Treasure Valley.",
    )
    return {cedar_bench.opening_reference: cedar_bench, catering.opening_reference: catering}


class MainModel(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    candidate: CandidateAccount = Field(default_factory=_seed_candidate)
    openings: Dict[str, Opening] = Field(default_factory=_seed_openings)
    resume_versions: Dict[str, ResumeVersion] = Field(default_factory=_seed_resume_versions)
    preference_versions: Dict[str, PreferenceVersion] = Field(default_factory=dict)
    resume_draft: Optional[ResumeDraft] = None
    applications: Dict[str, Application] = Field(default_factory=dict)
    notices: Dict[str, ApplicationStatusNotice] = Field(default_factory=dict)
    application_seq: int = Field(default=3106, ge=0)
    notice_seq: int = Field(default=500, ge=0)


DATABASE_SCHEMA = [
    ResumeBasics,
    ResumeWork,
    ResumeCertificate,
    ResumeEducation,
    ResumeContent,
    ResumeVersion,
    ResumeDraft,
    MinHourlyRate,
    PreferenceVersion,
    CandidateAccount,
    SalaryValue,
    BaseSalary,
    Opening,
    Withdrawal,
    Application,
    ApplicationStatusNotice,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/candidate",
        "/openings",
        "/resume_versions",
        "/preference_versions",
        "/resume_draft",
        "/applications",
    ],
    "advance": [],
    "protected": [
        "/candidate/candidate_reference",
        "/candidate/created_at",
        "/openings/*/opening_reference",
        "/applications/*/application_reference",
        "/applications/*/candidate_reference",
        "/notices",
    ],
    "collections": {
        "/openings": {"key": "opening_reference"},
        "/applications": {
            "key": "application_reference",
            "counter": "/application_seq",
            "counter_prefix": "APP-",
            "counter_offset": 0,
        },
        "/notices": {
            "key": "notice_reference",
            "counter": "/notice_seq",
            "counter_prefix": "NTF-",
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants the Seed/Advance authors must respect."""
    after_model = MainModel(**after)
    candidate_reference = after_model.candidate.candidate_reference

    for reference, opening in after_model.openings.items():
        if opening.opening_reference != reference:
            raise ValueError(
                f"opening {reference}: field opening_reference must equal the row key; "
                f"accepted value is {reference!r}."
            )
        if opening.released_version < 1:
            raise ValueError(
                f"opening {reference}: field released_version must be at least 1; "
                f"got {opening.released_version}."
            )

    for reference, application in after_model.applications.items():
        if application.application_reference != reference:
            raise ValueError(
                f"application {reference}: field application_reference must equal the row "
                f"key; accepted value is {reference!r}."
            )
        opening = after_model.openings.get(application.opening_reference)
        if opening is None:
            raise ValueError(
                f"application {reference}: field opening_reference "
                f"{application.opening_reference!r} is not a board opening; accepted values "
                f"are {sorted(after_model.openings)}."
            )
        if opening.requisition_reference != application.requisition_reference:
            raise ValueError(
                f"application {reference}: field requisition_reference must be "
                f"{opening.requisition_reference!r} (copied from opening "
                f"{opening.opening_reference}); got {application.requisition_reference!r}."
            )
        if application.candidate_reference != candidate_reference:
            raise ValueError(
                f"application {reference}: field candidate_reference must be "
                f"{candidate_reference!r}; got {application.candidate_reference!r}."
            )
        if str(application.submitted_resume_version) not in after_model.resume_versions:
            raise ValueError(
                f"application {reference}: field submitted_resume_version "
                f"{application.submitted_resume_version} has no resume version; accepted "
                f"values are {sorted(after_model.resume_versions)}."
            )
        if (
            application.submitted_preference_version is not None
            and str(application.submitted_preference_version)
            not in after_model.preference_versions
        ):
            raise ValueError(
                f"application {reference}: field submitted_preference_version "
                f"{application.submitted_preference_version} has no preference version; "
                f"accepted values are {sorted(after_model.preference_versions)}."
            )
        if application.status_label == "closed" and application.closed_reason is None:
            raise ValueError(
                f"application {reference}: field closed_reason is required when "
                f"status_label is 'closed'; accepted values are {CLOSED_REASONS}."
            )
        if application.status_label != "closed" and application.closed_reason is not None:
            raise ValueError(
                f"application {reference}: field closed_reason must be null while "
                f"status_label is {application.status_label!r}."
            )

    for reference, notice in after_model.notices.items():
        if notice.notice_reference != reference:
            raise ValueError(
                f"notice {reference}: field notice_reference must equal the row key; "
                f"accepted value is {reference!r}."
            )
        if notice.application_reference not in after_model.applications:
            raise ValueError(
                f"notice {reference}: field application_reference "
                f"{notice.application_reference!r} is not a board application; accepted "
                f"values are {sorted(after_model.applications)}."
            )

    before_model = MainModel(**before)
    for reference, old in before_model.applications.items():
        new = after_model.applications.get(reference)
        if new is None:
            continue
        cited_before = (
            old.candidate_reference,
            old.opening_reference,
            old.requisition_reference,
            old.submitted_requisition_version,
            old.submitted_resume_version,
            old.submitted_preference_version,
            old.submitted_at,
        )
        cited_after = (
            new.candidate_reference,
            new.opening_reference,
            new.requisition_reference,
            new.submitted_requisition_version,
            new.submitted_resume_version,
            new.submitted_preference_version,
            new.submitted_at,
        )
        if cited_before != cited_after:
            raise ValueError(
                f"application {reference}: the submitted citations are immutable "
                f"(candidate, opening, requisition and submitted versions); got "
                f"{cited_after} instead of {cited_before}."
            )

    for key, old in before_model.resume_versions.items():
        new = after_model.resume_versions.get(key)
        if new is not None and new.model_dump() != old.model_dump():
            raise ValueError(
                f"resume version {key}: published versions are immutable; create a new "
                f"version number instead of editing version {old.version}."
            )

    for key, old in before_model.preference_versions.items():
        new = after_model.preference_versions.get(key)
        if new is not None and new.model_dump() != old.model_dump():
            raise ValueError(
                f"preference version {key}: recorded versions are immutable; create a new "
                f"version number instead of editing version {old.version}."
            )


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------


class OpeningBoard:
    """The candidate-facing job board of the HiringOffice agency."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- clock / calendar ---------------------------------------------------

    def _now(self) -> str:
        dt = _parse_iso(self.config.current_time)
        if dt is None:
            return self.config.current_time
        return dt.astimezone(_mountain_tz(dt)).isoformat()

    def _boise_today(self) -> date:
        dt = _parse_iso(self.config.current_time)
        if dt is None:
            return date(2026, 7, 20)
        return dt.astimezone(_mountain_tz(dt)).date()

    def _accepting(self, opening: Opening) -> bool:
        close = _parse_date_strict(opening.valid_through)
        if close is None:
            return False
        end_utc = _local_to_utc(datetime.combine(close, time(23, 59, 59)))
        now = _parse_iso(self.config.current_time)
        if now is None:
            return True
        return now <= end_utc

    def _board_status(self, opening: Opening) -> str:
        return "published" if self._accepting(opening) else "closed"

    # -- lookups ------------------------------------------------------------

    def _application_for_opening(self, opening_reference: str) -> Optional[Application]:
        matches = [
            app
            for app in self.config.applications.values()
            if app.opening_reference == opening_reference
            and app.candidate_reference == self.config.candidate.candidate_reference
        ]
        if not matches:
            return None
        matches.sort(key=lambda app: app.application_reference)
        return matches[0]

    def _own_application(self, application_reference: str) -> Optional[Application]:
        app = self.config.applications.get(application_reference)
        if app is None:
            return None
        if app.candidate_reference != self.config.candidate.candidate_reference:
            return None
        return app

    def _next_application_reference(self) -> str:
        number = self.config.application_seq + 1
        while f"APP-{number}" in self.config.applications:
            number += 1
        return f"APP-{number}"

    def _next_notice_reference(self) -> str:
        number = self.config.notice_seq + 1
        while f"NTF-{number}" in self.config.notices:
            number += 1
        return f"NTF-{number}"

    def _next_opening_reference(self) -> str:
        highest = 0
        for reference in self.config.openings:
            if reference.startswith("OPN-") and reference[4:].isdigit():
                highest = max(highest, int(reference[4:]))
        number = max(highest + 1, 2201)
        while f"OPN-{number}" in self.config.openings:
            number += 1
        return f"OPN-{number}"

    # -- serializers --------------------------------------------------------

    def _opening_summary(self, opening: Opening) -> dict:
        application = self._application_for_opening(opening.opening_reference)
        return {
            "opening_reference": opening.opening_reference,
            "requisition_reference": opening.requisition_reference,
            "released_version": opening.released_version,
            "announcement_reference": opening.announcement_reference,
            "title": opening.title,
            "hiringOrganization": {"name": opening.employer_name},
            "employmentType": opening.employment_type,
            "jobLocation": _job_location(opening.work_location),
            "shift": opening.shift,
            "baseSalary": _salary_payload(opening.base_salary, with_type=True),
            "datePosted": opening.date_posted,
            "validThrough": opening.valid_through,
            "board_status": self._board_status(opening),
            "my_application_reference": (
                application.application_reference if application else None
            ),
        }

    def _opening_detail(self, opening: Opening) -> dict:
        application = self._application_for_opening(opening.opening_reference)
        accepting = self._accepting(opening)
        return {
            "opening_reference": opening.opening_reference,
            "requisition_reference": opening.requisition_reference,
            "released_version": opening.released_version,
            "announcement_reference": opening.announcement_reference,
            "title": opening.title,
            "hiringOrganization": {"name": opening.employer_name},
            "employmentType": opening.employment_type,
            "jobLocation": _job_location(opening.work_location),
            "shift": opening.shift,
            "baseSalary": _salary_payload(opening.base_salary, with_type=True),
            "requirements": list(opening.requirements),
            "datePosted": opening.date_posted,
            "validThrough": opening.valid_through,
            "target_start_date": opening.target_start_date,
            "board_status": "published" if accepting else "closed",
            "accepting_applications": accepting,
            "description": opening.description,
            "my_application_reference": (
                application.application_reference if application else None
            ),
            "my_application_status": application.status_label if application else None,
        }

    def _opening_record(self, opening: Opening, created: bool) -> dict:
        return {
            "opening_reference": opening.opening_reference,
            "requisition_reference": opening.requisition_reference,
            "released_version": opening.released_version,
            "announcement_reference": opening.announcement_reference,
            "title": opening.title,
            "employer_name": opening.employer_name,
            "employment_type": opening.employment_type,
            "work_location": opening.work_location,
            "shift": opening.shift,
            "base_salary": _salary_payload(opening.base_salary, with_type=False),
            "requirements": list(opening.requirements),
            "date_posted": opening.date_posted,
            "valid_through": opening.valid_through,
            "target_start_date": opening.target_start_date,
            "board_status": self._board_status(opening),
            "created": created,
        }

    def _resume_row(self, version: ResumeVersion, include_content: bool) -> dict:
        row = {
            "version": version.version,
            "created_at": version.created_at,
            "change_reason": version.change_reason,
            "supersedes_version": version.supersedes_version,
            "is_current": version.version == self.config.candidate.current_resume_version,
        }
        if include_content:
            row["content"] = version.content.model_dump()
        return row

    def _resume_full(self, version: ResumeVersion) -> dict:
        return {
            "version": version.version,
            "created_at": version.created_at,
            "change_reason": version.change_reason,
            "supersedes_version": version.supersedes_version,
            "content": version.content.model_dump(),
        }

    def _preference_values(self, version: PreferenceVersion) -> dict:
        return {
            "desired_shift": version.desired_shift,
            "max_commute_minutes": version.max_commute_minutes,
            "min_hourly_rate": (
                version.min_hourly_rate.model_dump()
                if version.min_hourly_rate is not None
                else None
            ),
            "contact_method": version.contact_method,
        }

    def _preference_full(self, version: PreferenceVersion) -> dict:
        return {
            "version": version.version,
            "created_at": version.created_at,
            "change_reason": version.change_reason,
            "supersedes_version": version.supersedes_version,
            "preferences": self._preference_values(version),
        }

    def _preference_row(self, version: PreferenceVersion) -> dict:
        return {
            "version": version.version,
            "created_at": version.created_at,
            "change_reason": version.change_reason,
            "supersedes_version": version.supersedes_version,
            "preferences": self._preference_values(version),
        }

    def _application_full(self, application: Application) -> dict:
        opening = self.config.openings.get(application.opening_reference)
        return {
            "application_reference": application.application_reference,
            "candidate_reference": application.candidate_reference,
            "opening_reference": application.opening_reference,
            "requisition_reference": application.requisition_reference,
            "opening_title": opening.title if opening else None,
            "employer_name": opening.employer_name if opening else None,
            "submitted_resume_version": application.submitted_resume_version,
            "submitted_preference_version": application.submitted_preference_version,
            "current_preference_version": self.config.candidate.current_preference_version,
            "submitted_at": application.submitted_at,
            "status_label": application.status_label,
            "status_updated_at": application.status_updated_at,
            "closed_reason": application.closed_reason,
            "withdrawal": (
                application.withdrawal.model_dump()
                if application.withdrawal is not None
                else None
            ),
        }

    def _application_row(self, application: Application) -> dict:
        opening = self.config.openings.get(application.opening_reference)
        return {
            "application_reference": application.application_reference,
            "opening_reference": application.opening_reference,
            "requisition_reference": application.requisition_reference,
            "opening_title": opening.title if opening else None,
            "employer_name": opening.employer_name if opening else None,
            "submitted_resume_version": application.submitted_resume_version,
            "submitted_preference_version": application.submitted_preference_version,
            "submitted_at": application.submitted_at,
            "status_label": application.status_label,
            "status_updated_at": application.status_updated_at,
            "closed_reason": application.closed_reason,
        }

    def _application_submitted(self, application: Application) -> dict:
        return {
            "application_reference": application.application_reference,
            "candidate_reference": application.candidate_reference,
            "opening_reference": application.opening_reference,
            "requisition_reference": application.requisition_reference,
            "submitted_resume_version": application.submitted_resume_version,
            "submitted_preference_version": application.submitted_preference_version,
            "submitted_at": application.submitted_at,
            "status_label": application.status_label,
            "status_updated_at": application.status_updated_at,
            "closed_reason": application.closed_reason,
            "withdrawal": (
                application.withdrawal.model_dump()
                if application.withdrawal is not None
                else None
            ),
        }

    # -- resume content validation -----------------------------------------

    def _validate_basics(self, raw) -> Union[ResumeBasics, dict]:
        if raw is None:
            return ResumeBasics()
        if not isinstance(raw, dict):
            return _error("invalid_parameter", "basics must be an object.", "basics")
        allowed = ["name", "label", "email", "phone", "location"]
        unknown = sorted(set(raw) - set(allowed))
        if unknown:
            return _error(
                "invalid_parameter",
                f"basics has unsupported keys {unknown}; accepted keys are {allowed}.",
                "basics",
            )
        values = {}
        for key in allowed:
            value = raw.get(key, "")
            if value is None:
                value = ""
            if not isinstance(value, str):
                return _error(
                    "invalid_parameter", f"basics.{key} must be a string.", "basics"
                )
            values[key] = value
        return ResumeBasics(**values)

    def _validate_work(self, raw) -> Union[List[ResumeWork], dict]:
        if raw is None:
            return []
        if not isinstance(raw, list):
            return _error("invalid_parameter", "work must be an array.", "work")
        rows: List[ResumeWork] = []
        allowed = ["employer", "title", "start_date", "end_date"]
        for index, item in enumerate(raw):
            if not isinstance(item, dict):
                return _error(
                    "invalid_parameter", f"work[{index}] must be an object.", "work"
                )
            unknown = sorted(set(item) - set(allowed))
            if unknown:
                return _error(
                    "invalid_parameter",
                    f"work[{index}] has unsupported keys {unknown}; accepted keys are {allowed}.",
                    "work",
                )
            employer = item.get("employer")
            title = item.get("title")
            start = item.get("start_date")
            end = item.get("end_date")
            if not isinstance(employer, str) or not employer.strip():
                return _error(
                    "invalid_parameter",
                    f"work[{index}].employer must be a non-empty string.",
                    "work",
                )
            if not isinstance(title, str) or not title.strip():
                return _error(
                    "invalid_parameter",
                    f"work[{index}].title must be a non-empty string.",
                    "work",
                )
            if not _parse_month_strict(start):
                return _error(
                    "invalid_parameter",
                    f"work[{index}].start_date must use YYYY-MM.",
                    "work",
                )
            if end is not None and not _parse_month_strict(end):
                return _error(
                    "invalid_parameter",
                    f"work[{index}].end_date must use YYYY-MM or be null.",
                    "work",
                )
            rows.append(
                ResumeWork(employer=employer, title=title, start_date=start, end_date=end)
            )
        return rows

    def _validate_skills(self, raw) -> Union[List[str], dict]:
        if raw is None:
            return []
        if not isinstance(raw, list):
            return _error("invalid_parameter", "skills must be an array.", "skills")
        rows: List[str] = []
        for index, item in enumerate(raw):
            if not isinstance(item, str):
                return _error(
                    "invalid_parameter", f"skills[{index}] must be a string.", "skills"
                )
            rows.append(item)
        return rows

    def _validate_certificates(self, raw) -> Union[List[ResumeCertificate], dict]:
        if raw is None:
            return []
        if not isinstance(raw, list):
            return _error(
                "invalid_parameter", "certificates must be an array.", "certificates"
            )
        rows: List[ResumeCertificate] = []
        allowed = ["name", "issuer", "date", "expires"]
        for index, item in enumerate(raw):
            if not isinstance(item, dict):
                return _error(
                    "invalid_parameter",
                    f"certificates[{index}] must be an object.",
                    "certificates",
                )
            unknown = sorted(set(item) - set(allowed))
            if unknown:
                return _error(
                    "invalid_parameter",
                    f"certificates[{index}] has unsupported keys {unknown}; accepted keys are {allowed}.",
                    "certificates",
                )
            name = item.get("name")
            issuer = item.get("issuer")
            issued = item.get("date")
            expires = item.get("expires")
            if not isinstance(name, str) or not name.strip():
                return _error(
                    "invalid_parameter",
                    f"certificates[{index}].name must be a non-empty string.",
                    "certificates",
                )
            if not isinstance(issuer, str) or not issuer.strip():
                return _error(
                    "invalid_parameter",
                    f"certificates[{index}].issuer must be a non-empty string.",
                    "certificates",
                )
            if not isinstance(issued, str) or _parse_date_strict(issued) is None:
                return _error(
                    "invalid_parameter",
                    f"certificates[{index}].date must use YYYY-MM-DD.",
                    "certificates",
                )
            if expires is not None and (
                not isinstance(expires, str) or _parse_date_strict(expires) is None
            ):
                return _error(
                    "invalid_parameter",
                    f"certificates[{index}].expires must use YYYY-MM-DD or be null.",
                    "certificates",
                )
            rows.append(
                ResumeCertificate(
                    name=name, issuer=issuer, date=issued, expires=expires
                )
            )
        return rows

    def _validate_education(self, raw) -> Union[List[ResumeEducation], dict]:
        if raw is None:
            return []
        if not isinstance(raw, list):
            return _error("invalid_parameter", "education must be an array.", "education")
        rows: List[ResumeEducation] = []
        allowed = ["institution", "credential", "date"]
        for index, item in enumerate(raw):
            if not isinstance(item, dict):
                return _error(
                    "invalid_parameter", f"education[{index}] must be an object.", "education"
                )
            unknown = sorted(set(item) - set(allowed))
            if unknown:
                return _error(
                    "invalid_parameter",
                    f"education[{index}] has unsupported keys {unknown}; accepted keys are {allowed}.",
                    "education",
                )
            institution = item.get("institution")
            credential = item.get("credential")
            completed = item.get("date")
            if not isinstance(institution, str) or not institution.strip():
                return _error(
                    "invalid_parameter",
                    f"education[{index}].institution must be a non-empty string.",
                    "education",
                )
            if not isinstance(credential, str) or not credential.strip():
                return _error(
                    "invalid_parameter",
                    f"education[{index}].credential must be a non-empty string.",
                    "education",
                )
            if not isinstance(completed, str) or _parse_date_strict(completed) is None:
                return _error(
                    "invalid_parameter",
                    f"education[{index}].date must use YYYY-MM-DD.",
                    "education",
                )
            rows.append(
                ResumeEducation(
                    institution=institution, credential=credential, date=completed
                )
            )
        return rows

    # -- discovery tools ----------------------------------------------------

    @tool
    def search_openings(
        self,
        query: Optional[str] = None,
        employer_name: Optional[str] = None,
        employment_type: Optional[EmploymentType] = None,
        location: Optional[str] = None,
        pay_floor_hourly: Optional[float] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """Search the openings currently published and still accepting applications.

        Only openings whose validity window has not passed are returned; an expired opening
        stays readable through get_opening. Filters combine with AND.

        Args:
            query: Free text matched case-insensitively against title, employer, shift,
                description and requirements. Omit for no text filter.
            employer_name: Employer name substring, case-insensitive.
            employment_type: One schema.org code from get_reference_data.
            location: Work-location substring, case-insensitive (for example 'Boise').
            pay_floor_hourly: Minimum hourly USD the published pay range must reach,
                compared against the range maximum on unrounded values.
            limit: Page size, 1-100; defaults to 20.
            offset: Number of matches to skip; defaults to 0.

        Returns:
            jobs[] with opening_reference, requisition_reference, released_version,
            announcement_reference, public terms and my_application_reference, plus
            meta{total, limit, offset} where total counts matches before pagination.
        """
        if not _is_int(limit) or limit < 1 or limit > 100:
            return _error("invalid_parameter", "limit must be between 1 and 100.", "limit")
        if not _is_int(offset) or offset < 0:
            return _error("invalid_parameter", "offset must be 0 or greater.", "offset")
        for name, value in (
            ("query", query),
            ("employer_name", employer_name),
            ("location", location),
        ):
            if value is not None and not isinstance(value, str):
                return _error(
                    "invalid_parameter", f"{name} must be a string.", name
                )
        if employment_type is not None and (
            not isinstance(employment_type, str)
            or employment_type not in EMPLOYMENT_TYPES
        ):
            return _error(
                "invalid_parameter",
                f"employment_type must be one of {', '.join(EMPLOYMENT_TYPES)}.",
                "employment_type",
            )
        floor: Optional[Decimal] = None
        if pay_floor_hourly is not None:
            if not _is_number(pay_floor_hourly) or not math.isfinite(
                float(pay_floor_hourly)
            ):
                return _error(
                    "invalid_parameter",
                    "pay_floor_hourly must be a finite number.",
                    "pay_floor_hourly",
                )
            floor = Decimal(str(pay_floor_hourly))
        matches: List[Opening] = []
        for opening in self.config.openings.values():
            if not self._accepting(opening):
                continue
            if query:
                needle = query.lower()
                haystack = [
                    opening.title,
                    opening.employer_name,
                    opening.shift,
                    opening.description,
                ] + list(opening.requirements)
                if not any(needle in text.lower() for text in haystack):
                    continue
            if employer_name and employer_name.lower() not in opening.employer_name.lower():
                continue
            if employment_type and opening.employment_type != employment_type:
                continue
            if location and location.lower() not in opening.work_location.lower():
                continue
            if floor is not None and Decimal(
                str(opening.base_salary.value.maxValue)
            ) < floor:
                continue
            matches.append(opening)
        matches.sort(key=lambda item: item.opening_reference)
        matches.sort(key=lambda item: item.date_posted, reverse=True)
        total = len(matches)
        page = matches[offset : offset + limit]
        return {
            "jobs": [self._opening_summary(opening) for opening in page],
            "meta": {"total": total, "limit": limit, "offset": offset},
        }

    @tool
    def get_opening(self, opening_reference: str) -> dict:
        """Read one published opening in full, including its public terms and my application.

        An opening whose close date has passed is still returned, with board_status
        'closed' and accepting_applications false.

        Args:
            opening_reference: Board opening identifier from search_openings, e.g. OPN-2210.

        Returns:
            The opening with requisition_reference, announcement_reference, public terms,
            requirements, board_status, accepting_applications, and
            my_application_reference plus my_application_status for this candidate.
        """
        if not isinstance(opening_reference, str):
            return _error(
                "invalid_parameter", "opening_reference must be a string.", "opening_reference"
            )
        opening = self.config.openings.get(opening_reference)
        if opening is None:
            return _error(
                "opening_not_found",
                f"No opening matches {opening_reference}.",
                "opening_reference",
            )
        return self._opening_detail(opening)

    @tool
    def get_reference_data(self) -> dict:
        """Read the board's closed vocabularies before calling the write tools.

        Returns:
            employment_types, pay_units, currency, status_labels in forward order,
            closed_reasons, withdrawal_reasons and the accepted domain of each
            preference key.
        """
        return {
            "employment_types": list(EMPLOYMENT_TYPES),
            "pay_units": list(PAY_UNITS),
            "currency": "USD",
            "status_labels": list(STATUS_LABELS),
            "closed_reasons": list(CLOSED_REASONS),
            "withdrawal_reasons": list(WITHDRAWAL_REASONS),
            "preference_domains": {
                "desired_shift": ["day", "evening"],
                "max_commute_minutes": "integer >= 0",
                "min_hourly_rate": {
                    "currency": "USD",
                    "unit": "HOUR",
                    "amount": "number >= 0",
                },
                "contact_method": ["text", "email", "phone"],
            },
        }

    @tool
    def publish_opening(
        self,
        requisition_reference: str,
        released_version: int,
        title: str,
        employer_name: str,
        employment_type: EmploymentType,
        work_location: str,
        shift: str,
        base_salary: Dict[str, object],
        requirements: List[str],
        valid_through: str,
        target_start_date: str,
        description: str,
        announcement_reference: Optional[str] = None,
    ) -> dict:
        """Web-team publication gate that puts a released requisition's public terms on the board.

        Creates a new opening, or republishes the existing opening for the same requisition
        when released_version is strictly greater than the version already published. Public
        terms are stored exactly as supplied; the board never edits requisition terms.

        Args:
            requisition_reference: Peer requisition key from the release notice, e.g.
                REQ-26-0142; stored opaquely and shown with the opening.
            released_version: Requisition version being published, at least 1.
            title: Public job title, e.g. 'Evening Line Cook'.
            employer_name: Hiring employer name, e.g. 'Cedar Bench Kitchen'.
            employment_type: One schema.org code from get_reference_data.
            work_location: Public work location, e.g. 'Boise, Idaho, USA'.
            shift: Published shift wording, e.g. 'Evening, 15:00-23:00'.
            base_salary: {currency: 'USD', value: {minValue, maxValue, unitText}} where
                unitText is one of HOUR, DAY, WEEK, MONTH, YEAR.
            requirements: Public requirement strings from the released requisition.
            valid_through: Application close date as YYYY-MM-DD.
            target_start_date: Target start date as YYYY-MM-DD, e.g. '2026-08-17'.
            description: Public description text of the opening.
            announcement_reference: Peer announcement reference linked to the requisition;
                omit or null when no announcement is linked.

        Returns:
            The resulting opening record with opening_reference, released_version,
            board_status and created (true for a new opening, false for a republish).
        """
        if not isinstance(requisition_reference, str) or not requisition_reference.strip():
            return _error(
                "invalid_parameter",
                "requisition_reference must be a non-empty string.",
                "requisition_reference",
            )
        if not _is_int(released_version) or released_version < 1:
            return _error(
                "invalid_parameter",
                "released_version must be an integer of at least 1.",
                "released_version",
            )
        for name, value in (
            ("title", title),
            ("employer_name", employer_name),
            ("work_location", work_location),
            ("shift", shift),
            ("description", description),
        ):
            if not isinstance(value, str) or not value.strip():
                return _error(
                    "invalid_parameter", f"{name} must be a non-empty string.", name
                )
        if not isinstance(employment_type, str) or employment_type not in EMPLOYMENT_TYPES:
            return _error(
                "invalid_parameter",
                f"employment_type must be one of {', '.join(EMPLOYMENT_TYPES)}.",
                "employment_type",
            )
        if announcement_reference is not None and not isinstance(
            announcement_reference, str
        ):
            return _error(
                "invalid_parameter",
                "announcement_reference must be a string or null.",
                "announcement_reference",
            )
        if not isinstance(base_salary, dict):
            return _error(
                "invalid_parameter",
                "base_salary must be an object {currency, value:{minValue, maxValue, unitText}}.",
                "base_salary",
            )
        currency = base_salary.get("currency")
        if currency != "USD":
            return _error(
                "invalid_parameter", "base_salary.currency must be 'USD'.", "base_salary"
            )
        value = base_salary.get("value")
        if not isinstance(value, dict):
            return _error(
                "invalid_parameter",
                "base_salary.value must be an object {minValue, maxValue, unitText}.",
                "base_salary",
            )
        min_value = value.get("minValue")
        max_value = value.get("maxValue")
        unit_text = value.get("unitText")
        for name, number in (("minValue", min_value), ("maxValue", max_value)):
            if not _is_number(number) or not math.isfinite(float(number)) or number < 0:
                return _error(
                    "invalid_parameter",
                    f"base_salary.value.{name} must be a finite number of 0 or greater.",
                    "base_salary",
                )
        if float(min_value) > float(max_value):
            return _error(
                "invalid_parameter",
                "base_salary.value.minValue must not exceed maxValue.",
                "base_salary",
            )
        if not isinstance(unit_text, str) or unit_text not in PAY_UNITS:
            return _error(
                "invalid_parameter",
                f"base_salary.value.unitText must be one of {', '.join(PAY_UNITS)}.",
                "base_salary",
            )
        if not isinstance(requirements, list):
            return _error(
                "invalid_parameter", "requirements must be an array of strings.", "requirements"
            )
        for index, requirement in enumerate(requirements):
            if not isinstance(requirement, str) or not requirement.strip():
                return _error(
                    "invalid_parameter",
                    f"requirements[{index}] must be a non-empty string.",
                    "requirements",
                )
        for name, raw_date in (
            ("valid_through", valid_through),
            ("target_start_date", target_start_date),
        ):
            if _parse_date_strict(raw_date) is None:
                return _error(
                    "invalid_parameter", f"{name} must be a date formatted YYYY-MM-DD.", name
                )
        posted = self._boise_today().isoformat()
        if valid_through < posted:
            return _error(
                "invalid_parameter",
                f"valid_through {valid_through} is earlier than the posting date {posted}.",
                "valid_through",
            )

        existing: Optional[Opening] = None
        for opening in self.config.openings.values():
            if opening.requisition_reference == requisition_reference:
                existing = opening
                break
        if existing is not None and released_version <= existing.released_version:
            return _error(
                "released_version_not_newer",
                f"released_version {released_version} is not newer than the published "
                f"version {existing.released_version}.",
                "released_version",
            )

        created = existing is None
        reference = (
            self._next_opening_reference()
            if existing is None
            else existing.opening_reference
        )
        candidate = Opening(
            opening_reference=reference,
            requisition_reference=requisition_reference,
            released_version=released_version,
            announcement_reference=announcement_reference,
            title=title,
            employer_name=employer_name,
            employment_type=employment_type,
            work_location=work_location,
            shift=shift,
            base_salary=BaseSalary(
                currency="USD",
                value=SalaryValue(
                    minValue=float(min_value),
                    maxValue=float(max_value),
                    unitText=unit_text,
                ),
            ),
            requirements=list(requirements),
            date_posted=posted if created else existing.date_posted,
            valid_through=valid_through,
            target_start_date=target_start_date,
            description=description,
        )
        proposed = self.config.model_dump()
        proposed["openings"][reference] = candidate.model_dump()
        validated = MainModel(**proposed)
        self.config = validated
        return self._opening_record(self.config.openings[reference], created)

    # -- profile and resume tools ------------------------------------------

    @tool
    def get_candidate_profile(self) -> dict:
        """Read the signed-in candidate's account, current versions and version index.

        Returns:
            candidate_reference, contact details, account_status, created_at, the current
            resume version content, the current preference version record (null when none),
            the pending resume draft (null when none) and index lists resume_versions and
            preference_versions newest first.
        """
        account = self.config.candidate
        current_resume = self.config.resume_versions.get(
            str(account.current_resume_version)
        )
        current_preferences = None
        if account.current_preference_version is not None:
            stored = self.config.preference_versions.get(
                str(account.current_preference_version)
            )
            if stored is not None:
                current_preferences = self._preference_full(stored)
        resume_versions = sorted(
            self.config.resume_versions.values(), key=lambda item: item.version, reverse=True
        )
        preference_versions = sorted(
            self.config.preference_versions.values(),
            key=lambda item: item.version,
            reverse=True,
        )
        draft = self.config.resume_draft
        return {
            "candidate_reference": account.candidate_reference,
            "full_name": account.full_name,
            "email": account.email,
            "phone": account.phone,
            "location": account.location,
            "account_status": account.account_status,
            "created_at": account.created_at,
            "current_resume_version": account.current_resume_version,
            "current_preference_version": account.current_preference_version,
            "current_resume": (
                self._resume_full(current_resume) if current_resume is not None else None
            ),
            "current_preferences": current_preferences,
            "resume_draft": (
                {
                    "candidate_reference": draft.candidate_reference,
                    "based_on_version": draft.based_on_version,
                    "updated_at": draft.updated_at,
                    "content": draft.content.model_dump(),
                }
                if draft is not None
                else None
            ),
            "resume_versions": [
                self._resume_row(item, include_content=False) for item in resume_versions
            ],
            "preference_versions": [
                self._preference_row(item) for item in preference_versions
            ],
        }

    @tool
    def save_resume_draft(
        self,
        basics: Optional[Dict[str, object]] = None,
        work: Optional[List[Dict[str, object]]] = None,
        skills: Optional[List[str]] = None,
        certificates: Optional[List[Dict[str, object]]] = None,
        education: Optional[List[Dict[str, object]]] = None,
    ) -> dict:
        """Create or update the unsent resume draft before publishing an immutable version.

        The first save starts the draft from the current published resume version. Every
        supplied section replaces that whole section; sections you omit keep their current
        draft value. No published version, account pointer or application is changed.

        Args:
            basics: {name, label, email, phone, location}.
            work: [{employer, title, start_date (YYYY-MM), end_date (YYYY-MM or null)}].
            skills: Array of skill strings.
            certificates: [{name, issuer, date (YYYY-MM-DD), expires (YYYY-MM-DD or null)}];
                the food-handler card is recorded here.
            education: [{institution, credential, date (YYYY-MM-DD)}].

        Returns:
            The draft with candidate_reference, based_on_version, updated_at and the full
            content; publish_resume_version turns it into the next numbered version.
        """
        account = self.config.candidate
        if account.account_status != "active":
            return _error(
                "account_inactive",
                "Only an active candidate account can change a resume draft.",
                None,
            )
        draft = self.config.resume_draft
        if draft is None:
            current = self.config.resume_versions.get(str(account.current_resume_version))
            if current is None:
                return _error(
                    "resume_version_not_found",
                    f"Resume version {account.current_resume_version} is missing.",
                    None,
                )
            draft = ResumeDraft(
                candidate_reference=account.candidate_reference,
                based_on_version=current.version,
                content=current.content.model_copy(deep=True),
                updated_at=self._now(),
            )
        content = draft.content.model_copy(deep=True)
        if basics is not None:
            parsed_basics = self._validate_basics(basics)
            if isinstance(parsed_basics, dict):
                return parsed_basics
            content.basics = parsed_basics
        if work is not None:
            parsed_work = self._validate_work(work)
            if isinstance(parsed_work, dict):
                return parsed_work
            content.work = parsed_work
        if skills is not None:
            parsed_skills = self._validate_skills(skills)
            if isinstance(parsed_skills, dict):
                return parsed_skills
            content.skills = parsed_skills
        if certificates is not None:
            parsed_certificates = self._validate_certificates(certificates)
            if isinstance(parsed_certificates, dict):
                return parsed_certificates
            content.certificates = parsed_certificates
        if education is not None:
            parsed_education = self._validate_education(education)
            if isinstance(parsed_education, dict):
                return parsed_education
            content.education = parsed_education
        updated = ResumeDraft(
            candidate_reference=draft.candidate_reference,
            based_on_version=draft.based_on_version,
            content=content,
            updated_at=self._now(),
        )
        proposed = self.config.model_dump()
        proposed["resume_draft"] = updated.model_dump()
        self.config = MainModel(**proposed)
        stored = self.config.resume_draft
        return {
            "candidate_reference": stored.candidate_reference,
            "based_on_version": stored.based_on_version,
            "updated_at": stored.updated_at,
            "content": stored.content.model_dump(),
        }

    @tool
    def discard_resume_draft(self) -> dict:
        """Throw away the unsent resume draft so a mistaken edit is never published.

        Published versions, the account pointer and every application stay untouched.

        Returns:
            candidate_reference, draft_discarded true and the unchanged
            current_resume_version.
        """
        if self.config.resume_draft is None:
            return _error(
                "no_resume_draft", "There is no resume draft to discard.", None
            )
        proposed = self.config.model_dump()
        proposed["resume_draft"] = None
        self.config = MainModel(**proposed)
        return {
            "candidate_reference": self.config.candidate.candidate_reference,
            "draft_discarded": True,
            "current_resume_version": self.config.candidate.current_resume_version,
        }

    @tool
    def publish_resume_version(self, change_reason: str) -> dict:
        """Publish the pending resume draft as the next immutable numbered resume version.

        Earlier versions are never edited, and applications that cite an earlier version keep
        citing it; only the account's current_resume_version pointer advances.

        Args:
            change_reason: Why the version exists, 1-200 characters, e.g. 'Added current
                food-handler card'.

        Returns:
            The new version record with version, created_at, change_reason,
            supersedes_version, current_resume_version and the full content.
        """
        draft = self.config.resume_draft
        if draft is None:
            return _error(
                "no_resume_draft",
                "Create a resume draft before publishing a version.",
                None,
            )
        if (
            not isinstance(change_reason, str)
            or not change_reason.strip()
            or len(change_reason) > 200
        ):
            return _error(
                "invalid_parameter",
                "change_reason must be 1-200 characters and not blank.",
                "change_reason",
            )
        account = self.config.candidate
        previous = account.current_resume_version
        version = ResumeVersion(
            candidate_reference=account.candidate_reference,
            version=previous + 1,
            created_at=self._now(),
            change_reason=change_reason,
            supersedes_version=previous,
            content=draft.content.model_copy(deep=True),
        )
        proposed = self.config.model_dump()
        proposed["resume_versions"][str(version.version)] = version.model_dump()
        proposed["candidate"]["current_resume_version"] = version.version
        proposed["resume_draft"] = None
        validated = MainModel(**proposed)
        self.config = validated
        stored = self.config.resume_versions[str(version.version)]
        payload = self._resume_full(stored)
        payload["candidate_reference"] = stored.candidate_reference
        payload["current_resume_version"] = self.config.candidate.current_resume_version
        return payload

    @tool
    def list_resume_versions(
        self, include_content: bool = False, limit: int = 20, offset: int = 0
    ) -> dict:
        """List every resume version the candidate has published, newest first.

        Args:
            include_content: Include each version's full content in the rows; defaults to
                false.
            limit: Page size, 1-50; defaults to 20.
            offset: Number of versions to skip; defaults to 0.

        Returns:
            versions[] with version, created_at, change_reason, supersedes_version and
            is_current, plus meta{total, limit, offset}.
        """
        if not _is_int(limit) or limit < 1 or limit > 50:
            return _error("invalid_parameter", "limit must be between 1 and 50.", "limit")
        if not _is_int(offset) or offset < 0:
            return _error("invalid_parameter", "offset must be 0 or greater.", "offset")
        if not isinstance(include_content, bool):
            return _error(
                "invalid_parameter",
                "include_content must be true or false.",
                "include_content",
            )
        rows = sorted(
            self.config.resume_versions.values(), key=lambda item: item.version, reverse=True
        )
        total = len(rows)
        page = rows[offset : offset + limit]
        return {
            "versions": [self._resume_row(item, include_content) for item in page],
            "meta": {"total": total, "limit": limit, "offset": offset},
        }

    # -- preference tools ---------------------------------------------------

    @tool
    def record_preferences(
        self,
        change_reason: str,
        desired_shift: Optional[DesiredShift] = None,
        max_commute_minutes: Optional[int] = None,
        min_hourly_rate: Optional[Dict[str, object]] = None,
        contact_method: Optional[ContactMethod] = None,
    ) -> dict:
        """Record a new immutable preference version from explicit keys.

        Version 1 is created when no version exists, otherwise the next version supersedes
        the prior one. Supplied keys are stored exactly as given and omitted keys stay
        unknown (null), never inherited. Recording is allowed at any time, including after an
        offer is extended, and never rewrites an application's cited version.

        Args:
            change_reason: Why the version exists, 1-200 characters, e.g. 'Initial
                preferences'.
            desired_shift: 'day' or 'evening'; omit to leave unknown.
            max_commute_minutes: Maximum one-way commute in whole minutes, 0 or greater;
                omit to leave unknown.
            min_hourly_rate: {amount (number 0 or greater), currency: 'USD', unit: 'HOUR'};
                omit to leave unknown.
            contact_method: 'text', 'email' or 'phone'; omit to leave unknown.

        Returns:
            The stored version with version, created_at, change_reason,
            supersedes_version, preferences and current_preference_version.
        """
        if (
            not isinstance(change_reason, str)
            or not change_reason.strip()
            or len(change_reason) > 200
        ):
            return _error(
                "invalid_parameter",
                "change_reason must be 1-200 characters and not blank.",
                "change_reason",
            )
        if self.config.candidate.account_status != "active":
            return _error(
                "account_inactive",
                "Only an active candidate account can record preferences.",
                None,
            )
        supplied = False
        if desired_shift is not None:
            supplied = True
            if not isinstance(desired_shift, str) or desired_shift not in (
                "day",
                "evening",
            ):
                return _error(
                    "invalid_parameter",
                    "desired_shift must be one of day, evening.",
                    "desired_shift",
                )
        if max_commute_minutes is not None:
            supplied = True
            if not _is_int(max_commute_minutes) or max_commute_minutes < 0:
                return _error(
                    "invalid_parameter",
                    "max_commute_minutes must be an integer of 0 or greater.",
                    "max_commute_minutes",
                )
        parsed_rate: Optional[MinHourlyRate] = None
        if min_hourly_rate is not None:
            supplied = True
            if not isinstance(min_hourly_rate, dict):
                return _error(
                    "invalid_parameter",
                    "min_hourly_rate must be an object {amount, currency, unit}.",
                    "min_hourly_rate",
                )
            amount = min_hourly_rate.get("amount")
            rate_currency = min_hourly_rate.get("currency")
            rate_unit = min_hourly_rate.get("unit")
            if (
                not _is_number(amount)
                or not math.isfinite(float(amount))
                or amount < 0
            ):
                return _error(
                    "invalid_parameter",
                    "min_hourly_rate.amount must be a finite number of 0 or greater.",
                    "min_hourly_rate",
                )
            if rate_currency != "USD":
                return _error(
                    "invalid_parameter",
                    "min_hourly_rate.currency must be 'USD'.",
                    "min_hourly_rate",
                )
            if rate_unit != "HOUR":
                return _error(
                    "invalid_parameter",
                    "min_hourly_rate.unit must be 'HOUR'.",
                    "min_hourly_rate",
                )
            parsed_rate = MinHourlyRate(amount=float(amount))
        if contact_method is not None:
            supplied = True
            if not isinstance(contact_method, str) or contact_method not in (
                "text",
                "email",
                "phone",
            ):
                return _error(
                    "invalid_parameter",
                    "contact_method must be one of text, email, phone.",
                    "contact_method",
                )
        if not supplied:
            return _error(
                "invalid_parameter",
                "Supply at least one of desired_shift, max_commute_minutes, "
                "min_hourly_rate or contact_method.",
                None,
            )
        account = self.config.candidate
        previous = account.current_preference_version
        version = PreferenceVersion(
            candidate_reference=account.candidate_reference,
            version=(previous or 0) + 1,
            created_at=self._now(),
            change_reason=change_reason,
            supersedes_version=previous,
            desired_shift=desired_shift,
            max_commute_minutes=max_commute_minutes,
            min_hourly_rate=parsed_rate,
            contact_method=contact_method,
        )
        proposed = self.config.model_dump()
        proposed["preference_versions"][str(version.version)] = version.model_dump()
        proposed["candidate"]["current_preference_version"] = version.version
        validated = MainModel(**proposed)
        self.config = validated
        stored = self.config.preference_versions[str(version.version)]
        payload = self._preference_full(stored)
        payload["candidate_reference"] = stored.candidate_reference
        payload["current_preference_version"] = (
            self.config.candidate.current_preference_version
        )
        return payload

    @tool
    def get_preferences(self, version: Optional[int] = None) -> dict:
        """Read the current preference version, or one specific prior version.

        Args:
            version: Preference version number to read; omit to read the current version.

        Returns:
            candidate_reference, current_preference_version and preferences (the requested
            version record, or null when no preferences have been recorded yet).
        """
        if version is not None and (not _is_int(version) or version < 1):
            return _error(
                "invalid_parameter",
                "version must be an integer of at least 1.",
                "version",
            )
        account = self.config.candidate
        if version is None:
            current = account.current_preference_version
            if current is None:
                return {
                    "candidate_reference": account.candidate_reference,
                    "current_preference_version": None,
                    "preferences": None,
                }
            stored = self.config.preference_versions.get(str(current))
            if stored is None:
                return {
                    "candidate_reference": account.candidate_reference,
                    "current_preference_version": None,
                    "preferences": None,
                }
            return {
                "candidate_reference": account.candidate_reference,
                "current_preference_version": current,
                "preferences": self._preference_full(stored),
            }
        stored = self.config.preference_versions.get(str(version))
        if stored is None:
            return _error(
                "preference_version_not_found",
                f"No preference version {version} exists for this candidate.",
                "version",
            )
        return {
            "candidate_reference": account.candidate_reference,
            "current_preference_version": account.current_preference_version,
            "preferences": self._preference_full(stored),
        }

    @tool
    def list_preference_versions(self, limit: int = 20, offset: int = 0) -> dict:
        """List the candidate's whole preference history, newest version first.

        Args:
            limit: Page size, 1-50; defaults to 20.
            offset: Number of versions to skip; defaults to 0.

        Returns:
            versions[] with version, created_at, change_reason, supersedes_version and
            preferences, plus meta{total, limit, offset}; an empty history returns total 0.
        """
        if not _is_int(limit) or limit < 1 or limit > 50:
            return _error("invalid_parameter", "limit must be between 1 and 50.", "limit")
        if not _is_int(offset) or offset < 0:
            return _error("invalid_parameter", "offset must be 0 or greater.", "offset")
        rows = sorted(
            self.config.preference_versions.values(),
            key=lambda item: item.version,
            reverse=True,
        )
        total = len(rows)
        page = rows[offset : offset + limit]
        return {
            "versions": [self._preference_row(item) for item in page],
            "meta": {"total": total, "limit": limit, "offset": offset},
        }

    # -- application tools --------------------------------------------------

    @tool
    def submit_application(
        self,
        opening_reference: str,
        resume_version: int,
        preference_version: Optional[int] = None,
    ) -> dict:
        """Submit the candidate's one application to a published, still-accepting opening.

        The opening must be published and inside its validity window, the cited versions must
        belong to this candidate, and the candidate must have no existing application for
        that opening, including a withdrawn one.

        Args:
            opening_reference: Opening to apply to, from search_openings or get_opening.
            resume_version: Published resume version number being submitted.
            preference_version: Recorded preference version number being submitted;
                required once any preference version exists, otherwise omitted.

        Returns:
            The application with application_reference, requisition_reference,
            submitted_resume_version, submitted_preference_version, submitted_at and
            status_label 'submitted' - the values the recruiter records in ApplicationDesk.
        """
        if not isinstance(opening_reference, str):
            return _error(
                "invalid_parameter",
                "opening_reference must be a string.",
                "opening_reference",
            )
        if not _is_int(resume_version) or resume_version < 1:
            return _error(
                "invalid_parameter",
                "resume_version must be an integer of at least 1.",
                "resume_version",
            )
        if preference_version is not None and (
            not _is_int(preference_version) or preference_version < 1
        ):
            return _error(
                "invalid_parameter",
                "preference_version must be an integer of at least 1.",
                "preference_version",
            )
        account = self.config.candidate
        if account.account_status != "active":
            return _error(
                "account_inactive",
                "Only an active candidate account can submit an application.",
                None,
            )
        opening = self.config.openings.get(opening_reference)
        if opening is None:
            return _error(
                "opening_not_found",
                f"No opening matches {opening_reference}.",
                "opening_reference",
            )
        if not self._accepting(opening):
            return _error(
                "opening_not_accepting",
                f"Opening {opening_reference} is no longer accepting applications.",
                "opening_reference",
            )
        if self._application_for_opening(opening_reference) is not None:
            return _error(
                "duplicate_application",
                f"An application already exists for opening {opening_reference}; one "
                f"application per opening is allowed, even after withdrawal.",
                "opening_reference",
            )
        if str(resume_version) not in self.config.resume_versions:
            return _error(
                "resume_version_not_found",
                f"No resume version {resume_version} exists for this candidate.",
                "resume_version",
            )
        if preference_version is not None and str(
            preference_version
        ) not in self.config.preference_versions:
            return _error(
                "preference_version_not_found",
                f"No preference version {preference_version} exists for this candidate.",
                "preference_version",
            )
        if account.current_preference_version is not None and preference_version is None:
            return _error(
                "invalid_parameter",
                f"preference_version is required because preference version "
                f"{account.current_preference_version} exists; cite the version submitted.",
                "preference_version",
            )
        reference = self._next_application_reference()
        stamp = self._now()
        application = Application(
            application_reference=reference,
            candidate_reference=account.candidate_reference,
            opening_reference=opening.opening_reference,
            requisition_reference=opening.requisition_reference,
            submitted_requisition_version=opening.released_version,
            submitted_resume_version=resume_version,
            submitted_preference_version=preference_version,
            submitted_at=stamp,
            status_label="submitted",
            status_updated_at=stamp,
            closed_reason=None,
            withdrawal=None,
        )
        proposed = self.config.model_dump()
        proposed["applications"][reference] = application.model_dump()
        proposed["application_seq"] = int(reference[4:])
        validated = MainModel(**proposed)
        self.config = validated
        return self._application_submitted(self.config.applications[reference])

    @tool
    def withdraw_application(
        self, application_reference: str, reason_code: WithdrawalReason
    ) -> dict:
        """Withdraw the candidate's own application before an offer is accepted.

        Allowed only while the status label is submitted, screening, interview scheduled or
        offer extended. Withdrawal sets the label 'closed' with reason 'withdrawn by
        candidate' and is terminal: the opening slot is not freed and the same opening cannot
        be applied to again.

        Args:
            application_reference: The candidate's own application, e.g. APP-3107.
            reason_code: One of 'accepted other offer', 'schedule changed', 'pay below
                expectation', 'no longer interested', 'other'.

        Returns:
            The closed application with status_label 'closed', closed_reason, the withdrawal
            record {withdrawn_at, reason_code, withdrawn_by} and status_updated_at.
        """
        if not isinstance(application_reference, str):
            return _error(
                "invalid_parameter",
                "application_reference must be a string.",
                "application_reference",
            )
        if not isinstance(reason_code, str) or reason_code not in WITHDRAWAL_REASONS:
            return _error(
                "invalid_parameter",
                f"reason_code must be one of {', '.join(WITHDRAWAL_REASONS)}.",
                "reason_code",
            )
        application = self._own_application(application_reference)
        if application is None:
            return _error(
                "application_not_found",
                f"No application matches {application_reference} for this account.",
                "application_reference",
            )
        if self.config.candidate.account_status != "active":
            return _error(
                "account_inactive",
                "Only an active candidate account can withdraw an application.",
                None,
            )
        if application.status_label in ("hired", "closed"):
            return _error(
                "withdrawal_not_allowed",
                f"Application {application_reference} has status "
                f"'{application.status_label}' and can no longer be withdrawn.",
                "application_reference",
            )
        stamp = self._now()
        updated = application.model_copy(
            update={
                "status_label": "closed",
                "status_updated_at": stamp,
                "closed_reason": "withdrawn by candidate",
                "withdrawal": Withdrawal(
                    withdrawn_at=stamp, reason_code=reason_code, withdrawn_by="candidate"
                ),
            }
        )
        proposed = self.config.model_dump()
        proposed["applications"][application_reference] = updated.model_dump()
        validated = MainModel(**proposed)
        self.config = validated
        return self._application_submitted(self.config.applications[application_reference])

    @tool
    def get_application(self, application_reference: str) -> dict:
        """Read one of the candidate's own applications with its public-safe status label.

        Only public-safe fields are returned: no panel notes, offer terms, pay or peer-internal
        identifiers. A reference that does not belong to this account fails lookup exactly
        like an unknown reference.

        Args:
            application_reference: The candidate's own application, e.g. APP-3107.

        Returns:
            The application with opening_title, employer_name, requisition_reference, cited
            versions, current_preference_version, status_label, status_updated_at,
            closed_reason and withdrawal.
        """
        if not isinstance(application_reference, str):
            return _error(
                "invalid_parameter",
                "application_reference must be a string.",
                "application_reference",
            )
        application = self._own_application(application_reference)
        if application is None:
            return _error(
                "application_not_found",
                f"No application matches {application_reference} for this account.",
                "application_reference",
            )
        return self._application_full(application)

    @tool
    def list_my_applications(
        self,
        status_label: Optional[StatusLabel] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List the candidate's own applications, newest submission first.

        Args:
            status_label: Exact label filter from get_reference_data; omit for all
                applications.
            limit: Page size, 1-50; defaults to 20.
            offset: Number of applications to skip; defaults to 0.

        Returns:
            applications[] with application_reference, opening and employer context, cited
            versions, status_label, status_updated_at and closed_reason, plus
            meta{total, limit, offset}.
        """
        if status_label is not None and (
            not isinstance(status_label, str) or status_label not in STATUS_LABELS
        ):
            return _error(
                "invalid_parameter",
                f"status_label must be one of {', '.join(STATUS_LABELS)}.",
                "status_label",
            )
        if not _is_int(limit) or limit < 1 or limit > 50:
            return _error("invalid_parameter", "limit must be between 1 and 50.", "limit")
        if not _is_int(offset) or offset < 0:
            return _error("invalid_parameter", "offset must be 0 or greater.", "offset")
        rows = [
            app
            for app in self.config.applications.values()
            if app.candidate_reference == self.config.candidate.candidate_reference
            and (status_label is None or app.status_label == status_label)
        ]
        rows.sort(key=lambda app: app.application_reference)
        rows.sort(key=lambda app: app.submitted_at, reverse=True)
        total = len(rows)
        page = rows[offset : offset + limit]
        return {
            "applications": [self._application_row(app) for app in page],
            "meta": {"total": total, "limit": limit, "offset": offset},
        }

    # -- platform-side status mirror ---------------------------------------

    @tool
    def ingest_status_notice(
        self,
        application_reference: str,
        source_desk: SourceDesk,
        status_label: StatusLabel,
        public_reason: Optional[PeerClosedReason] = None,
    ) -> dict:
        """Board-side ingestion of a peer desk's public-safe status notice for one application.

        This is a platform operation, not a candidate capability, and carries labels only.
        Labels advance strictly forward (submitted, screening, interview scheduled, offer
        extended, hired); an equal or earlier label is retained unapplied as stale or
        duplicate. A 'closed' notice closes any non-hired application, and after 'hired' only
        'closed' with public_reason 'offer withdrawn' applies.

        Args:
            application_reference: Application the peer notice is keyed to, e.g. APP-3107.
            source_desk: Peer desk that published the notice: ApplicationDesk, InterviewDesk
                or PlacementDesk.
            status_label: Reported label from the closed set in get_reference_data.
            public_reason: Required when status_label is 'closed': 'offer withdrawn', 'not
                selected' or 'opening closed'; must be omitted otherwise.

        Returns:
            The stored notice with notice_reference, applied, ignored_reason and
            application_status_label; an unapplied notice is still retained and readable.
        """
        if not isinstance(application_reference, str):
            return _error(
                "invalid_parameter",
                "application_reference must be a string.",
                "application_reference",
            )
        if not isinstance(source_desk, str) or source_desk not in SOURCE_DESKS:
            return _error(
                "invalid_parameter",
                f"source_desk must be one of {', '.join(SOURCE_DESKS)}.",
                "source_desk",
            )
        if not isinstance(status_label, str) or status_label not in STATUS_LABELS:
            return _error(
                "invalid_parameter",
                f"status_label must be one of {', '.join(STATUS_LABELS)}.",
                "status_label",
            )
        if status_label == "closed":
            if public_reason is None:
                return _error(
                    "invalid_parameter",
                    f"public_reason is required when status_label is 'closed'; accepted "
                    f"values are {', '.join(PEER_CLOSED_REASONS)}.",
                    "public_reason",
                )
            if (
                not isinstance(public_reason, str)
                or public_reason not in PEER_CLOSED_REASONS
            ):
                return _error(
                    "invalid_parameter",
                    f"public_reason must be one of {', '.join(PEER_CLOSED_REASONS)}.",
                    "public_reason",
                )
        elif public_reason is not None:
            return _error(
                "invalid_parameter",
                "public_reason must be omitted unless status_label is 'closed'.",
                "public_reason",
            )
        application = self.config.applications.get(application_reference)
        if application is None:
            return _error(
                "application_not_found",
                f"No application matches {application_reference}.",
                "application_reference",
            )

        current = application.status_label
        applied = False
        ignored_reason: Optional[str] = None
        new_label = current
        new_reason: Optional[str] = application.closed_reason
        if status_label == "closed":
            if current == "closed":
                ignored_reason = "application already closed"
            elif current == "hired" and public_reason != "offer withdrawn":
                ignored_reason = "closed after hired"
            else:
                applied = True
                new_label = "closed"
                new_reason = public_reason
        elif current == "closed":
            ignored_reason = "application already closed"
        elif current == "hired":
            ignored_reason = "stale or duplicate label"
        elif FORWARD_ORDER[status_label] > FORWARD_ORDER[current]:
            applied = True
            new_label = status_label
            new_reason = None
        else:
            ignored_reason = "stale or duplicate label"

        stamp = self._now()
        notice_reference = self._next_notice_reference()
        notice = ApplicationStatusNotice(
            notice_reference=notice_reference,
            application_reference=application_reference,
            source_desk=source_desk,
            status_label=status_label,
            public_reason=public_reason,
            received_at=stamp,
            applied=applied,
            ignored_reason=ignored_reason,
        )
        proposed = self.config.model_dump()
        proposed["notices"][notice_reference] = notice.model_dump()
        proposed["notice_seq"] = int(notice_reference[4:])
        if applied:
            proposed["applications"][application_reference]["status_label"] = new_label
            proposed["applications"][application_reference]["status_updated_at"] = stamp
            proposed["applications"][application_reference]["closed_reason"] = new_reason
        validated = MainModel(**proposed)
        self.config = validated
        stored = self.config.notices[notice_reference]
        return {
            "notice_reference": stored.notice_reference,
            "application_reference": stored.application_reference,
            "source_desk": stored.source_desk,
            "status_label": stored.status_label,
            "public_reason": stored.public_reason,
            "received_at": stored.received_at,
            "applied": stored.applied,
            "ignored_reason": stored.ignored_reason,
            "application_status_label": self.config.applications[
                application_reference
            ].status_label,
        }

    @tool
    def list_status_notices(
        self,
        application_reference: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """Read the status notices recorded for the candidate's own applications.

        Args:
            application_reference: Restrict to one of the candidate's own applications;
                omit for all of her applications.
            limit: Page size, 1-50; defaults to 20.
            offset: Number of notices to skip; defaults to 0.

        Returns:
            notices[] newest first with notice_reference, application_reference,
            source_desk, status_label, public_reason, received_at, applied and
            ignored_reason, plus meta{total, limit, offset}.
        """
        if not _is_int(limit) or limit < 1 or limit > 50:
            return _error("invalid_parameter", "limit must be between 1 and 50.", "limit")
        if not _is_int(offset) or offset < 0:
            return _error("invalid_parameter", "offset must be 0 or greater.", "offset")
        if application_reference is not None:
            if not isinstance(application_reference, str):
                return _error(
                    "invalid_parameter",
                    "application_reference must be a string.",
                    "application_reference",
                )
            if self._own_application(application_reference) is None:
                return _error(
                    "application_not_found",
                    f"No application matches {application_reference} for this account.",
                    "application_reference",
                )
        own = {
            app.application_reference
            for app in self.config.applications.values()
            if app.candidate_reference == self.config.candidate.candidate_reference
        }
        rows = [
            notice
            for notice in self.config.notices.values()
            if notice.application_reference in own
            and (
                application_reference is None
                or notice.application_reference == application_reference
            )
        ]
        rows.sort(key=lambda notice: notice.notice_reference)
        rows.sort(key=lambda notice: notice.received_at, reverse=True)
        total = len(rows)
        page = rows[offset : offset + limit]
        return {
            "notices": [
                {
                    "notice_reference": notice.notice_reference,
                    "application_reference": notice.application_reference,
                    "source_desk": notice.source_desk,
                    "status_label": notice.status_label,
                    "public_reason": notice.public_reason,
                    "received_at": notice.received_at,
                    "applied": notice.applied,
                    "ignored_reason": notice.ignored_reason,
                }
                for notice in page
            ],
            "meta": {"total": total, "limit": limit, "offset": offset},
        }


TOOL_CLASS = OpeningBoard
