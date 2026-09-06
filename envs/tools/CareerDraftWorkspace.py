"""Career Draft Workspace.

Single-profile career document workspace: one JSON Resume profile drives
ATS-friendly resume documents from a template catalog, LinkedIn profile drafts
with real character limits, LinkedIn post drafts mirroring the Posts API
lifecycle, and Jobscan-style ATS reports.
"""

import datetime
import json
import re
from typing import Dict, List, Optional, Union

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Reference data (shipped, read-only)
# ---------------------------------------------------------------------------

EHR_SYSTEMS = [
    "Epic Systems", "Epic", "Cerner (Oracle Health)", "Cerner", "MEDITECH",
    "Allscripts", "athenahealth", "eClinicalWorks", "NextGen", "McKesson",
    "Practice Fusion", "Kareo", "PatientKeeper", "Health Information Exchange (HIE)",
    "HIE", "EHR", "EMR",
]

COMPLIANCE_FRAMEWORKS = [
    "HIPAA", "HITECH Act", "Joint Commission (TJC)", "Joint Commission", "NCQA",
    "AAAHC", "DNV Healthcare", "CMS", "Medicare", "Medicaid", "EMTALA", "OSHA",
    "MIPS", "ICD-10", "CPT Coding",
]

CLINIC_OPS_KEYWORDS = [
    "Clinical Operations", "Clinic Operations", "Patient Flow", "Capacity Planning",
    "Throughput Optimization", "Length of Stay", "Patient Access", "Same-Day Scheduling",
    "Referral Management", "FTE Management", "Workforce Planning", "Staff Scheduling",
    "Credentialing", "Revenue Cycle Management", "Denial Management", "Prior Authorization",
]

BUDGET_FINANCE_KEYWORDS = [
    "Budget Management", "Operating Budget", "Capital Budget", "P&L Management",
    "Cost Containment", "Cost Per Case", "Variance Analysis", "Financial Forecasting",
    "Accounts Receivable", "Payer Mix Analysis", "Benchmarking", "Capital Planning",
]

STAFF_WELLNESS_KEYWORDS = [
    "Employee Engagement", "Staff Retention", "Turnover Reduction", "Team Building",
    "Performance Management", "Succession Planning", "Mentoring", "Culture Transformation",
    "Organizational Development", "Talent Management", "Retention Strategies",
    "Recognition Programs",
]

LEADERSHIP_COMPETENCIES = [
    "Strategic Planning", "Multi-Site Operations", "Change Management",
    "Cross-Functional Leadership", "Physician Relations", "Stakeholder Management",
    "Board Reporting", "System Integration", "Merger Integration",
    "Value-Based Care Transformation", "Population Health", "C-Suite Presentations",
]

CERTIFICATIONS = [
    "FACHE", "CMM", "CPHQ", "CHAP", "Lean Six Sigma (Green Belt)",
    "Lean Six Sigma (Black Belt)", "Lean Six Sigma", "PMP", "CRCR", "CPHIMS", "CHCIO",
]

LEADERSHIP_VERBS = [
    "Led", "Directed", "Drove", "Spearheaded", "Orchestrated", "Optimized",
    "Streamlined", "Transformed", "Scaled", "Standardized", "Implemented",
    "Launched", "Revitalized", "Championed", "Aligned", "Mentored", "Negotiated",
    "Reduced", "Improved", "Increased",
]

WEAK_VERBS = {
    "managed": "Led",
    "handled": "Directed",
    "oversaw": "Orchestrated",
    "worked on": "Drove",
    "helped": "Championed",
    "assisted": "Supported",
    "responsible for": "Owned",
    "did": "Implemented",
    "made": "Created",
    "took part in": "Contributed to",
}

LINKEDIN_HASHTAGS = [
    "#HealthcareLeadership", "#ClinicOperations", "#EHR", "#RevenueCycleManagement",
    "#StaffWellness", "#AmbulatoryCare", "#ValueBasedCare", "#HealthcareManagement",
    "#OperationsLeadership", "#RegionalLeadership", "#QualityImprovement",
    "#PatientExperience",
]

ATS_FONTS = [
    "Calibri", "Cambria", "Georgia", "Arial", "Helvetica", "Times New Roman",
    "Garamond", "Tahoma", "Verdana",
]

KEYWORD_CATEGORIES = {
    "ehr": EHR_SYSTEMS,
    "compliance": COMPLIANCE_FRAMEWORKS,
    "clinic_ops": CLINIC_OPS_KEYWORDS,
    "budget": BUDGET_FINANCE_KEYWORDS,
    "staff_wellness": STAFF_WELLNESS_KEYWORDS,
    "leadership": LEADERSHIP_COMPETENCIES,
    "certifications": CERTIFICATIONS,
}


def _dedup_list(items):
    seen = []
    for item in items:
        if item not in seen:
            seen.append(item)
    return seen


ALL_KEYWORDS = _dedup_list(
    [kw for kws in KEYWORD_CATEGORIES.values() for kw in kws]
)

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _valid_date(value):
    if not isinstance(value, str) or not _DATE_RE.match(value):
        return False
    try:
        datetime.date.fromisoformat(value)
        return True
    except ValueError:
        return False


def _has_metric(value):
    return bool(re.search(r"\d|%|\$", value))


def _contains_keyword(text, kw):
    if not kw or not text:
        return False
    pattern = re.compile(r"(?<!\w)" + re.escape(kw) + r"(?!\w)", re.IGNORECASE)
    return bool(pattern.search(text))


def _count_keyword(text, kw):
    if not kw or not text:
        return 0
    pattern = re.compile(r"(?<!\w)" + re.escape(kw) + r"(?!\w)", re.IGNORECASE)
    return len(pattern.findall(text))


def _check_dates(start, end):
    if start and not _valid_date(start):
        return "startDate must be YYYY-MM-DD"
    if end and not _valid_date(end):
        return "endDate must be YYYY-MM-DD or blank"
    if start and end and end < start:
        return "endDate must be >= startDate"
    return None


class _FieldLengthError(Exception):
    """Raised when a LinkedIn text field exceeds its real character limit."""


# ---------------------------------------------------------------------------
# Database schema — Pydantic v2 models
# ---------------------------------------------------------------------------


class BasicsLocation(BaseModel):
    """JSON Resume basics.location object."""

    address: str = Field(default="", description="Street address")
    postalCode: str = Field(default="", description="Postal code")
    city: str = Field(default="", description="City")
    countryCode: str = Field(default="", description="ISO country code")
    region: str = Field(default="", description="State or region")


class BasicsProfile(BaseModel):
    """JSON Resume basics.profiles entry."""

    network: str = Field(default="", description="Network name (e.g. LinkedIn)")
    username: str = Field(default="", description="Username on the network")
    url: str = Field(default="", description="Profile URL")


class Basics(BaseModel):
    """JSON Resume basics object."""

    name: str = Field(default="", description="Person's name (required at creation)")
    label: str = Field(default="", description="Headline/title line")
    image: str = Field(default="", description="Profile image URL")
    email: str = Field(default="", description="Email address")
    phone: str = Field(default="", description="Phone number")
    url: str = Field(default="", description="Personal URL")
    summary: str = Field(default="", description="Professional summary paragraph")
    location: BasicsLocation = Field(default_factory=BasicsLocation, description="Location object")
    profiles: List[BasicsProfile] = Field(default_factory=list, description="Social profile links")


class WorkEntry(BaseModel):
    """JSON Resume work entry enriched with an internal work_id."""

    work_id: str = Field(default="", description="Internal work id")
    name: str = Field(default="", description="Employer name")
    position: str = Field(default="", description="Job title")
    url: str = Field(default="", description="Employer or role URL")
    startDate: str = Field(default="", description="Start date YYYY-MM-DD")
    endDate: str = Field(default="", description="End date YYYY-MM-DD or blank for Present")
    summary: str = Field(default="", description="Role summary")
    highlights: List[str] = Field(default_factory=list, description="Role highlights")


class EducationEntry(BaseModel):
    """JSON Resume education entry."""

    institution: str = Field(default="", description="Institution name")
    url: str = Field(default="", description="Institution URL")
    area: str = Field(default="", description="Field of study")
    studyType: str = Field(default="", description="Degree type")
    startDate: str = Field(default="", description="Start date YYYY-MM-DD")
    endDate: str = Field(default="", description="End date YYYY-MM-DD")
    score: str = Field(default="", description="GPA or score")
    courses: List[str] = Field(default_factory=list, description="Relevant courses")


class SkillEntry(BaseModel):
    """JSON Resume skill entry."""

    name: str = Field(default="", description="Skill name")
    level: str = Field(default="", description="Proficiency level")
    keywords: List[str] = Field(default_factory=list, description="Related keywords")


class CertificateEntry(BaseModel):
    """JSON Resume certificate entry."""

    name: str = Field(default="", description="Certificate name")
    date: str = Field(default="", description="Issue date YYYY-MM-DD")
    issuer: str = Field(default="", description="Issuing organization")
    url: str = Field(default="", description="Certificate URL")


class AwardEntry(BaseModel):
    """JSON Resume award entry."""

    title: str = Field(default="", description="Award title")
    date: str = Field(default="", description="Award date YYYY-MM-DD")
    awarder: str = Field(default="", description="Awarding organization")
    summary: str = Field(default="", description="Award summary")


class PublicationEntry(BaseModel):
    """JSON Resume publication entry."""

    name: str = Field(default="", description="Publication name")
    publisher: str = Field(default="", description="Publisher")
    releaseDate: str = Field(default="", description="Release date YYYY-MM-DD")
    url: str = Field(default="", description="Publication URL")
    summary: str = Field(default="", description="Publication summary")


class ReferenceEntry(BaseModel):
    """JSON Resume reference entry."""

    name: str = Field(default="", description="Reference name")
    reference: str = Field(default="", description="Reference text")


class VolunteerEntry(BaseModel):
    """JSON Resume volunteer entry (carried and validated, no dedicated CRUD)."""

    organization: str = Field(default="", description="Organization")
    position: str = Field(default="", description="Volunteer position")
    url: str = Field(default="", description="Organization URL")
    startDate: str = Field(default="", description="Start date YYYY-MM-DD")
    endDate: str = Field(default="", description="End date YYYY-MM-DD")
    summary: str = Field(default="", description="Volunteer summary")
    highlights: List[str] = Field(default_factory=list, description="Highlights")


class LanguageEntry(BaseModel):
    """JSON Resume language entry (carried and validated)."""

    language: str = Field(default="", description="Language name")
    fluency: str = Field(default="", description="Fluency level")


class InterestEntry(BaseModel):
    """JSON Resume interest entry (carried and validated)."""

    name: str = Field(default="", description="Interest name")
    keywords: List[str] = Field(default_factory=list, description="Interest keywords")


class ProjectEntry(BaseModel):
    """JSON Resume project entry (carried and validated)."""

    name: str = Field(default="", description="Project name")
    description: str = Field(default="", description="Project description")
    highlights: List[str] = Field(default_factory=list, description="Highlights")
    keywords: List[str] = Field(default_factory=list, description="Keywords")
    startDate: str = Field(default="", description="Start date YYYY-MM-DD")
    endDate: str = Field(default="", description="End date YYYY-MM-DD")
    url: str = Field(default="", description="Project URL")
    roles: List[str] = Field(default_factory=list, description="Roles")
    entity: str = Field(default="", description="Entity")
    type: str = Field(default="", description="Project type")


class Meta(BaseModel):
    """JSON Resume schema metadata."""

    canonical: str = Field(default="", description="Canonical URL")
    version: str = Field(default="", description="Schema version")
    lastModified: str = Field(default="", description="Last modified date")


class LinkedinWorkspace(BaseModel):
    """LinkedIn drafting sub-object attached to the profile."""

    headline: str = Field(default="", max_length=220, description="LinkedIn headline, max 220 characters")
    about: str = Field(default="", max_length=2600, description="LinkedIn About, max 2,600 characters")
    vanity_name: str = Field(default="", description="Public URL slug")
    person_id: str = Field(default="", description="Person ID used to build urn:li:person:{id}")


class Profile(BaseModel):
    """Canonical career profile (JSON Resume object plus LinkedIn workspace data)."""

    basics: Basics = Field(default_factory=Basics, description="JSON Resume basics")
    work: List[WorkEntry] = Field(default_factory=list, description="Work entries with internal work_ids")
    education: List[EducationEntry] = Field(default_factory=list, description="Education entries")
    skills: List[SkillEntry] = Field(default_factory=list, description="Skills")
    certificates: List[CertificateEntry] = Field(default_factory=list, description="Certificates")
    awards: List[AwardEntry] = Field(default_factory=list, description="Awards")
    publications: List[PublicationEntry] = Field(default_factory=list, description="Publications")
    references: List[ReferenceEntry] = Field(default_factory=list, description="References")
    volunteer: List[VolunteerEntry] = Field(default_factory=list, description="Volunteer entries")
    languages: List[LanguageEntry] = Field(default_factory=list, description="Languages")
    interests: List[InterestEntry] = Field(default_factory=list, description="Interests")
    projects: List[ProjectEntry] = Field(default_factory=list, description="Projects")
    meta: Meta = Field(default_factory=Meta, description="JSON Resume metadata")
    linkedin: LinkedinWorkspace = Field(default_factory=LinkedinWorkspace, description="LinkedIn workspace sub-object")


class TemplateLayout(BaseModel):
    """ATS anatomy of a resume template."""

    columns: int = Field(default=1, ge=1, description="Number of layout columns")
    tables: bool = Field(default=False, description="Whether the layout uses tables")
    fonts: List[str] = Field(default_factory=list, description="Allowed font names")
    body_pt: str = Field(default="10-12", description="Body font size range")
    headers_pt: str = Field(default="14-16", description="Header font size range")


class ResumeTemplate(BaseModel):
    """Read-only ATS-friendly resume template catalog entry."""

    id: str = Field(..., description="Unique template id")
    name: str = Field(..., description="Display name")
    target: str = Field(..., description="Audience: ats, executive, functional, career_change")
    section_order: List[str] = Field(default_factory=list, description="Ordered JSON Resume sections")
    layout: TemplateLayout = Field(..., description="ATS anatomy")
    notes: str = Field(default="", description="Usage guidance")


class ResumeWorkSection(BaseModel):
    """Work entry inside a resume document section."""

    work_id: str = Field(default="", description="Profile work_id reference")
    position: str = Field(default="", description="Job title")
    company: str = Field(default="", description="Company name")
    start_date: str = Field(default="", description="Start date YYYY-MM-DD")
    end_date: str = Field(default="", description="End date YYYY-MM-DD or blank for Present")
    highlights: List[str] = Field(default_factory=list, description="Role highlights")


class ResumeSections(BaseModel):
    """Keyed section content of a resume document."""

    basics: Optional[Dict[str, str]] = Field(default=None, description="Basics section content")
    summary: Optional[str] = Field(default=None, description="Summary section text")
    work: Optional[List[ResumeWorkSection]] = Field(default=None, description="Work section entries")
    education: Optional[List[EducationEntry]] = Field(default=None, description="Education section entries")
    skills: Optional[List[SkillEntry]] = Field(default=None, description="Skills section entries")
    certificates: Optional[List[CertificateEntry]] = Field(default=None, description="Certificates section entries")
    awards: Optional[List[AwardEntry]] = Field(default=None, description="Awards section entries")


class ResumeDocument(BaseModel):
    """Instantiated resume document with Google Docs resource envelope."""

    document_id: str = Field(default="", description="Generated document id, e.g. resume_1")
    title: str = Field(default="", description="Document title")
    template_id: str = Field(default="", description="Template id instantiated")
    revision_id: int = Field(default=1, ge=1, description="Revision counter starting at 1")
    sections: ResumeSections = Field(default_factory=ResumeSections, description="Keyed section content")
    status: str = Field(default="draft", description="draft or complete")
    created_at: int = Field(default=0, ge=0, description="Creation timestamp in epoch ms")
    updated_at: int = Field(default=0, ge=0, description="Last update timestamp in epoch ms")


class LinkedinExperienceEntry(BaseModel):
    """LinkedIn experience draft entry."""

    work_id: str = Field(default="", description="Profile work_id reference")
    title: str = Field(default="", description="Job title")
    company: str = Field(default="", description="Company name")
    start_date: str = Field(default="", description="Start date YYYY-MM-DD")
    end_date: str = Field(default="", description="End date YYYY-MM-DD or blank for Present")
    location: str = Field(default="", description="Optional location")
    description: str = Field(default="", max_length=2000, description="Experience description, max 2,000 characters")


class LinkedinProfileDraft(BaseModel):
    """Side-by-side LinkedIn profile draft validated against real limits."""

    headline: str = Field(default="", max_length=220, description="LinkedIn headline, max 220 characters")
    about: str = Field(default="", max_length=2600, description="LinkedIn About, max 2,600 characters")
    experience: List[LinkedinExperienceEntry] = Field(default_factory=list, description="Per-role experience entries")
    skills: List[str] = Field(default_factory=list, description="LinkedIn skill names, max 50")
    last_checked_at: Optional[int] = Field(default=None, ge=0, description="Epoch ms of last validation run")


class PostDistribution(BaseModel):
    """Posts API distribution object."""

    feedDistribution: str = Field(default="MAIN_FEED", description="Feed distribution")
    targetEntities: List[Dict[str, str]] = Field(default_factory=list, description="Target entities")
    thirdPartyDistributionChannels: List[Dict[str, str]] = Field(default_factory=list, description="Third-party channels")


class PostContentMedia(BaseModel):
    """Posts API content.media object."""

    title: str = Field(default="", description="Media title")
    id: str = Field(default="", description="Media URN")


class PostContentArticle(BaseModel):
    """Posts API content.article object."""

    source: str = Field(default="", description="Article source")
    thumbnail: str = Field(default="", description="Thumbnail URL")
    title: str = Field(default="", max_length=150, description="Article title, max 150 characters")
    description: str = Field(default="", description="Article description")


class PostContent(BaseModel):
    """Posts API optional content object."""

    media: Optional[PostContentMedia] = Field(default=None, description="Media content")
    article: Optional[PostContentArticle] = Field(default=None, description="Article content")


class ReshareContext(BaseModel):
    """Posts API reshare context (unused in this environment)."""

    parent: str = Field(default="", description="Parent post URN")
    root: str = Field(default="", description="Root post URN")


class PostLifecycleInfo(BaseModel):
    """Posts API lifecycleStateInfo object."""

    isEditedByAuthor: bool = Field(default=False, description="Whether the author edited the post")


class LinkedinPost(BaseModel):
    """LinkedIn post draft/published post mirroring the Posts API schema."""

    id: str = Field(default="", description="Local draft id or post URN after publishing")
    author: str = Field(default="", description="Person URN urn:li:person:{id}")
    commentary: str = Field(default="", max_length=3000, description="Post text, max 3,000 characters")
    visibility: str = Field(default="PUBLIC", description="Posts API visibility enum")
    distribution: PostDistribution = Field(default_factory=PostDistribution, description="Feed distribution")
    lifecycle_state: str = Field(default="DRAFT", description="DRAFT, PUBLISH_REQUESTED, PUBLISHED or PUBLISH_FAILED")
    is_reshare_disabled_by_author: bool = Field(default=False, description="Posts API boolean")
    content: Optional[PostContent] = Field(default=None, description="Optional media or article object")
    reshare_context: Optional[ReshareContext] = Field(default=None, description="Reshare context (null here)")
    created_at: int = Field(default=0, ge=0, description="Creation timestamp in epoch ms")
    last_modified_at: int = Field(default=0, ge=0, description="Last modification timestamp in epoch ms")
    published_at: Optional[int] = Field(default=None, ge=0, description="Publish timestamp in epoch ms")
    lifecycle_state_info: PostLifecycleInfo = Field(default_factory=PostLifecycleInfo, description="Lifecycle state info")


class JobDescription(BaseModel):
    """Target job description used for tailoring and ATS scanning."""

    job_description_id: str = Field(default="", description="Generated id, e.g. jd_1")
    title: str = Field(default="", description="Job title")
    company: str = Field(default="", description="Company name")
    region: str = Field(default="", description="Target region")
    body: str = Field(default="", description="Full job description text")
    extracted_keywords: List[str] = Field(default_factory=list, description="Frequency-ranked JD keywords")


class AtsReport(BaseModel):
    """Jobscan-style match report produced by scan_resume."""

    resume_id: str = Field(default="", description="Resume document scanned")
    job_description_id: str = Field(default="", description="Job description scanned against")
    match_score: int = Field(default=0, ge=0, le=100, description="Covered JD keywords / total JD keywords x 100")
    matched_keywords: List[str] = Field(default_factory=list, description="JD keywords found in resume text")
    missing_keywords: List[str] = Field(default_factory=list, description="JD keywords not found in resume text")
    formatting_flags: List[str] = Field(default_factory=list, description="Jobscan checklist flags")
    job_title_present: bool = Field(default=False, description="Whether the JD job title appears in the resume")


class Counters(BaseModel):
    """Deterministic sequence and simulated-time counters."""

    work_seq: int = Field(default=0, ge=0, description="Work id sequence counter")
    resume_seq: int = Field(default=0, ge=0, description="Resume document sequence counter")
    post_seq: int = Field(default=0, ge=0, description="Post draft sequence counter")
    share_seq: int = Field(default=0, ge=0, description="Published share URN sequence counter")
    jd_seq: int = Field(default=0, ge=0, description="Job description sequence counter")
    timestamp_ms: int = Field(default=1700000000000, ge=0, description="Simulated epoch ms clock (deterministic)")


def _default_templates():
    def _tpl(tid, name, target, section_order, notes):
        return ResumeTemplate(
            id=tid,
            name=name,
            target=target,
            section_order=section_order,
            layout=TemplateLayout(
                columns=1,
                tables=False,
                fonts=["Calibri", "Arial"],
                body_pt="10-12",
                headers_pt="14-16",
            ),
            notes=notes,
        )

    return {
        "ats_chronological": _tpl(
            "ats_chronological", "ATS Chronological", "ats",
            ["basics", "work", "education", "skills", "certificates"],
            "Single-column ATS-safe layout with standard section headers.",
        ),
        "executive_leadership": _tpl(
            "executive_leadership", "Executive Leadership", "executive",
            ["basics", "summary", "work", "awards", "education", "skills"],
            "Executive layout emphasizing leadership summary and awards.",
        ),
        "functional_skills": _tpl(
            "functional_skills", "Functional / Skills-Based", "career_change",
            ["basics", "summary", "skills", "work", "education", "certificates"],
            "Skills-first layout for career changers.",
        ),
        "combination": _tpl(
            "combination", "Combination / Hybrid", "ats",
            ["basics", "summary", "work", "skills", "education"],
            "Hybrid layout balancing skills and experience.",
        ),
        "healthcare_ops": _tpl(
            "healthcare_ops", "Healthcare Operations", "ats",
            ["basics", "summary", "work", "skills", "certificates", "awards"],
            "Healthcare operations layout with certifications and awards.",
        ),
        "one_page_ats": _tpl(
            "one_page_ats", "One-Page ATS", "ats",
            ["basics", "work", "skills", "education"],
            "Compact one-page ATS layout.",
        ),
    }


class CareerDraftWorkspaceState(BaseModel):
    """Top-level state model holding the complete career document workspace."""

    profile: Optional[Profile] = Field(default=None, description="Canonical JSON Resume profile (single source of truth)")
    profile_id: str = Field(default="", description="Stable workspace profile id")
    linkedin_profile_draft: LinkedinProfileDraft = Field(default_factory=LinkedinProfileDraft, description="LinkedIn profile draft")
    resume_templates: Dict[str, ResumeTemplate] = Field(default_factory=_default_templates, description="Resume template catalog")
    resume_documents: Dict[str, ResumeDocument] = Field(default_factory=dict, description="Resume documents by document_id")
    linkedin_posts: Dict[str, LinkedinPost] = Field(default_factory=dict, description="LinkedIn posts by id")
    job_descriptions: Dict[str, JobDescription] = Field(default_factory=dict, description="Job descriptions by job_description_id")
    current_time: str = Field(default="2024-01-01T00:00:00Z", description="Workspace clock as an ISO-8601 string")
    counters: Counters = Field(default_factory=Counters, description="Deterministic sequence and time counters")


DATABASE_SCHEMA = [
    BasicsLocation,
    BasicsProfile,
    Basics,
    WorkEntry,
    EducationEntry,
    SkillEntry,
    CertificateEntry,
    AwardEntry,
    PublicationEntry,
    ReferenceEntry,
    VolunteerEntry,
    LanguageEntry,
    InterestEntry,
    ProjectEntry,
    Meta,
    LinkedinWorkspace,
    Profile,
    TemplateLayout,
    ResumeTemplate,
    ResumeWorkSection,
    ResumeSections,
    ResumeDocument,
    LinkedinExperienceEntry,
    LinkedinProfileDraft,
    PostDistribution,
    PostContentMedia,
    PostContentArticle,
    PostContent,
    ReshareContext,
    PostLifecycleInfo,
    LinkedinPost,
    JobDescription,
    AtsReport,
    Counters,
    CareerDraftWorkspaceState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------


class CareerDraftWorkspace:
    """Single-profile career document workspace."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = CareerDraftWorkspaceState(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self):
        self.config.counters.timestamp_ms += 1000
        return self.config.counters.timestamp_ms

    def _coerce_linkedin(self, data):
        if not isinstance(data, dict):
            data = {}
        out = {}
        for key, value in data.items():
            if key not in LinkedinWorkspace.model_fields:
                continue
            out[key] = "" if value is None else str(value)
        return out

    def _sync_linkedin_draft(self):
        profile = self.config.profile
        if profile is None:
            return
        draft = self.config.linkedin_profile_draft
        draft.headline = profile.linkedin.headline
        draft.about = profile.linkedin.about
        draft.experience = [
            LinkedinExperienceEntry(
                work_id=w.work_id,
                title=w.position,
                company=w.name,
                start_date=w.startDate,
                end_date=w.endDate,
                location="",
                description=(w.summary or "")[:2000],
            )
            for w in profile.work
        ]
        names = []
        for s in profile.skills:
            n = (s.name or "")[:80]
            if n and n not in names:
                names.append(n)
        draft.skills = names[:50]

    def _validate_profile_dates(self, profile):
        for w in profile.work:
            err = _check_dates(w.startDate, w.endDate)
            if err:
                return "work entry '{}': {}".format(w.work_id, err)
        for e in profile.education:
            err = _check_dates(e.startDate, e.endDate)
            if err:
                return "education entry: {}".format(err)
        for c in profile.certificates:
            if c.date and not _valid_date(c.date):
                return "certificate date must be YYYY-MM-DD"
        for a in profile.awards:
            if a.date and not _valid_date(a.date):
                return "award date must be YYYY-MM-DD"
        for p in profile.publications:
            if p.releaseDate and not _valid_date(p.releaseDate):
                return "publication releaseDate must be YYYY-MM-DD"
        for v in profile.volunteer:
            err = _check_dates(v.startDate, v.endDate)
            if err:
                return "volunteer entry: {}".format(err)
        for pr in profile.projects:
            err = _check_dates(pr.startDate, pr.endDate)
            if err:
                return "project entry: {}".format(err)
        return None

    def _build_profile_from_resume_json(self, data):
        if not isinstance(data, dict):
            raise ValueError("resume_json must be an object")
        basics_data = data.get("basics") or {}
        if not isinstance(basics_data, dict):
            raise ValueError("basics must be an object")
        name = str(basics_data.get("name", "") or "")
        if not name.strip():
            raise ValueError("basics.name is required")
        location_data = basics_data.get("location") or {}
        if not isinstance(location_data, dict):
            location_data = {}
        profiles_data = basics_data.get("profiles") or []
        if not isinstance(profiles_data, list):
            raise ValueError("profiles must be a list")
        basics = Basics(
            name=name,
            label=str(basics_data.get("label", "") or ""),
            image=str(basics_data.get("image", "") or ""),
            email=str(basics_data.get("email", "") or ""),
            phone=str(basics_data.get("phone", "") or ""),
            url=str(basics_data.get("url", "") or ""),
            summary=str(basics_data.get("summary", "") or ""),
            location=BasicsLocation(**{k: str(v) for k, v in location_data.items() if k in BasicsLocation.model_fields}),
            profiles=[
                BasicsProfile(**{k: str(v) for k, v in p.items() if k in BasicsProfile.model_fields})
                for p in profiles_data
                if isinstance(p, dict)
            ],
        )
        base = self.config.counters.work_seq
        work = []
        for i, w in enumerate(data.get("work") or []):
            if not isinstance(w, dict):
                continue
            work.append(
                WorkEntry(
                    work_id="work_{}".format(base + i + 1),
                    name=str(w.get("name", "") or ""),
                    position=str(w.get("position", "") or ""),
                    url=str(w.get("url", "") or ""),
                    startDate=str(w.get("startDate", "") or ""),
                    endDate=str(w.get("endDate", "") or ""),
                    summary=str(w.get("summary", "") or ""),
                    highlights=[str(h) for h in (w.get("highlights") or [])],
                )
            )
        work_count = len(work)

        def _coerce(cls, items):
            result = []
            for item in items or []:
                if not isinstance(item, dict):
                    continue
                result.append(cls(**{k: v for k, v in item.items() if k in cls.model_fields}))
            return result

        linkedin_data = data.get("linkedin")
        linkedin_dict = self._coerce_linkedin(linkedin_data)
        if len(linkedin_dict.get("headline", "")) > 220 or len(linkedin_dict.get("about", "")) > 2600:
            raise _FieldLengthError("LinkedIn headline or about exceeds the allowed maximum")
        linkedin = LinkedinWorkspace(**linkedin_dict)
        meta_data = data.get("meta")
        meta = (
            Meta(**{k: str(v) for k, v in meta_data.items() if k in Meta.model_fields})
            if isinstance(meta_data, dict)
            else Meta()
        )
        profile = Profile(
            basics=basics,
            work=work,
            education=_coerce(EducationEntry, data.get("education")),
            skills=_coerce(SkillEntry, data.get("skills")),
            certificates=_coerce(CertificateEntry, data.get("certificates")),
            awards=_coerce(AwardEntry, data.get("awards")),
            publications=_coerce(PublicationEntry, data.get("publications")),
            references=_coerce(ReferenceEntry, data.get("references")),
            volunteer=_coerce(VolunteerEntry, data.get("volunteer")),
            languages=_coerce(LanguageEntry, data.get("languages")),
            interests=_coerce(InterestEntry, data.get("interests")),
            projects=_coerce(ProjectEntry, data.get("projects")),
            meta=meta,
            linkedin=linkedin,
        )
        return profile, work_count

    def _build_sections(self, template, profile):
        sections = ResumeSections()
        for sec in template.section_order:
            if sec == "basics":
                b = profile.basics
                sections.basics = {
                    "name": b.name,
                    "label": b.label,
                    "email": b.email,
                    "phone": b.phone,
                    "url": b.url,
                    "summary": b.summary,
                }
            elif sec == "summary":
                sections.summary = profile.basics.summary
            elif sec == "work":
                sections.work = [
                    ResumeWorkSection(
                        work_id=w.work_id,
                        position=w.position,
                        company=w.name,
                        start_date=w.startDate,
                        end_date=w.endDate,
                        highlights=list(w.highlights),
                    )
                    for w in profile.work
                ]
            elif sec == "education":
                sections.education = [EducationEntry(**e.model_dump()) for e in profile.education]
            elif sec == "skills":
                sections.skills = [SkillEntry(**s.model_dump()) for s in profile.skills]
            elif sec == "certificates":
                sections.certificates = [CertificateEntry(**c.model_dump()) for c in profile.certificates]
            elif sec == "awards":
                sections.awards = [AwardEntry(**a.model_dump()) for a in profile.awards]
        return sections

    def _coerce_section(self, section, content):
        if section == "basics":
            if isinstance(content, dict):
                return {str(k): str(v) for k, v in content.items()}
            return None
        if section == "summary":
            if isinstance(content, str):
                return content
            if isinstance(content, dict):
                for key in ("summary", "text"):
                    if key in content:
                        return str(content[key])
            return None
        model_cls = {
            "work": ResumeWorkSection,
            "education": EducationEntry,
            "skills": SkillEntry,
            "certificates": CertificateEntry,
            "awards": AwardEntry,
        }.get(section)
        if model_cls is None:
            return None
        items = content if isinstance(content, list) else ([content] if isinstance(content, dict) else None)
        if items is None:
            return None
        result = []
        try:
            for item in items:
                if not isinstance(item, dict):
                    return None
                data = {k: v for k, v in item.items() if k in model_cls.model_fields}
                if section == "work" and "startDate" in item and "start_date" not in data:
                    data["start_date"] = item["startDate"]
                if section == "work" and "endDate" in item and "end_date" not in data:
                    data["end_date"] = item["endDate"]
                result.append(model_cls(**data))
        except Exception:
            return None
        return result

    def _resume_text(self, doc):
        s = doc.sections
        parts = [doc.title]
        if s.basics:
            parts.extend(str(v) for v in s.basics.values())
        if s.summary:
            parts.append(s.summary)
        if s.work:
            for w in s.work:
                parts.extend([w.position, w.company, w.start_date, w.end_date])
                parts.extend(w.highlights)
        if s.education:
            for e in s.education:
                parts.extend([e.institution, e.area, e.studyType, e.startDate, e.endDate, e.score])
                parts.extend(e.courses)
        if s.skills:
            for sk in s.skills:
                parts.append(sk.name)
                parts.extend(sk.keywords)
        if s.certificates:
            for c in s.certificates:
                parts.extend([c.name, c.issuer, c.date])
        if s.awards:
            for a in s.awards:
                parts.extend([a.title, a.awarder, a.date, a.summary])
        return " ".join(str(p) for p in parts if p)

    def _formatting_flags(self, doc):
        flags = []
        template = self.config.resume_templates.get(doc.template_id)
        if template is None:
            return flags
        if template.layout.tables:
            flags.append("tables detected")
        for font in template.layout.fonts:
            if font not in ATS_FONTS:
                flags.append("non-web-safe font")
                break
        return flags

    def _job_title_present(self, doc, jd):
        title = jd.title or ""
        if not title:
            return False
        s = doc.sections
        haystacks = [doc.title]
        if s.basics:
            haystacks.extend(str(v) for v in s.basics.values())
        if s.summary:
            haystacks.append(s.summary)
        combined = " ".join(haystacks)
        return _contains_keyword(combined, title)

    def _most_recent_jd_keywords(self):
        if not self.config.job_descriptions:
            return []
        best = None
        best_seq = -1
        for jd in self.config.job_descriptions.values():
            try:
                seq = int(jd.job_description_id.split("_")[1])
            except Exception:
                seq = 0
            if seq > best_seq:
                best_seq = seq
                best = jd
        return list(best.extracted_keywords) if best else []

    def _extract_jd_keywords(self, body):
        counts = []
        for kw in ALL_KEYWORDS:
            count = _count_keyword(body, kw)
            if count > 0:
                counts.append((kw, count))
        counts.sort(key=lambda pair: (-pair[1], pair[0]))
        return [kw for kw, _ in counts]

    def _tenure_years(self, profile):
        starts = [w.startDate for w in profile.work if _valid_date(w.startDate)]
        if not starts:
            return 0
        earliest = min(starts)
        try:
            year = int(self.config.current_time[:4])
        except ValueError:
            year = 2024
        return max(0, year - int(earliest[:4]))

    def _headline_expertise(self, profile):
        parts = []
        names = " ".join(s.name for s in profile.skills).lower()
        if "ehr" in names or "epic" in names or "cerner" in names:
            parts.append("EHR")
        if "revenue cycle" in names:
            parts.append("Revenue Cycle Optimization")
        if "budget" in names or "p&l" in names:
            parts.append("Budget Optimization")
        if "clinical operations" in names or "clinic" in names or "patient flow" in names:
            parts.append("Clinic Operations")
        if "staff" in names or "wellness" in names or "engagement" in names:
            parts.append("Staff Wellness")
        if not parts:
            parts.append("Operations Leadership")
        return parts

    def _detect_categories(self, text):
        cats = set()
        for cat, kws in KEYWORD_CATEGORIES.items():
            for kw in kws:
                if _contains_keyword(text, kw):
                    cats.add(cat)
                    break
        return cats

    def _keyword_categories(self, kw):
        cats = set()
        for cat, kws in KEYWORD_CATEGORIES.items():
            if kw in kws:
                cats.add(cat)
        return cats

    def _replace_weak_verbs(self, text):
        result = text
        for weak in sorted(WEAK_VERBS, key=len, reverse=True):
            replacement = WEAK_VERBS[weak]
            pattern = re.compile(r"(?<!\w)" + re.escape(weak) + r"(?!\w)", re.IGNORECASE)

            def _sub(match):
                matched = match.group(0)
                return replacement if matched[:1].isupper() else replacement.lower()

            result = pattern.sub(_sub, result)
        return result

    def _mirror_jd_keywords(self, text, jd_keywords):
        if not jd_keywords:
            return text
        cats = self._detect_categories(text)
        if not cats:
            return text
        missing = []
        for kw in jd_keywords:
            if _contains_keyword(text, kw):
                continue
            if self._keyword_categories(kw) & cats:
                missing.append(kw)
        if missing:
            text = text.rstrip().rstrip(".").rstrip() + " (" + ", ".join(missing) + ")"
        return text

    def _reframe_one(self, highlight, jd_keywords):
        reframed = self._replace_weak_verbs(highlight)
        reframed = self._mirror_jd_keywords(reframed, jd_keywords)
        notes = []
        if not _has_metric(highlight):
            notes.append("Add metric (e.g., %, $, FTE count)")
        return reframed, notes

    def _reframe_bullets(self, bullets, jd_keywords):
        reframed = []
        notes = []
        for bullet in bullets:
            r, n = self._reframe_one(bullet, jd_keywords)
            reframed.append(r)
            notes.extend(n)
        return {"reframed": reframed, "notes": notes}

    def _document_to_resume_json(self, doc):
        s = doc.sections
        resume = {}
        basics = dict(s.basics) if s.basics else {}
        if s.summary:
            basics["summary"] = s.summary
        if basics:
            resume["basics"] = basics
        work = []
        for w in s.work or []:
            entry = {
                "name": w.company,
                "position": w.position,
                "startDate": w.start_date,
                "endDate": w.end_date,
            }
            if w.highlights:
                entry["highlights"] = list(w.highlights)
            work.append(entry)
        if work:
            resume["work"] = work
        if s.education:
            resume["education"] = [e.model_dump() for e in s.education]
        if s.skills:
            resume["skills"] = [k.model_dump() for k in s.skills]
        if s.certificates:
            resume["certificates"] = [c.model_dump() for c in s.certificates]
        if s.awards:
            resume["awards"] = [a.model_dump() for a in s.awards]
        return resume

    def _validate_resume_json(self, resume):
        if not isinstance(resume, dict):
            return False
        basics = resume.get("basics") or {}
        if not basics.get("name") or not str(basics["name"]).strip():
            return False
        for w in resume.get("work") or []:
            if _check_dates(w.get("startDate", ""), w.get("endDate", "")):
                return False
        for c in resume.get("certificates") or []:
            if c.get("date") and not _valid_date(c.get("date")):
                return False
        for a in resume.get("awards") or []:
            if a.get("date") and not _valid_date(a.get("date")):
                return False
        for p in resume.get("publications") or []:
            if p.get("releaseDate") and not _valid_date(p.get("releaseDate")):
                return False
        return True

    def _document_to_markdown(self, doc):
        s = doc.sections
        template = self.config.resume_templates.get(doc.template_id)
        lines = []
        if s.basics:
            lines.append(s.basics.get("name", ""))
            if s.basics.get("label"):
                lines.append(s.basics["label"])
            contact = " | ".join(
                str(x) for x in [s.basics.get("email"), s.basics.get("phone"), s.basics.get("url")] if x
            )
            if contact:
                lines.append(contact)
        for sec in (template.section_order if template else []):
            if sec == "basics":
                continue
            if sec == "summary":
                if s.summary:
                    lines.append("")
                    lines.append("SUMMARY")
                    lines.append(s.summary)
            elif sec == "work":
                if s.work:
                    lines.append("")
                    lines.append("WORK EXPERIENCE")
                    for w in s.work:
                        lines.append(
                            "{} — {} ({} — {})".format(
                                w.company, w.position, w.start_date, w.end_date or "Present"
                            )
                        )
                        for h in w.highlights:
                            lines.append("- {}".format(h))
            elif sec == "education":
                if s.education:
                    lines.append("")
                    lines.append("EDUCATION")
                    for e in s.education:
                        degree = " ".join(x for x in [e.studyType, e.area] if x).strip()
                        line = e.institution
                        if degree:
                            line += " — " + degree
                        if e.startDate:
                            line += " ({}{})".format(e.startDate, " — " + (e.endDate or "Present") if e.endDate else "")
                        lines.append(line)
                        for course in e.courses:
                            lines.append("- {}".format(course))
            elif sec == "skills":
                if s.skills:
                    lines.append("")
                    lines.append("SKILLS")
                    for sk in s.skills:
                        kws = ", ".join(sk.keywords)
                        lines.append(sk.name + (": " + kws if kws else ""))
            elif sec == "certificates":
                if s.certificates:
                    lines.append("")
                    lines.append("CERTIFICATES")
                    for c in s.certificates:
                        lines.append("{} — {} ({})".format(c.name, c.issuer, c.date))
            elif sec == "awards":
                if s.awards:
                    lines.append("")
                    lines.append("AWARDS")
                    for a in s.awards:
                        lines.append("{} — {} ({})".format(a.title, a.awarder, a.date))
        return "\n".join(lines)

    def _parse_post_content(self, content):
        if content is None:
            return None
        if not isinstance(content, dict):
            return None
        if "media" in content:
            m = content.get("media")
            if not isinstance(m, dict):
                return None
            return PostContent(
                media=PostContentMedia(title=str(m.get("title", "")), id=str(m.get("id", "")))
            )
        if "article" in content:
            a = content.get("article")
            if not isinstance(a, dict):
                return None
            return PostContent(
                article=PostContentArticle(
                    source=str(a.get("source", "")),
                    thumbnail=str(a.get("thumbnail", "")),
                    title=str(a.get("title", "")),
                    description=str(a.get("description", "")),
                )
            )
        return None

    def _post_api_shape(self, post):
        content = {}
        if post.content is not None:
            content = post.content.model_dump(exclude_none=True)
        shape = {
            "lifecycleState": post.lifecycle_state,
            "lastModifiedAt": post.last_modified_at,
            "visibility": post.visibility,
            "author": post.author,
            "distribution": {
                "feedDistribution": post.distribution.feedDistribution,
                "thirdPartyDistributionChannels": list(post.distribution.thirdPartyDistributionChannels),
            },
            "content": content,
            "lifecycleStateInfo": post.lifecycle_state_info.model_dump(),
            "isReshareDisabledByAuthor": post.is_reshare_disabled_by_author,
            "createdAt": post.created_at,
            "id": post.id,
            "commentary": post.commentary,
        }
        if post.published_at is not None:
            shape["publishedAt"] = post.published_at
        return shape

    # -- profile management ------------------------------------------------

    @tool
    def create_profile(
        self,
        name: str = "",
        label: str = "",
        email: str = "",
        phone: str = "",
        url: str = "",
        summary: str = "",
        location: Optional[dict] = None,
        profiles: Optional[list] = None,
        linkedin: Optional[dict] = None,
        resume_json: Optional[dict] = None,
    ) -> dict:
        """Create the single canonical career profile and validate JSON Resume schema.

        Args:
            name: Required basics.name.
            label: basics.label.
            email: basics.email.
            phone: basics.phone.
            url: basics.url.
            summary: basics.summary.
            location: basics.location object.
            profiles: basics.profiles array.
            linkedin: Initial linkedin sub-object.
            resume_json: Optional full JSON Resume payload.

        Returns:
            Dictionary with profile_id and the full profile.
        """
        try:
            if resume_json is not None:
                profile, work_count = self._build_profile_from_resume_json(resume_json)
            else:
                if not name or not str(name).strip():
                    return {"error": "400 VALIDATION_ERROR", "message": "basics.name is required"}
                if not isinstance(location or {}, dict):
                    location = {}
                if not isinstance(profiles or [], list):
                    profiles = []
                linkedin_dict = self._coerce_linkedin(linkedin)
                if len(linkedin_dict.get("headline", "")) > 220 or len(linkedin_dict.get("about", "")) > 2600:
                    return {
                        "error": "400 FIELD_LENGTH_TOO_LONG",
                        "message": "LinkedIn headline or about exceeds the allowed maximum",
                    }
                profile = Profile(
                    basics=Basics(
                        name=str(name),
                        label=str(label),
                        email=str(email),
                        phone=str(phone),
                        url=str(url),
                        summary=str(summary),
                        location=BasicsLocation(
                            **{k: str(v) for k, v in (location or {}).items() if k in BasicsLocation.model_fields}
                        ),
                        profiles=[
                            BasicsProfile(**{k: str(v) for k, v in p.items() if k in BasicsProfile.model_fields})
                            for p in (profiles or [])
                            if isinstance(p, dict)
                        ],
                    ),
                    linkedin=LinkedinWorkspace(**linkedin_dict),
                )
                work_count = 0
            if len(profile.linkedin.headline) > 220 or len(profile.linkedin.about) > 2600:
                return {
                    "error": "400 FIELD_LENGTH_TOO_LONG",
                    "message": "LinkedIn headline or about exceeds the allowed maximum",
                }
            err = self._validate_profile_dates(profile)
            if err:
                return {"error": "400 INVALID_DATE", "message": err}
            self.config.profile = profile
            self.config.profile_id = "profile_1"
            self.config.counters.work_seq += work_count
            self._sync_linkedin_draft()
            return {"profile_id": "profile_1", "profile": profile.model_dump()}
        except _FieldLengthError as exc:
            return {"error": "400 FIELD_LENGTH_TOO_LONG", "message": str(exc)}
        except ValidationError:
            return {"error": "400 VALIDATION_ERROR", "message": "resume_json is not schema-valid"}
        except ValueError as exc:
            return {"error": "400 VALIDATION_ERROR", "message": str(exc)}

    @tool
    def get_profile(self) -> dict:
        """Read the full current profile so callers can verify state and discover work_ids.

        Returns:
            Dictionary with the full profile object.
        """
        if self.config.profile is None:
            return {"error": "404 NOT_FOUND", "message": "No profile exists yet"}
        return {"profile": self.config.profile.model_dump()}

    @tool
    def update_profile_basics(self, patch: dict) -> dict:
        """Partially update JSON Resume basics fields while preserving the rest of the profile.

        Args:
            patch: Partial basics object.

        Returns:
            Dictionary with updated basics and validation result.
        """
        if self.config.profile is None:
            return {"error": "404 NOT_FOUND", "message": "No profile exists yet"}
        if not isinstance(patch, dict):
            return {"error": "400 VALIDATION_ERROR", "message": "Unknown or invalid basics field"}
        allowed = {"name", "label", "image", "email", "phone", "url", "summary", "location", "profiles"}
        unknown = [k for k in patch if k not in allowed]
        if unknown:
            return {
                "error": "400 VALIDATION_ERROR",
                "message": "Unknown or invalid basics field: " + ", ".join(sorted(unknown)),
            }
        if "name" in patch and (not patch["name"] or not str(patch["name"]).strip()):
            return {"error": "400 VALIDATION_ERROR", "message": "basics.name is required"}
        basics = self.config.profile.basics
        for key, value in patch.items():
            if key == "location":
                if not isinstance(value, dict):
                    return {"error": "400 VALIDATION_ERROR", "message": "location must be an object"}
                basics.location = BasicsLocation(
                    **{k: str(v) for k, v in value.items() if k in BasicsLocation.model_fields}
                )
            elif key == "profiles":
                if not isinstance(value, list):
                    return {"error": "400 VALIDATION_ERROR", "message": "profiles must be a list"}
                basics.profiles = [
                    BasicsProfile(**{k: str(v) for k, v in p.items() if k in BasicsProfile.model_fields})
                    for p in value
                    if isinstance(p, dict)
                ]
            else:
                setattr(basics, key, str(value))
        return {"basics": basics.model_dump(), "validation": {"valid": True}}

    @tool
    def set_linkedin_profile_fields(
        self,
        headline: Optional[str] = None,
        about: Optional[str] = None,
        vanity_name: Optional[str] = None,
        person_id: Optional[str] = None,
    ) -> dict:
        """Set LinkedIn headline, About, vanity name, and person_id with real LinkedIn character limits.

        Args:
            headline: LinkedIn headline, max 220 chars.
            about: LinkedIn About, max 2,600 chars.
            vanity_name: Public URL slug.
            person_id: Person ID used to build the author URN urn:li:person:{id}.

        Returns:
            Dictionary with the updated fields and per-field character counts.
        """
        if self.config.profile is None:
            return {"error": "400 MISSING_FIELD", "message": "Create a profile first"}
        if headline is not None and len(headline) > 220:
            return {"error": "400 FIELD_LENGTH_TOO_LONG", "message": "headline length exceeds the allowed maximum"}
        if about is not None and len(about) > 2600:
            return {"error": "400 FIELD_LENGTH_TOO_LONG", "message": "about length exceeds the allowed maximum"}
        if headline is not None:
            self.config.profile.linkedin.headline = headline
            self.config.linkedin_profile_draft.headline = headline
        if about is not None:
            self.config.profile.linkedin.about = about
            self.config.linkedin_profile_draft.about = about
        if vanity_name is not None:
            self.config.profile.linkedin.vanity_name = vanity_name
        if person_id is not None:
            self.config.profile.linkedin.person_id = person_id
        linkedin = self.config.profile.linkedin
        return {
            "headline": linkedin.headline,
            "about": linkedin.about,
            "vanity_name": linkedin.vanity_name,
            "person_id": linkedin.person_id,
            "char_counts": {
                "headline": len(linkedin.headline),
                "about": len(linkedin.about),
                "vanity_name": len(linkedin.vanity_name),
                "person_id": len(linkedin.person_id),
            },
        }

    @tool
    def add_work(
        self,
        name: str = "",
        position: str = "",
        url: str = "",
        start_date: str = "",
        end_date: str = "",
        summary: str = "",
        highlights: Optional[list] = None,
    ) -> dict:
        """Add a work entry to the profile and create the matching LinkedIn experience draft entry.

        Args:
            name: Employer name.
            position: Job title.
            start_date: Start date YYYY-MM-DD.
            url: Employer or role URL.
            end_date: End date YYYY-MM-DD or blank for Present.
            summary: Role summary.
            highlights: Role highlights.

        Returns:
            Dictionary with the work_id and entry.
        """
        if self.config.profile is None:
            return {"error": "404 NOT_FOUND", "message": "No profile exists yet"}
        if not name or not name.strip() or not position or not position.strip() or not start_date:
            return {"error": "400 VALIDATION_ERROR", "message": "name, position, and start_date are required"}
        err = _check_dates(start_date, end_date)
        if err:
            return {"error": "400 INVALID_DATE", "message": err}
        self.config.counters.work_seq += 1
        entry = WorkEntry(
            work_id="work_{}".format(self.config.counters.work_seq),
            name=name,
            position=position,
            url=url,
            startDate=start_date,
            endDate=end_date,
            summary=summary,
            highlights=[str(h) for h in (highlights or [])],
        )
        self.config.profile.work.append(entry)
        self._sync_linkedin_draft()
        return {"work_id": entry.work_id, "entry": entry.model_dump()}

    @tool
    def update_work(self, work_id: str = "", patch: Optional[dict] = None) -> dict:
        """Partially update a profile work entry and keep the matching LinkedIn experience in sync.

        Args:
            work_id: Internal work_id returned by add_work or get_profile.
            patch: Partial work entry.

        Returns:
            Dictionary with the updated work_id and entry.
        """
        if self.config.profile is None:
            return {"error": "404 NOT_FOUND", "message": "No profile exists yet"}
        entry = next((w for w in self.config.profile.work if w.work_id == work_id), None)
        if entry is None:
            return {"error": "404 NOT_FOUND", "message": "work_id not found"}
        if not isinstance(patch, dict):
            return {"error": "400 VALIDATION_ERROR", "message": "patch must be an object"}
        allowed = {"name", "position", "url", "startDate", "endDate", "summary", "highlights"}
        unknown = [k for k in patch if k not in allowed]
        if unknown:
            return {"error": "400 VALIDATION_ERROR", "message": "Unknown work field: " + ", ".join(sorted(unknown))}
        new_name = patch.get("name", entry.name)
        new_position = patch.get("position", entry.position)
        new_start = patch.get("startDate", entry.startDate)
        new_end = patch.get("endDate", entry.endDate)
        if not new_name or not str(new_name).strip() or not new_position or not str(new_position).strip():
            return {"error": "400 VALIDATION_ERROR", "message": "name and position are required"}
        err = _check_dates(new_start, new_end)
        if err:
            return {"error": "400 INVALID_DATE", "message": err}
        entry.name = new_name
        entry.position = new_position
        entry.url = patch.get("url", entry.url)
        entry.startDate = new_start
        entry.endDate = new_end
        entry.summary = patch.get("summary", entry.summary)
        if "highlights" in patch:
            if not isinstance(patch["highlights"], list):
                return {"error": "400 VALIDATION_ERROR", "message": "highlights must be a list"}
            entry.highlights = [str(h) for h in patch["highlights"]]
        self._sync_linkedin_draft()
        return {"work_id": work_id, "entry": entry.model_dump()}

    @tool
    def remove_work(self, work_id: str = "") -> dict:
        """Remove a work entry and cascade-remove its LinkedIn experience draft.

        Args:
            work_id: Internal work_id of the entry to remove.

        Returns:
            Dictionary with the removed entry.
        """
        if self.config.profile is None:
            return {"error": "404 NOT_FOUND", "message": "No profile exists yet"}
        entry = next((w for w in self.config.profile.work if w.work_id == work_id), None)
        if entry is None:
            return {"error": "404 NOT_FOUND", "message": "work_id not found"}
        self.config.profile.work = [w for w in self.config.profile.work if w.work_id != work_id]
        self.config.linkedin_profile_draft.experience = [
            e for e in self.config.linkedin_profile_draft.experience if e.work_id != work_id
        ]
        return {"removed": entry.model_dump()}

    @tool
    def add_skill(self, name: str = "", level: str = "", keywords: Optional[list] = None) -> dict:
        """Add a JSON Resume skill and mirror its name to the LinkedIn skill list when within limits.

        Args:
            name: Skill name.
            level: Optional proficiency level.
            keywords: Optional related keywords.

        Returns:
            Dictionary with the new skill.
        """
        if self.config.profile is None:
            return {"error": "404 NOT_FOUND", "message": "No profile exists yet"}
        if not name or not str(name).strip():
            return {"error": "400 VALIDATION_ERROR", "message": "Skill name is required"}
        existing = next((s for s in self.config.profile.skills if s.name == name), None)
        if existing is not None:
            existing.level = level
            existing.keywords = [str(x) for x in (keywords or [])]
            skill = existing
        else:
            skill = SkillEntry(name=name, level=level, keywords=[str(x) for x in (keywords or [])])
            self.config.profile.skills.append(skill)
        self._sync_linkedin_draft()
        return {"skill": skill.model_dump()}

    @tool
    def add_certificate(self, name: str = "", date: str = "", issuer: str = "", url: str = "") -> dict:
        """Add a JSON Resume certificate entry.

        Args:
            name: Certificate name.
            date: Issue date YYYY-MM-DD.
            issuer: Issuing organization.
            url: Certificate URL.

        Returns:
            Dictionary with the new certificate.
        """
        if self.config.profile is None:
            return {"error": "404 NOT_FOUND", "message": "No profile exists yet"}
        if not name or not name.strip() or not date or not date.strip() or not issuer or not issuer.strip():
            return {"error": "400 VALIDATION_ERROR", "message": "name and date are required"}
        if not _valid_date(date):
            return {"error": "400 INVALID_DATE", "message": "date must be YYYY-MM-DD"}
        entry = CertificateEntry(name=name, date=date, issuer=issuer, url=url)
        self.config.profile.certificates.append(entry)
        return {"certificate": entry.model_dump()}

    @tool
    def add_education(
        self,
        institution: str = "",
        url: str = "",
        area: str = "",
        study_type: str = "",
        start_date: str = "",
        end_date: str = "",
        score: str = "",
        courses: Optional[list] = None,
    ) -> dict:
        """Add a JSON Resume education entry.

        Args:
            institution: Institution name.
            url: Institution URL.
            area: Field of study.
            study_type: Degree type.
            start_date: Start date YYYY-MM-DD.
            end_date: End date YYYY-MM-DD.
            score: GPA or score.
            courses: Relevant courses.

        Returns:
            Dictionary with the new education entry.
        """
        if self.config.profile is None:
            return {"error": "404 NOT_FOUND", "message": "No profile exists yet"}
        if not institution or not str(institution).strip():
            return {"error": "400 VALIDATION_ERROR", "message": "institution is required"}
        err = _check_dates(start_date, end_date)
        if err:
            return {"error": "400 INVALID_DATE", "message": err}
        entry = EducationEntry(
            institution=institution,
            url=url,
            area=area,
            studyType=study_type,
            startDate=start_date,
            endDate=end_date,
            score=score,
            courses=[str(x) for x in (courses or [])],
        )
        self.config.profile.education.append(entry)
        return {"education": entry.model_dump()}

    @tool
    def add_accomplishment(
        self,
        kind: str = "award",
        title: str = "",
        date: str = "",
        issuer: str = "",
        url: str = "",
        summary: str = "",
    ) -> dict:
        """Add an award or publication entry to the profile.

        Args:
            kind: award or publication.
            title: Award title or publication name.
            date: Date YYYY-MM-DD.
            issuer: Awarder for awards, publisher for publications.
            url: Optional URL.
            summary: Optional summary.

        Returns:
            Dictionary with the new entry.
        """
        if self.config.profile is None:
            return {"error": "404 NOT_FOUND", "message": "No profile exists yet"}
        if kind not in ("award", "publication"):
            return {"error": "400 VALIDATION_ERROR", "message": "kind must be award or publication"}
        if not title or not title.strip() or not date or not date.strip() or not issuer or not issuer.strip():
            return {"error": "400 VALIDATION_ERROR", "message": "title, date, and issuer are required"}
        if not _valid_date(date):
            return {"error": "400 INVALID_DATE", "message": "date must be YYYY-MM-DD"}
        if kind == "award":
            entry = AwardEntry(title=title, date=date, awarder=issuer, summary=summary)
            self.config.profile.awards.append(entry)
        else:
            entry = PublicationEntry(name=title, publisher=issuer, releaseDate=date, url=url, summary=summary)
            self.config.profile.publications.append(entry)
        return {"entry": entry.model_dump()}

    # -- resume documents ---------------------------------------------------

    @tool
    def list_templates(self) -> dict:
        """Discover valid resume template ids and their section orders.

        Returns:
            Dictionary with the template catalog.
        """
        templates = []
        for tid in sorted(self.config.resume_templates.keys()):
            t = self.config.resume_templates[tid]
            templates.append(
                {
                    "id": t.id,
                    "name": t.name,
                    "target": t.target,
                    "section_order": list(t.section_order),
                }
            )
        return {"templates": templates}

    @tool
    def get_template(self, template_id: str = "") -> dict:
        """Read one template's full specification, including layout and notes.

        Args:
            template_id: Template id from list_templates.

        Returns:
            Dictionary with the full template object.
        """
        template = self.config.resume_templates.get(template_id)
        if template is None:
            return {"error": "404 NOT_FOUND", "message": "Template id not found"}
        return template.model_dump()

    @tool
    def create_resume(self, title: str = "", template_id: str = "", overrides: Optional[dict] = None) -> dict:
        """Instantiate a resume document from the current profile using a template's section order.

        Args:
            title: Document title.
            template_id: Template id from list_templates.
            overrides: Optional section content overrides.

        Returns:
            Dictionary with document_id, title, revision_id and sections.
        """
        if self.config.profile is None:
            return {"error": "400 MISSING_FIELD", "message": "Create a profile first"}
        if not title or not str(title).strip():
            return {"error": "400 VALIDATION_ERROR", "message": "title is required"}
        template = self.config.resume_templates.get(template_id)
        if template is None:
            return {"error": "404 NOT_FOUND", "message": "Template id not found"}
        sections = self._build_sections(template, self.config.profile)
        if overrides is not None:
            if not isinstance(overrides, dict):
                return {"error": "400 VALIDATION_ERROR", "message": "overrides must be an object"}
            for sec, content in overrides.items():
                if sec not in template.section_order:
                    continue
                coerced = self._coerce_section(sec, content)
                if coerced is None:
                    return {"error": "400 VALIDATION_ERROR", "message": "Invalid content for section " + str(sec)}
                setattr(sections, sec, coerced)
        now = self._now()
        self.config.counters.resume_seq += 1
        doc = ResumeDocument(
            document_id="resume_{}".format(self.config.counters.resume_seq),
            title=title,
            template_id=template_id,
            revision_id=1,
            sections=sections,
            status="draft",
            created_at=now,
            updated_at=now,
        )
        self.config.resume_documents[doc.document_id] = doc
        return {
            "document_id": doc.document_id,
            "title": doc.title,
            "revision_id": doc.revision_id,
            "sections": sections.model_dump(exclude_none=True),
        }

    @tool
    def update_resume_section(self, resume_id: str = "", section: str = "", content: Union[dict, list, str] = None) -> dict:
        """Replace one section's content in a resume document and bump its revision.

        Args:
            resume_id: document_id from create_resume.
            section: Section name such as work, summary, skills.
            content: New section content.

        Returns:
            Dictionary with the section name and new revision_id.
        """
        doc = self.config.resume_documents.get(resume_id)
        if doc is None:
            return {"error": "404 NOT_FOUND", "message": "resume_id not found"}
        template = self.config.resume_templates.get(doc.template_id)
        if template is None or section not in template.section_order:
            return {"error": "404 NOT_FOUND", "message": "resume_id or section not found"}
        coerced = self._coerce_section(section, content)
        if coerced is None:
            return {"error": "400 VALIDATION_ERROR", "message": "Invalid content for section " + str(section)}
        setattr(doc.sections, section, coerced)
        doc.revision_id += 1
        doc.updated_at = self._now()
        return {"section": section, "revision_id": doc.revision_id}

    @tool
    def reframe_highlights(
        self,
        resume_id: str = "",
        work_id: Optional[str] = None,
        highlights: Optional[list] = None,
    ) -> dict:
        """Produce deterministic leadership-reframed highlights with JD keyword mirroring and metric-gap notes.

        Args:
            resume_id: document_id from create_resume.
            work_id: Optional work_id; omit to reframe all work entries.
            highlights: Optional highlights to reframe instead of reading the document.

        Returns:
            Dictionary with reframed highlights and notes.
        """
        doc = self.config.resume_documents.get(resume_id)
        if doc is None:
            return {"error": "404 NOT_FOUND", "message": "resume_id not found"}
        jd_keywords = self._most_recent_jd_keywords()
        if highlights is not None:
            if not isinstance(highlights, list):
                return {"error": "400 VALIDATION_ERROR", "message": "highlights must be a list"}
            result = self._reframe_bullets([str(h) for h in highlights], jd_keywords)
            if work_id is not None:
                return {
                    "work_id": work_id,
                    "reframed_highlights": result["reframed"],
                    "notes": result["notes"],
                }
            return {"results": [{"work_id": "", "reframed_highlights": result["reframed"], "notes": result["notes"]}]}
        if work_id is not None:
            entry = next((w for w in doc.sections.work if w.work_id == work_id), None)
            if entry is None:
                return {"error": "404 NOT_FOUND", "message": "work_id not found in resume"}
            result = self._reframe_bullets(entry.highlights, jd_keywords)
            return {
                "work_id": work_id,
                "reframed_highlights": result["reframed"],
                "notes": result["notes"],
            }
        results = []
        for w in doc.sections.work or []:
            result = self._reframe_bullets(w.highlights, jd_keywords)
            results.append(
                {
                    "work_id": w.work_id,
                    "reframed_highlights": result["reframed"],
                    "notes": result["notes"],
                }
            )
        return {"results": results}

    @tool
    def export_resume(self, resume_id: str = "", format: str = "json") -> dict:
        """Export a resume document as schema-validated resume.json or ATS-readable markdown.

        Args:
            resume_id: document_id from create_resume.
            format: json or markdown.

        Returns:
            Dictionary with format, content and validation.
        """
        doc = self.config.resume_documents.get(resume_id)
        if doc is None:
            return {"error": "404 NOT_FOUND", "message": "resume_id not found"}
        if format not in ("json", "markdown"):
            return {"error": "400 INVALID_VALUE_FOR_FIELD", "message": "format must be json or markdown"}
        if format == "json":
            resume = self._document_to_resume_json(doc)
            if not self._validate_resume_json(resume):
                return {"error": "400 VALIDATION_ERROR", "message": "Resume schema validation failed"}
            return {
                "format": "json",
                "content": json.dumps(resume),
                "validation": {"valid": True},
            }
        return {
            "format": "markdown",
            "content": self._document_to_markdown(doc),
            "validation": {"valid": True},
        }

    @tool
    def delete_resume(self, resume_id: str = "") -> dict:
        """Delete a resume document idempotently.

        Args:
            resume_id: document_id from create_resume.

        Returns:
            Dictionary with the HTTP status.
        """
        if not isinstance(resume_id, str) or not resume_id.strip():
            return {"error": "400 INVALID_URN_TYPE", "message": "Invalid resume_id format"}
        if resume_id in self.config.resume_documents:
            del self.config.resume_documents[resume_id]
        return {"http_status": 204}

    # -- job descriptions and ATS scan --------------------------------------

    @tool
    def save_job_description(self, title: str = "", company: str = "", region: str = "", body: str = "") -> dict:
        """Store a target job description and extract its frequency-ranked keywords.

        Args:
            title: Job title.
            company: Company name.
            region: Target region.
            body: Full job description text.

        Returns:
            Dictionary with the generated job_description_id and extracted_keywords.
        """
        if not title or not title.strip() or not company or not company.strip() or not region or not region.strip() or not body or not body.strip():
            return {"error": "400 MISSING_FIELD", "message": "title, company, region, and body are required"}
        keywords = self._extract_jd_keywords(body)
        self.config.counters.jd_seq += 1
        jd = JobDescription(
            job_description_id="jd_{}".format(self.config.counters.jd_seq),
            title=title,
            company=company,
            region=region,
            body=body,
            extracted_keywords=keywords,
        )
        self.config.job_descriptions[jd.job_description_id] = jd
        return {"job_description_id": jd.job_description_id, "extracted_keywords": list(keywords)}

    @tool
    def scan_resume(self, resume_id: str = "", job_description_id: str = "") -> dict:
        """Produce a Jobscan-style ATS match report for a resume document against a job description.

        Args:
            resume_id: document_id from create_resume.
            job_description_id: job_description_id from save_job_description.

        Returns:
            Dictionary with the ats_report.
        """
        doc = self.config.resume_documents.get(resume_id)
        if doc is None:
            return {"error": "404 NOT_FOUND", "message": "resume_id not found"}
        jd = self.config.job_descriptions.get(job_description_id)
        if jd is None:
            return {"error": "404 NOT_FOUND", "message": "job_description_id not found"}
        text = self._resume_text(doc)
        matched = []
        missing = []
        for kw in jd.extracted_keywords:
            if _contains_keyword(text, kw):
                matched.append(kw)
            else:
                missing.append(kw)
        total = len(jd.extracted_keywords)
        score = round(len(matched) / total * 100) if total else 100
        report = AtsReport(
            resume_id=resume_id,
            job_description_id=job_description_id,
            match_score=score,
            matched_keywords=matched,
            missing_keywords=missing,
            formatting_flags=self._formatting_flags(doc),
            job_title_present=self._job_title_present(doc, jd),
        )
        return report.model_dump()

    # -- LinkedIn drafting ---------------------------------------------------

    @tool
    def generate_headline(self, mode: str = "role") -> dict:
        """Generate LinkedIn headline candidates of 220 characters or fewer from the profile.

        Args:
            mode: role or expertise.

        Returns:
            Dictionary with candidates and char counts.
        """
        if self.config.profile is None:
            return {"error": "400 MISSING_FIELD", "message": "Create a profile first"}
        if mode not in ("role", "expertise"):
            return {"error": "400 INVALID_VALUE_FOR_FIELD", "message": "mode must be role or expertise"}
        profile = self.config.profile
        label = profile.basics.label or "Healthcare Operations Leader"
        expertise = " & ".join(self._headline_expertise(profile)[:2])
        years = self._tenure_years(profile)
        tenure = "{} Years".format(years) if years >= 1 else ""
        if mode == "role":
            parts = [label, expertise, tenure]
        else:
            parts = [expertise, label, tenure]
        candidate = " | ".join(p for p in parts if p) or "Healthcare Operations Leader"
        candidate = candidate[:220]
        return {"mode": mode, "candidates": [{"headline": candidate, "chars": len(candidate)}]}

    @tool
    def generate_about(self) -> dict:
        """Generate a LinkedIn About draft of 2,600 characters or fewer plus its visible hook.

        Returns:
            Dictionary with the about text, hook and char count.
        """
        if self.config.profile is None:
            return {"error": "400 MISSING_FIELD", "message": "Create a profile first"}
        profile = self.config.profile
        opener = profile.basics.summary.strip()
        if not opener:
            label = profile.basics.label or "Healthcare Operations Leader"
            years = self._tenure_years(profile)
            tenure = "{} years".format(years) if years >= 1 else "decades"
            opener = (
                "I am a {} with {} of experience leading multi-site clinic operations, "
                "EHR optimization, budget management, and staff wellness.".format(label, tenure)
            )
        metric_hl = []
        other_hl = []
        for w in profile.work:
            for h in w.highlights:
                (metric_hl if _has_metric(h) else other_hl).append(h)
        chosen = (metric_hl + other_hl)[:3]
        acc_lines = "\n".join("- {}".format(h) for h in chosen)
        specialties = []
        for s in profile.skills:
            if s.name and s.name not in specialties:
                specialties.append(s.name)
        specs = ", ".join(specialties[:10]) or "Healthcare Operations, EHR, Budget Management, Staff Wellness"
        about = (
            "{opener}\n\nKey Accomplishments:\n{acc}\n\nSpecialties: {specs}\n\n"
            "Let's connect to discuss how I can help your organization achieve operational "
            "excellence and sustainable growth.".format(opener=opener, acc=acc_lines, specs=specs)
        )
        if len(about) > 2600:
            about = about[:2600].rstrip()
        return {"about": about, "hook": about[:300], "chars": len(about)}

    @tool
    def validate_linkedin_profile(self) -> dict:
        """Validate all LinkedIn profile draft fields against real LinkedIn character limits.

        Returns:
            Dictionary with a per-field validation report.
        """
        if self.config.profile is None:
            return {"error": "400 MISSING_FIELD", "message": "Profile draft is empty; create a profile first"}
        draft = self.config.linkedin_profile_draft
        report = {
            "headline": {"chars": len(draft.headline), "limit": 220, "ok": len(draft.headline) <= 220},
            "about": {"chars": len(draft.about), "limit": 2600, "ok": len(draft.about) <= 2600},
            "experience": [
                {
                    "work_id": e.work_id,
                    "chars": len(e.description),
                    "limit": 2000,
                    "ok": len(e.description) <= 2000,
                }
                for e in draft.experience
            ],
            "skills": {
                "count": len(draft.skills),
                "limit": 50,
                "ok": len(draft.skills) <= 50 and all(len(s) <= 80 for s in draft.skills),
            },
        }
        draft.last_checked_at = self._now()
        return report

    # -- LinkedIn posts ------------------------------------------------------

    @tool
    def create_post_draft(
        self,
        commentary: str = "",
        visibility: str = "PUBLIC",
        feed_distribution: str = "MAIN_FEED",
        is_reshare_disabled_by_author: bool = False,
        content: Optional[dict] = None,
    ) -> dict:
        """Create a local LinkedIn post draft mirroring the Posts API create request.

        Args:
            commentary: Post text, max 3,000 chars.
            visibility: Posts API visibility; PUBLIC only.
            feed_distribution: Posts API feedDistribution.
            is_reshare_disabled_by_author: Posts API field.
            content: Optional media or article object.

        Returns:
            Dictionary with the post object.
        """
        if self.config.profile is None:
            return {"error": "400 MISSING_FIELD", "message": "Create a profile first"}
        if not self.config.profile.linkedin.person_id.strip():
            return {
                "error": "400 MISSING_FIELD",
                "message": "person_id is required; set it via set_linkedin_profile_fields(person_id=...) or create_profile(linkedin={'person_id': ...})",
            }
        if not commentary or not str(commentary).strip():
            return {"error": "400 INVALID_VALUE_BLANK_FIELD", "message": "commentary cannot be blank"}
        if len(commentary) > 3000:
            return {
                "error": "400 FIELD_LENGTH_TOO_LONG",
                "message": "commentary length exceeds the allowed maximum. Reduce the length of the commentary or other text fields.",
            }
        if visibility != "PUBLIC":
            return {"error": "400 INVALID_VALUE_FOR_FIELD", "message": "visibility must be PUBLIC"}
        if feed_distribution not in ("MAIN_FEED", "NONE"):
            return {"error": "400 INVALID_VALUE_FOR_FIELD", "message": "feed_distribution must be MAIN_FEED or NONE"}
        parsed_content = None
        if content is not None:
            if not isinstance(content, dict):
                return {"error": "400 INVALID_VALUE_FOR_FIELD", "message": "content must be a media or article object"}
            if "article" in content:
                article = content.get("article")
                if isinstance(article, dict) and len(str(article.get("title", ""))) > 150:
                    return {
                        "error": "400 FIELD_LENGTH_TOO_LONG",
                        "message": "article title length exceeds the allowed maximum (150)",
                    }
            parsed_content = self._parse_post_content(content)
            if parsed_content is None:
                return {"error": "400 INVALID_VALUE_FOR_FIELD", "message": "content must be a media or article object"}
        now = self._now()
        self.config.counters.post_seq += 1
        post = LinkedinPost(
            id="draft:{}".format(self.config.counters.post_seq),
            author="urn:li:person:{}".format(self.config.profile.linkedin.person_id),
            commentary=commentary,
            visibility=visibility,
            distribution=PostDistribution(
                feedDistribution=feed_distribution,
                targetEntities=[],
                thirdPartyDistributionChannels=[],
            ),
            lifecycle_state="DRAFT",
            is_reshare_disabled_by_author=bool(is_reshare_disabled_by_author),
            content=parsed_content,
            created_at=now,
            last_modified_at=now,
            published_at=None,
            lifecycle_state_info=PostLifecycleInfo(isEditedByAuthor=False),
        )
        self.config.linkedin_posts[post.id] = post
        return post.model_dump()

    @tool
    def update_post_draft(
        self,
        post_id: str = "",
        commentary: Optional[str] = None,
        lifecycle_state: Optional[str] = None,
    ) -> dict:
        """Partially update a LinkedIn post draft using Posts API PARTIAL_UPDATE semantics.

        Args:
            post_id: Local draft id or post URN.
            commentary: New commentary text, max 3,000 chars.
            lifecycle_state: Only DRAFT is accepted for lifecycle recovery.

        Returns:
            Dictionary with HTTP status and the refreshed post.
        """
        post = self.config.linkedin_posts.get(post_id)
        if post is None:
            return {"error": "404 NOT_FOUND", "message": "Post not found"}
        if commentary is not None:
            if len(commentary) > 3000:
                return {
                    "error": "400 FIELD_LENGTH_TOO_LONG",
                    "message": "commentary length exceeds the allowed maximum. Reduce the length of the commentary or other text fields.",
                }
            if commentary != post.commentary:
                post.commentary = commentary
                post.lifecycle_state_info.isEditedByAuthor = True
        if lifecycle_state is not None:
            if lifecycle_state != "DRAFT":
                return {"error": "400 INVALID_VALUE_FOR_FIELD", "message": "lifecycle_state must be DRAFT"}
            if post.lifecycle_state == "PUBLISHED":
                return {"error": "409 CONFLICT", "message": "Published post cannot be reset to DRAFT"}
            post.lifecycle_state = "DRAFT"
        post.last_modified_at = self._now()
        return {"http_status": 204, "post": post.model_dump()}

    @tool
    def publish_post(self, post_id: str = "") -> dict:
        """Publish a LinkedIn post draft by mirroring the Posts API lifecycle transition.

        Args:
            post_id: Local draft id or post URN.

        Returns:
            Dictionary with the resulting post object.
        """
        post = self.config.linkedin_posts.get(post_id)
        if post is None:
            return {"error": "404 NOT_FOUND", "message": "Post not found"}
        if post.lifecycle_state == "PUBLISHED":
            return {"error": "409 CONFLICT", "message": "Post is already published and cannot be published again"}
        if post.lifecycle_state not in ("DRAFT", "PUBLISH_FAILED"):
            return {"error": "409 CONFLICT", "message": "Cannot publish a post in state " + str(post.lifecycle_state)}
        if self.config.profile is None or not self.config.profile.linkedin.person_id.strip():
            return {"error": "400 MISSING_FIELD", "message": "person_id is required to build the author URN"}
        post.lifecycle_state = "PUBLISH_REQUESTED"
        post.last_modified_at = self._now()
        if len(post.commentary) > 2800:
            post.lifecycle_state = "PUBLISH_FAILED"
            post.last_modified_at = self._now()
            return post.model_dump()
        self.config.counters.share_seq += 1
        new_id = "urn:li:share:{}".format(self.config.counters.share_seq)
        del self.config.linkedin_posts[post_id]
        post.id = new_id
        post.lifecycle_state = "PUBLISHED"
        post.published_at = self._now()
        post.last_modified_at = self._now()
        self.config.linkedin_posts[post.id] = post
        return post.model_dump()

    @tool
    def list_posts(self, sort_by: str = "LAST_MODIFIED", count: int = 10, start: int = 0) -> dict:
        """List posts authored by the current person with Posts API finder paging.

        Args:
            sort_by: Posts API sortBy value.
            count: Page size.
            start: Pagination start index.

        Returns:
            Dictionary with paging and elements.
        """
        if not isinstance(count, int) or isinstance(count, bool) or count <= 0:
            return {"error": "400 INVALID_VALUE_FOR_FIELD", "message": "count must be a positive integer"}
        if not isinstance(start, int) or isinstance(start, bool) or start < 0:
            return {"error": "400 INVALID_VALUE_FOR_FIELD", "message": "start must be a non-negative integer"}
        if sort_by not in ("LAST_MODIFIED", "CREATED"):
            return {"error": "400 INVALID_VALUE_FOR_FIELD", "message": "sort_by must be LAST_MODIFIED or CREATED"}
        if self.config.profile is None or not self.config.profile.linkedin.person_id.strip():
            return {"paging": {"start": start, "count": count, "links": []}, "elements": []}
        posts = list(self.config.linkedin_posts.values())
        if sort_by == "LAST_MODIFIED":
            posts.sort(key=lambda p: p.last_modified_at, reverse=True)
        else:
            posts.sort(key=lambda p: p.created_at, reverse=True)
        page = posts[start : start + count]
        return {
            "paging": {"start": start, "count": count, "links": []},
            "elements": [self._post_api_shape(p) for p in page],
        }

    @tool
    def get_post(self, post_id: str = "", view_context: str = "AUTHOR") -> dict:
        """Read a post in the verbatim Posts API response shape with an AUTHOR or READER view context.

        Args:
            post_id: Local draft id or post URN.
            view_context: AUTHOR or READER.

        Returns:
            Dictionary with the verbatim Posts API response shape.
        """
        post = self.config.linkedin_posts.get(post_id)
        if post is None:
            return {"error": "404 NOT_FOUND", "message": "Post not found or not visible in this viewContext"}
        if view_context not in ("AUTHOR", "READER"):
            return {"error": "400 INVALID_VALUE_FOR_FIELD", "message": "view_context must be AUTHOR or READER"}
        if view_context == "READER" and post.lifecycle_state != "PUBLISHED":
            return {"error": "404 NOT_FOUND", "message": "Post not found or not visible in this viewContext"}
        return self._post_api_shape(post)

    @tool
    def delete_post(self, post_id: str = "") -> dict:
        """Delete a LinkedIn post idempotently.

        Args:
            post_id: Local draft id or post URN.

        Returns:
            Dictionary with the HTTP status.
        """
        if not isinstance(post_id, str) or not post_id.strip():
            return {"error": "400 INVALID_URN_TYPE", "message": "Invalid post id format"}
        if post_id in self.config.linkedin_posts:
            del self.config.linkedin_posts[post_id]
        return {"http_status": 204}


TOOL_CLASS = CareerDraftWorkspace
