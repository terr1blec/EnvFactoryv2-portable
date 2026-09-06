"""Bounded web research environment for comparing three Texas graduate programs
in healthcare administration (UT Dallas MS-HCLM, UNT MS-HSA, UNT Health online MHA).

The agent searches and fetches 12 indexed official university pages, extracts
normalized program facts, assembles side-by-side comparisons, and persists
source-cited research notes.
"""

import re
from typing import Dict, List, Optional
from urllib.parse import urlparse

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

UTD_CATALOG = "https://catalog.utdallas.edu/2025/graduate/programs/jsom/healthcare-management"
UTD_TUITION = "https://hclm.utdallas.edu/admissions/tuition-and-financial-aid/"
UTD_ADMISSION = "https://jindal.utdallas.edu/admission-requirements/masters/"
UTD_PROGRAM = "https://jindal.utdallas.edu/healthcare-management/ms-healthcare-management/"
UNT_ONLINE = "https://online.unt.edu/programs/graduate/health-services-administration.html"
UNT_PAHS = "https://pahs.unt.edu/academics/health-services-admin-ms.html"
UNT_EDU = "https://www.unt.edu/academics/programs/health-services-administration-masters.html"
UNT_CATALOG = "https://catalog.unt.edu/preview_program.php?catoid=39&poid=20857&returnto=4523"
UNTHSC_ONLINE_MHA = "https://www.unthealth.edu/tcom/public-health/online-master-of-health-administration.html"
UNTHSC_CURRICULUM = "https://www.unthealth.edu/tcom/public-health/mha-master-health-administration-online-2026-2027.html"
UNTHSC_TUITION = "https://www.unthealth.edu/tuition-and-fees/tcom-tuition-and-fees/cph-master-of-health-administration-online-year-1.html"
UNTHSC_NEWS = "https://www.unthealth.edu/newsroom/story/hscs-mha-online-program-ranked-as-one-of-the-best-in-texas-by-edumed-org.html"

ALLOWED_DIMENSIONS = [
    "credits",
    "cost",
    "curriculum",
    "start_dates",
    "deadlines",
    "format",
    "accreditation",
    "admission_requirements",
]

DEFAULT_DIMENSIONS = ["credits", "cost", "curriculum", "start_dates", "deadlines"]

_TERM_INDEX = {"fall": 0, "spring": 1, "summer": 2}
_CATEGORY_ORDER = {
    "core": 0,
    "concentration": 1,
    "elective": 2,
    "capstone": 3,
    "internship": 4,
    "prerequisite": 5,
}
_MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}

_INSTITUTION_LABELS = {
    "utd": "UT Dallas (JSOM)",
    "unt": "University of North Texas (PAHS/RHS)",
    "unthsc": "UNT Health (TCOM)",
}

# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------


class Institution(BaseModel):
    """A university behind one of the three compared programs."""

    institution_id: str = Field(..., description="Primary key, one of utd, unt, unthsc.")
    name: str = Field(..., description="Official institution name.")
    system: str = Field(..., description="UT System or UNT System.")
    city_state: str = Field(..., description="Campus location, e.g. Richardson, TX.")
    website: str = Field(..., description="Official root domain.")
    source_url: str = Field(..., description="Official page from which the record was derived.")


class Program(BaseModel):
    """One of the three compare targets; the central entity of the environment."""

    program_id: str = Field(..., description="Primary key: utd-ms-hclm, unt-ms-hsa, or unthsc-mha-online.")
    name: str = Field(..., description="Official degree name.")
    degree: str = Field(..., description="MS or MHA.")
    institution_id: str = Field(..., description="Foreign key to Institution.")
    college_school: str = Field(..., description="College or school and department offering the program.")
    format: str = Field(..., description="Delivery format, including online or on-campus details.")
    total_credits: int = Field(..., ge=0, description="Published total curriculum credits: 36, 39, or 48.")
    estimated_duration: Optional[str] = Field(default=None, description="Published completion duration, or null when not stated.")
    accreditation: Optional[str] = Field(default=None, description="Accreditation or candidate status, or null when not stated on fetched pages.")
    application_system: str = Field(..., description="Application portal or system used by the program.")
    gre_required: bool = Field(..., description="Whether GRE or GMAT is required.")
    work_experience_required: str = Field(..., description="Published work experience requirement or policy.")
    admission_requirements: List[str] = Field(default_factory=list, description="Official admission requirement bullets.")
    next_start_date: Optional[str] = Field(default=None, description="Published next specific start date when one is named, otherwise null.")
    start_terms: List[str] = Field(default_factory=list, description="Terms in which the program admits, e.g. fall, spring, summer.")
    canonical_url: str = Field(..., description="Program home page used as the fetch target and comparison source.")


class Course(BaseModel):
    """A curriculum entry returned by get_curriculum."""

    course_id: str = Field(..., description="Primary key slug, e.g. hmgt6320.")
    program_id: str = Field(..., description="Foreign key to the owning Program.")
    code: str = Field(..., description="Official course code, e.g. HMGT 6320.")
    title: str = Field(..., description="Official course title.")
    credits: int = Field(..., ge=0, description="Semester credit hours for the course.")
    category: str = Field(..., description="core, elective, concentration, capstone, internship, or prerequisite.")
    term_sequence: Optional[str] = Field(default=None, description="Published term placement, or null when not published.")
    description: str = Field(..., description="Short official description.")
    source_url: str = Field(..., description="Official page from which the course fact was extracted.")


class Deadline(BaseModel):
    """An application deadline fact returned by get_admission_deadlines."""

    deadline_id: str = Field(..., description="Primary key slug, e.g. utd-ms-hclm-fall-2027.")
    program_id: str = Field(..., description="Foreign key to the owning Program.")
    term: str = Field(..., description="fall, spring, or summer.")
    cycle_label: str = Field(..., description="Human-readable cycle, e.g. Fall 2027.")
    application_opens: Optional[str] = Field(default=None, description="Published opening date or null.")
    priority_deadline: Optional[str] = Field(default=None, description="Recommended or priority deadline, or null.")
    close_date: str = Field(..., description="Final date the application closes; UNT RHS deadlines close at 5:00 p.m. CT.")
    notes: Optional[str] = Field(default=None, description="Additional deadline notes, or null.")
    source_url: str = Field(..., description="Official page from which the deadline was extracted.")


class TuitionEstimate(BaseModel):
    """Cost data returned by get_tuition_estimate."""

    estimate_id: str = Field(..., description="Primary key slug, e.g. utd-ms-hclm-total.")
    program_id: str = Field(..., description="Foreign key to the owning Program.")
    residency: str = Field(..., description="tx_resident, nonresident, or any.")
    basis: str = Field(..., description="per_credit, per_class, total_program, or fee_line_item.")
    amount: float = Field(..., ge=0, description="USD amount.")
    credits: Optional[int] = Field(default=None, ge=0, description="Credits the estimate covers, when applicable; otherwise null.")
    note: Optional[str] = Field(default=None, description="Explanatory note about the figure, or null.")
    source_url: str = Field(..., description="Official page from which the estimate was extracted.")


class Page(BaseModel):
    """A fetched official web page."""

    url: str = Field(..., description="Primary key and official page URL.")
    site: str = Field(..., description="Domain of the page.")
    title: str = Field(..., description="Page title.")
    retrieved_at: str = Field(default="", description="ISO-8601 UTC timestamp of the fetch.")
    content: str = Field(default="", description="Markdown body of the page.")


class SearchResult(BaseModel):
    """An output row of web_search."""

    title: str = Field(..., description="Page title.")
    url: str = Field(..., description="Indexed page URL.")
    site: str = Field(..., description="Domain of the page.")
    snippet: str = Field(..., description="About 200 characters around the best keyword match.")
    last_updated: Optional[str] = Field(default=None, description="Page last-updated date when published, otherwise null.")


class ResearchNote(BaseModel):
    """A mutable source-cited research finding."""

    note_id: str = Field(..., description="Primary key slug, e.g. note-0001.")
    program_id: str = Field(..., description="Foreign key to the owning Program.")
    dimension: str = Field(..., description="Comparison dimension for the finding.")
    finding: str = Field(..., description="Saved research finding text.")
    source_url: str = Field(..., description="Previously fetched official page URL cited as the source.")
    created_at: str = Field(..., description="ISO-8601 UTC timestamp of note creation.")


class ComparisonProgram(BaseModel):
    """A program label inside a Comparison."""

    program_id: str = Field(..., description="Selected program identifier.")
    name: str = Field(..., description="Official program name.")
    institution: str = Field(..., description="Institution label for the program.")


class ComparisonRow(BaseModel):
    """One dimension row of a Comparison."""

    dimension: str = Field(..., description="Comparison dimension.")
    values: Dict[str, str] = Field(default_factory=dict, description="Formatted value per program_id.")


class Comparison(BaseModel):
    """The derived side-by-side deliverable produced by compare_programs."""

    comparison_id: str = Field(..., description="Generated identifier for this comparison.")
    generated_at: str = Field(..., description="ISO-8601 UTC timestamp when the comparison was generated.")
    programs: List[ComparisonProgram] = Field(default_factory=list, description="Selected program labels.")
    dimensions: List[str] = Field(default_factory=list, description="Dimensions included in this comparison.")
    rows: List[ComparisonRow] = Field(default_factory=list, description="One row per dimension with per-program formatted values.")
    notes: List[ResearchNote] = Field(default_factory=list, description="Saved research notes for the selected programs.")


# ---------------------------------------------------------------------------
# Static reference data builders
# ---------------------------------------------------------------------------


def _default_institutions() -> Dict[str, Institution]:
    return {
        "utd": Institution(
            institution_id="utd",
            name="The University of Texas at Dallas",
            system="UT System",
            city_state="Richardson, TX",
            website="https://www.utdallas.edu",
            source_url=UTD_CATALOG,
        ),
        "unt": Institution(
            institution_id="unt",
            name="University of North Texas",
            system="UNT System",
            city_state="Denton, TX",
            website="https://www.unt.edu",
            source_url=UNT_ONLINE,
        ),
        "unthsc": Institution(
            institution_id="unthsc",
            name="University of North Texas Health Science Center",
            system="UNT System",
            city_state="Fort Worth, TX",
            website="https://www.unthealth.edu",
            source_url=UNTHSC_ONLINE_MHA,
        ),
    }


def _default_programs() -> Dict[str, Program]:
    return {
        "utd-ms-hclm": Program(
            program_id="utd-ms-hclm",
            name="Master of Science in Healthcare Leadership and Management",
            degree="MS",
            institution_id="utd",
            college_school="Naveen Jindal School of Management (JSOM)",
            format="On-campus (all core courses also available online)",
            total_credits=36,
            estimated_duration=None,
            accreditation=None,
            application_system="UT Dallas Graduate Admissions online application",
            gre_required=False,
            work_experience_required="Not required (applicants without experience regularly admitted)",
            admission_requirements=[
                "One letter of recommendation",
                "A statement of purpose/essay",
                "A resume",
                "GRE/GMAT scores (optional)",
            ],
            next_start_date=None,
            start_terms=["fall", "spring", "summer"],
            canonical_url=UTD_CATALOG,
        ),
        "unt-ms-hsa": Program(
            program_id="unt-ms-hsa",
            name="Master of Science in Health Services Administration",
            degree="MS",
            institution_id="unt",
            college_school="College of Public Affairs and Health Sciences (PAHS), Dept. of Rehabilitation & Health Services",
            format="100% Online",
            total_credits=39,
            estimated_duration="2 years",
            accreditation="CAHME candidate status (not accredited)",
            application_system="GradCAS (new streamlined UNT system for Fall 2026 onward)",
            gre_required=False,
            work_experience_required="Not required; program fits applicants with a few years of healthcare experience, but motivated applicants with minimal experience are considered",
            admission_requirements=[
                "Holistic review",
                "Self-statement (double-spaced essay)",
                "One professional letter of recommendation on letterhead with signature",
                "Official transcripts",
                "Possible faculty interview (phone/Zoom)",
                "Typical GPA 3.0+ (last 60 hours) or 3.4+ (completed master's)",
                "Rolling admissions via GradCAS",
            ],
            next_start_date="2027-01-11",
            start_terms=["summer", "fall", "spring"],
            canonical_url=UNT_ONLINE,
        ),
        "unthsc-mha-online": Program(
            program_id="unthsc-mha-online",
            name="MHA - Online",
            degree="MHA",
            institution_id="unthsc",
            college_school="Texas College of Osteopathic Medicine (TCOM), Dept. of Health Administration and Health Policy",
            format="100% Online (8-week accelerated terms)",
            total_credits=48,
            estimated_duration="3 years part-time (1 course per 8-week term)",
            accreditation="CAHME accredited (7-year re-accreditation); department CEPH-accredited; institution SACSCOC-accredited",
            application_system="SOPHAS",
            gre_required=False,
            work_experience_required="Minimum of 2 years relevant healthcare management or clinical experience and be gainfully employed in the field",
            admission_requirements=[
                "Bachelor's degree",
                "Official transcripts",
                "3 letters of recommendation",
                "Resume/CV",
                "3 essay responses",
                "$75 processing fee plus SOPHAS fees",
                "International: WES ICAP, TOEFL 85+ / IELTS 6.5+",
                "Cumulative GPA 3.0+ eligible for automatic admission",
            ],
            next_start_date=None,
            start_terms=["fall", "spring"],
            canonical_url=UNTHSC_ONLINE_MHA,
        ),
    }


def _default_courses() -> List[Course]:
    utd_catalog = UTD_CATALOG
    unt_online = UNT_ONLINE
    unthsc_curr = UNTHSC_CURRICULUM
    courses = [
        # ---- UTD MS-HCLM core (27 SCH) ----
        Course(course_id="hmgt6311", program_id="utd-ms-hclm", code="HMGT 6311", title="Healthcare Financial and Operations Accounting", credits=3, category="core", term_sequence=None, description="Financial and operations accounting for healthcare organizations.", source_url=utd_catalog),
        Course(course_id="hmgt6320", program_id="utd-ms-hclm", code="HMGT 6320", title="The American Healthcare System", credits=3, category="core", term_sequence=None, description="Overview of the American healthcare system, its structure, financing, and delivery.", source_url=utd_catalog),
        Course(course_id="hmgt6321", program_id="utd-ms-hclm", code="HMGT 6321", title="Strategic Leadership of Healthcare Organizations", credits=3, category="core", term_sequence=None, description="Strategic leadership of healthcare organizations, governance, and change.", source_url=utd_catalog),
        Course(course_id="hmgt6323", program_id="utd-ms-hclm", code="HMGT 6323", title="Healthcare Informatics", credits=3, category="core", term_sequence=None, description="Healthcare informatics, data systems, and technology in healthcare delivery.", source_url=utd_catalog),
        Course(course_id="hmgt6324", program_id="utd-ms-hclm", code="HMGT 6324", title="Healthcare Negotiation and Dispute Resolution", credits=3, category="core", term_sequence=None, description="Negotiation and dispute resolution in healthcare settings.", source_url=utd_catalog),
        Course(course_id="hmgt6325", program_id="utd-ms-hclm", code="HMGT 6325", title="Healthcare Operations Management", credits=3, category="core", term_sequence=None, description="Healthcare operations management, process design, and performance improvement.", source_url=utd_catalog),
        Course(course_id="hmgt6330", program_id="utd-ms-hclm", code="HMGT 6330", title="Healthcare Law, Policy and Regulation", credits=3, category="core", term_sequence=None, description="Healthcare law, policy and regulation affecting healthcare organizations.", source_url=utd_catalog),
        Course(course_id="hmgt6331", program_id="utd-ms-hclm", code="HMGT 6331", title="Healthcare Economics", credits=3, category="core", term_sequence=None, description="Healthcare economics, markets, and reimbursement.", source_url=utd_catalog),
        Course(course_id="hmgt6332", program_id="utd-ms-hclm", code="HMGT 6332", title="Quality Improvement in Healthcare: Six Sigma and Beyond", credits=3, category="core", term_sequence=None, description="Quality improvement in healthcare using Six Sigma and related methods.", source_url=utd_catalog),
        Course(course_id="mas6102", program_id="utd-ms-hclm", code="MAS 6102", title="Professional Development", credits=1, category="prerequisite", term_sequence=None, description="Professional development prerequisite (1 SCH, no degree credit).", source_url=utd_catalog),
        Course(course_id="utd-elective-1", program_id="utd-ms-hclm", code="Elective", title="Graduate Elective (Healthcare Management)", credits=3, category="elective", term_sequence=None, description="Approved graduate elective; optional concentrations include Healthcare Informatics, Healthcare Internal Auditing, Quality Improvement, and Supply Chain Management.", source_url=utd_catalog),
        Course(course_id="utd-elective-2", program_id="utd-ms-hclm", code="Elective", title="Graduate Elective (Healthcare Management)", credits=3, category="elective", term_sequence=None, description="Approved graduate elective; optional concentrations include Healthcare Informatics, Healthcare Internal Auditing, Quality Improvement, and Supply Chain Management.", source_url=utd_catalog),
        Course(course_id="utd-elective-3", program_id="utd-ms-hclm", code="Elective", title="Graduate Elective (Healthcare Management)", credits=3, category="elective", term_sequence=None, description="Approved graduate elective; optional concentrations include Healthcare Informatics, Healthcare Internal Auditing, Quality Improvement, and Supply Chain Management.", source_url=utd_catalog),
        # ---- UNT MS-HSA (11 verified courses, 33 SCH) ----
        Course(course_id="hlsv5300", program_id="unt-ms-hsa", code="HLSV 5300", title="Information Systems for Healthcare Management", credits=3, category="core", term_sequence=None, description="Information systems for healthcare management.", source_url=unt_online),
        Course(course_id="hlsv5400", program_id="unt-ms-hsa", code="HLSV 5400", title="Health Delivery Systems", credits=3, category="core", term_sequence=None, description="Health delivery systems in the United States.", source_url=unt_online),
        Course(course_id="hlsv5450", program_id="unt-ms-hsa", code="HLSV 5450", title="Health Services Administration", credits=3, category="core", term_sequence=None, description="Principles of health services administration.", source_url=unt_online),
        Course(course_id="hlsv5500", program_id="unt-ms-hsa", code="HLSV 5500", title="Healthcare Quality Management", credits=3, category="core", term_sequence=None, description="Quality management in healthcare organizations.", source_url=unt_online),
        Course(course_id="hlsv5550", program_id="unt-ms-hsa", code="HLSV 5550", title="Health Insurance and Managed Care", credits=3, category="core", term_sequence=None, description="Health insurance, managed care, and reimbursement.", source_url=unt_online),
        Course(course_id="hlsv5710", program_id="unt-ms-hsa", code="HLSV 5710", title="Theories and Measures for Health and Wellness", credits=3, category="core", term_sequence=None, description="Theories and measures for health and wellness.", source_url=unt_online),
        Course(course_id="hlsv5740", program_id="unt-ms-hsa", code="HLSV 5740", title="Financial Issues in Health Services Administration", credits=3, category="core", term_sequence=None, description="Financial issues in health services administration.", source_url=unt_online),
        Course(course_id="hlsv5820", program_id="unt-ms-hsa", code="HLSV 5820", title="Marketing Health Services", credits=3, category="core", term_sequence=None, description="Marketing of health services.", source_url=unt_online),
        Course(course_id="hlsv5860", program_id="unt-ms-hsa", code="HLSV 5860", title="Healthcare Economics", credits=3, category="core", term_sequence=None, description="Economics of healthcare markets.", source_url=unt_online),
        Course(course_id="hlsv5880", program_id="unt-ms-hsa", code="HLSV 5880", title="Health Care Law and Ethics", credits=3, category="core", term_sequence=None, description="Health care law and ethics.", source_url=unt_online),
        Course(course_id="hlsv5940", program_id="unt-ms-hsa", code="HLSV 5940", title="Health Services Administration Capstone", credits=3, category="capstone", term_sequence=None, description="Capstone in health services administration.", source_url=unt_online),
        # ---- UNT Health online MHA (48 SCH) ----
        Course(course_id="hmap5300", program_id="unthsc-mha-online", code="HMAP 5300", title="Introduction to Health Management and Policy", credits=3, category="core", term_sequence="Semester 1: Fall", description="Introduction to health management and policy.", source_url=unthsc_curr),
        Course(course_id="hmap5302", program_id="unthsc-mha-online", code="HMAP 5302", title="Healthcare Data Management and Analysis", credits=3, category="core", term_sequence="Semester 1: Fall", description="Healthcare data management and analysis.", source_url=unthsc_curr),
        Course(course_id="hmap5306", program_id="unthsc-mha-online", code="HMAP 5306", title="Health Finance I", credits=3, category="core", term_sequence="Semester 1: Fall", description="Health finance fundamentals.", source_url=unthsc_curr),
        Course(course_id="hmap5314", program_id="unthsc-mha-online", code="HMAP 5314", title="Health Insurance and Managed Care", credits=3, category="core", term_sequence="Semester 1: Fall", description="Health insurance and managed care.", source_url=unthsc_curr),
        Course(course_id="hmap5310", program_id="unthsc-mha-online", code="HMAP 5310", title="Healthcare Operations Management", credits=3, category="core", term_sequence="Semester 2: Spring", description="Healthcare operations management.", source_url=unthsc_curr),
        Course(course_id="hmap5312", program_id="unthsc-mha-online", code="HMAP 5312", title="Process Improvement", credits=3, category="core", term_sequence="Semester 2: Spring", description="Process improvement in healthcare.", source_url=unthsc_curr),
        Course(course_id="hmap5116", program_id="unthsc-mha-online", code="HMAP 5116", title="MHA Internship I", credits=1, category="internship", term_sequence="Semester 2: Spring", description="MHA internship I.", source_url=unthsc_curr),
        Course(course_id="hmap5216", program_id="unthsc-mha-online", code="HMAP 5216", title="MHA Internship II", credits=2, category="internship", term_sequence="Semester 3: Summer", description="MHA internship II.", source_url=unthsc_curr),
        Course(course_id="hmap5324", program_id="unthsc-mha-online", code="HMAP 5324", title="Strategic Management & Health Economics", credits=3, category="core", term_sequence="Semester 4: Fall", description="Strategic management and health economics.", source_url=unthsc_curr),
        Course(course_id="hmap5326", program_id="unthsc-mha-online", code="HMAP 5326", title="Health Finance II", credits=3, category="core", term_sequence="Semester 4: Fall", description="Advanced health finance.", source_url=unthsc_curr),
        Course(course_id="hmap5330", program_id="unthsc-mha-online", code="HMAP 5330", title="Healthcare Operations Management II", credits=3, category="core", term_sequence="Semester 4: Fall", description="Advanced healthcare operations management.", source_url=unthsc_curr),
        Course(course_id="hmap5328", program_id="unthsc-mha-online", code="HMAP 5328", title="Organizational Leadership", credits=3, category="core", term_sequence="Semester 5: Spring", description="Organizational leadership in healthcare.", source_url=unthsc_curr),
        Course(course_id="hmap5320", program_id="unthsc-mha-online", code="HMAP 5320", title="Health Care Law", credits=3, category="core", term_sequence="Semester 5: Spring", description="Health care law.", source_url=unthsc_curr),
        Course(course_id="hmap5338", program_id="unthsc-mha-online", code="HMAP 5338", title="Master of Healthcare Administration Capstone", credits=3, category="capstone", term_sequence="Semester 5: Spring", description="MHA capstone.", source_url=unthsc_curr),
        Course(course_id="hmap-elective-1", program_id="unthsc-mha-online", code="HMAP XXXX", title="Elective", credits=3, category="elective", term_sequence="Semester 4: Fall", description="Approved elective (HMAP XXXX).", source_url=unthsc_curr),
        Course(course_id="hmap-elective-2", program_id="unthsc-mha-online", code="HMAP XXXX", title="Elective", credits=3, category="elective", term_sequence="Semester 5: Spring", description="Approved elective (HMAP XXXX).", source_url=unthsc_curr),
        Course(course_id="hmap-elective-3", program_id="unthsc-mha-online", code="HMAP XXXX", title="Elective", credits=3, category="elective", term_sequence="Semester 5: Spring", description="Approved elective (HMAP XXXX).", source_url=unthsc_curr),
    ]
    return courses


def _default_deadlines() -> List[Deadline]:
    return [
        Deadline(deadline_id="utd-ms-hclm-fall-2027", program_id="utd-ms-hclm", term="fall", cycle_label="Fall 2027", application_opens="July 1 (year prior)", priority_deadline="May 1, 2027", close_date="Aug 1, 2027", notes="Rolling review; materials due 5:00 p.m. CT on deadline day", source_url=UTD_ADMISSION),
        Deadline(deadline_id="utd-ms-hclm-spring-2027", program_id="utd-ms-hclm", term="spring", cycle_label="Spring 2027", application_opens="January 15 (year prior)", priority_deadline="Oct 1, 2026", close_date="Dec 1, 2026", notes="Rolling review; materials due 5:00 p.m. CT on deadline day", source_url=UTD_ADMISSION),
        Deadline(deadline_id="utd-ms-hclm-summer-2027", program_id="utd-ms-hclm", term="summer", cycle_label="Summer 2027", application_opens="July 1 (year prior)", priority_deadline="Mar 1, 2027", close_date="May 1, 2027", notes="Rolling review; materials due 5:00 p.m. CT on deadline day", source_url=UTD_ADMISSION),
        Deadline(deadline_id="unt-ms-hsa-fall-2026", program_id="unt-ms-hsa", term="fall", cycle_label="Fall 2026", application_opens=None, priority_deadline=None, close_date="Aug 1, 2026 5:00 PM CT", notes="Rolling admissions via GradCAS; materials due 5:00 p.m. CT on close date", source_url=UNT_PAHS),
        Deadline(deadline_id="unt-ms-hsa-spring-2027", program_id="unt-ms-hsa", term="spring", cycle_label="Spring 2027", application_opens=None, priority_deadline=None, close_date="Jan 4, 2027 5:00 PM CT", notes="Rolling admissions via GradCAS; materials due 5:00 p.m. CT on close date", source_url=UNT_PAHS),
        Deadline(deadline_id="unt-ms-hsa-summer-2027", program_id="unt-ms-hsa", term="summer", cycle_label="Summer 2027", application_opens=None, priority_deadline=None, close_date="May 1, 2027 5:00 PM CT", notes="Rolling admissions via GradCAS; materials due 5:00 p.m. CT on close date", source_url=UNT_PAHS),
        Deadline(deadline_id="unt-ms-hsa-fall-2027", program_id="unt-ms-hsa", term="fall", cycle_label="Fall 2027", application_opens=None, priority_deadline=None, close_date="Aug 1, 2027 5:00 PM CT", notes="Rolling admissions via GradCAS; materials due 5:00 p.m. CT on close date", source_url=UNT_PAHS),
        Deadline(deadline_id="unthsc-mha-online-fall", program_id="unthsc-mha-online", term="fall", cycle_label="Fall enrollment", application_opens=None, priority_deadline=None, close_date="July 1", notes="Reviewed once complete and verified by SOPHAS", source_url=UNTHSC_ONLINE_MHA),
        Deadline(deadline_id="unthsc-mha-online-spring", program_id="unthsc-mha-online", term="spring", cycle_label="Spring enrollment", application_opens=None, priority_deadline=None, close_date="December 1", notes="Reviewed once complete and verified by SOPHAS", source_url=UNTHSC_ONLINE_MHA),
    ]


def _default_tuition_estimates() -> List[TuitionEstimate]:
    return [
        TuitionEstimate(estimate_id="utd-ms-hclm-perclass", program_id="utd-ms-hclm", residency="any", basis="per_class", amount=4292.0, credits=None, note="Cost Per Class (HCLM tuition page)", source_url=UTD_TUITION),
        TuitionEstimate(estimate_id="utd-ms-hclm-total", program_id="utd-ms-hclm", residency="any", basis="total_program", amount=38628.0, credits=36, note="Total Program Cost (36 credits, on-campus)", source_url=UTD_TUITION),
        TuitionEstimate(estimate_id="unt-ms-hsa-total-tx", program_id="unt-ms-hsa", residency="tx_resident", basis="total_program", amount=18000.0, credits=39, note="Estimated TX resident tuition & fees (~$18K, 39 SCH)", source_url=UNT_ONLINE),
        TuitionEstimate(estimate_id="unthsc-mha-online-fee-board", program_id="unthsc-mha-online", residency="any", basis="fee_line_item", amount=174.0, credits=None, note="Board Authorized fee (per semester, Year 1)", source_url=UNTHSC_TUITION),
        TuitionEstimate(estimate_id="unthsc-mha-online-fee-designated", program_id="unthsc-mha-online", residency="any", basis="fee_line_item", amount=510.0, credits=None, note="Board Designated Tuition (per semester, Year 1)", source_url=UNTHSC_TUITION),
        TuitionEstimate(estimate_id="unthsc-mha-online-fee-academic", program_id="unthsc-mha-online", residency="any", basis="fee_line_item", amount=18.0, credits=None, note="Instructional Fee - Academic Resources Fee (per semester, Year 1)", source_url=UNTHSC_TUITION),
    ]


def _default_pages() -> Dict[str, Page]:
    return {
        UTD_CATALOG: Page(
            url=UTD_CATALOG,
            site="catalog.utdallas.edu",
            title="Healthcare Leadership and Management Program - UT Dallas 2025 Graduate Catalog - The University of Texas at Dallas",
            content=(
                "# Naveen Jindal School of Management\n"
                "\n"
                "## Master of Science in Healthcare Leadership and Management\n"
                "\n"
                "36 semester credit hours minimum\n"
                "\n"
                "### Admission Requirements\n"
                "- One letter of recommendation.\n"
                "- A statement of purpose/essay.\n"
                "- A resume.\n"
                "- GRE/GMAT scores (optional).\n"
                "\n"
                "### Degree Requirements\n"
                "Core Courses: 27 semester credit hours\n"
                "- HMGT 6311 Healthcare Financial and Operations Accounting\n"
                "- HMGT 6320 The American Healthcare System\n"
                "- HMGT 6321 Strategic Leadership of Healthcare Organizations\n"
                "- HMGT 6323 Healthcare Informatics\n"
                "- HMGT 6324 Healthcare Negotiation and Dispute Resolution\n"
                "- HMGT 6325 Healthcare Operations Management\n"
                "- HMGT 6330 Healthcare Law, Policy and Regulation\n"
                "- HMGT 6331 Healthcare Economics\n"
                "- HMGT 6332 Quality Improvement in Healthcare: Six Sigma and Beyond\n"
                "\n"
                "Prerequisite\n"
                "- MAS 6102 Professional Development (1 SCH, no degree credit)\n"
                "\n"
                "Electives: 9 semester credit hours\n"
                "- Optional concentrations: Healthcare Informatics, Healthcare Internal Auditing, Quality Improvement, Supply Chain Management"
            ),
        ),
        UTD_TUITION: Page(
            url=UTD_TUITION,
            site="hclm.utdallas.edu",
            title="Tuition and Financial Aid - Healthcare Leadership and Management for Professionals",
            content=(
                "# Tuition and Financial Aid\n"
                "\n"
                "## MS Healthcare Leadership and Management\n"
                "\n"
                "- On-Campus\n"
                "- 36 credits\n"
                "- Cost Per Class $4,292\n"
                "- Total Program Cost $38,628\n"
                "\n"
                "Cost varies depending on residency status.\n"
                "Financial aid available through the UT Dallas Office of Financial Aid."
            ),
        ),
        UTD_ADMISSION: Page(
            url=UTD_ADMISSION,
            site="jindal.utdallas.edu",
            title="MS Admission Requirements - UT Dallas Naveen Jindal School of Management",
            content=(
                "# Master's Admission Requirements - Naveen Jindal School of Management\n"
                "\n"
                "GRE/GMAT are not required; scores are only used if provided.\n"
                "Applications complete by the deadline are reviewed in order.\n"
                "Materials are due 5:00 p.m. CT on the deadline day.\n"
                "\n"
                "UT Dallas Graduate Admissions online application.\n"
                "\n"
                "Deadlines:\n"
                "- Fall: priority May 1; closes Aug 1; opens July 1 (year prior).\n"
                "- Spring: priority Oct 1; closes Dec 1; opens January 15 (year prior).\n"
                "- Summer: priority Mar 1; closes May 1; opens July 1 (year prior)."
            ),
        ),
        UTD_PROGRAM: Page(
            url=UTD_PROGRAM,
            site="jindal.utdallas.edu",
            title="MS in Healthcare Management - UT Dallas Jindal School of Management",
            content=(
                "# MS in Healthcare Management - Jindal School of Management\n"
                "\n"
                "- On-campus (all core courses also available online)\n"
                "- 36 credit hours\n"
                "- Healthcare Leadership and Management\n"
                "- Taught by JSOM faculty\n"
                "- Flexible electives and optional concentrations"
            ),
        ),
        UNT_ONLINE: Page(
            url=UNT_ONLINE,
            site="online.unt.edu",
            title="MS in Health Services Administration - UNT Online",
            content=(
                "# MS in Health Services Administration - UNT Online\n"
                "\n"
                "- 100% Online\n"
                "- 13 courses / 39 credit hours\n"
                "- 2 years\n"
                "- CAHME candidate status (not accredited)\n"
                "- No GRE requirement\n"
                "- Next Start Date January 11, 2027\n"
                "- Estimated TX resident tuition & fees ~$18K\n"
                "- Estimate varies by state residency\n"
                "\n"
                "Required courses (each 3 credits):\n"
                "- HLSV 5300 Information Systems for Healthcare Management\n"
                "- HLSV 5400 Health Delivery Systems\n"
                "- HLSV 5450 Health Services Administration\n"
                "- HLSV 5500 Healthcare Quality Management\n"
                "- HLSV 5550 Health Insurance and Managed Care\n"
                "- HLSV 5710 Theories and Measures for Health and Wellness\n"
                "- HLSV 5740 Financial Issues in Health Services Administration\n"
                "- HLSV 5820 Marketing Health Services\n"
                "- HLSV 5860 Healthcare Economics\n"
                "- HLSV 5880 Health Care Law and Ethics\n"
                "- HLSV 5940 Health Services Administration Capstone"
            ),
        ),
        UNT_PAHS: Page(
            url=UNT_PAHS,
            site="pahs.unt.edu",
            title="MS in Health Services Administration - UNT College of Public Affairs and Health Sciences",
            content=(
                "# MS in Health Services Administration\n"
                "\n"
                "College of Public Affairs and Health Sciences (PAHS), Dept. of Rehabilitation & Health Services\n"
                "\n"
                "- Summer, fall and spring admissions\n"
                "- GradCAS application (new streamlined UNT system for Fall 2026 onward)\n"
                "- Rolling admissions\n"
                "\n"
                "Deadlines:\n"
                "- Fall 2026 closes Aug 1, 2026 (5:00 p.m. CT)\n"
                "- Spring 2027 closes Jan 4, 2027\n"
                "- Summer 2027 closes May 1, 2027\n"
                "- Fall 2027 closes Aug 1, 2027\n"
                "\n"
                "Admission requirements:\n"
                "- Holistic review\n"
                "- Self-statement (double-spaced essay)\n"
                "- One professional letter of recommendation on letterhead with signature\n"
                "- Transcripts\n"
                "- Possible faculty interview (phone/Zoom)\n"
                "- Typical GPA 3.0+ (last 60 hours) or 3.4+ (completed master's)"
            ),
        ),
        UNT_EDU: Page(
            url=UNT_EDU,
            site="www.unt.edu",
            title="Health Services Administration, M.S. - University of North Texas",
            content=(
                "# Health Services Administration, M.S. - University of North Texas\n"
                "\n"
                "- 2 years\n"
                "- 100% online\n"
                "- Offered through the College of Public Affairs and Health Sciences"
            ),
        ),
        UNT_CATALOG: Page(
            url=UNT_CATALOG,
            site="catalog.unt.edu",
            title="Health Services Administration MS - UNT Graduate Catalog",
            content=(
                "# Health Services Administration - Master of Science\n"
                "\n"
                "39 semester credit hours (13 required courses)\n"
                "\n"
                "Required courses (each 3 credits):\n"
                "- HLSV 5300 Information Systems for Healthcare Management\n"
                "- HLSV 5400 Health Delivery Systems\n"
                "- HLSV 5450 Health Services Administration\n"
                "- HLSV 5500 Healthcare Quality Management\n"
                "- HLSV 5550 Health Insurance and Managed Care\n"
                "- HLSV 5710 Theories and Measures for Health and Wellness\n"
                "- HLSV 5740 Financial Issues in Health Services Administration\n"
                "- HLSV 5820 Marketing Health Services\n"
                "- HLSV 5860 Healthcare Economics\n"
                "- HLSV 5880 Health Care Law and Ethics\n"
                "- HLSV 5940 Health Services Administration Capstone"
            ),
        ),
        UNTHSC_ONLINE_MHA: Page(
            url=UNTHSC_ONLINE_MHA,
            site="www.unthealth.edu",
            title="Online Master of Health Administration - UNT Health Science Center",
            content=(
                "# Online Master of Health Administration (MHA)\n"
                "\n"
                "Texas College of Osteopathic Medicine (TCOM), Dept. of Health Administration and Health Policy\n"
                "\n"
                "- 100% Online (8-week accelerated terms)\n"
                "- 48 credit hours\n"
                "- 3 years part-time (1 course per 8-week term)\n"
                "- CAHME accredited (7-year re-accreditation); department CEPH-accredited; institution SACSCOC-accredited\n"
                "- Neither the GRE nor GMAT is required\n"
                "- Minimum of 2 years relevant healthcare management or clinical experience and be gainfully employed in the field\n"
                "- Accepts applications for fall and spring semesters\n"
                "- Application system: SOPHAS\n"
                "\n"
                "Deadlines:\n"
                "- Fall: July 1\n"
                "- Spring: December 1\n"
                "\n"
                "Admission requirements:\n"
                "- Bachelor's degree\n"
                "- Official transcripts\n"
                "- 3 letters of recommendation\n"
                "- Resume/CV\n"
                "- 3 essay responses\n"
                "- $75 processing fee plus SOPHAS fees\n"
                "- International: WES ICAP, TOEFL 85+ / IELTS 6.5+\n"
                "- Cumulative GPA 3.0+ eligible for automatic admission"
            ),
        ),
        UNTHSC_CURRICULUM: Page(
            url=UNTHSC_CURRICULUM,
            site="www.unthealth.edu",
            title="MHA - Master of Health Administration Online 2026-2027 - UNT Health Science Center",
            content=(
                "# Master of Health Administration Online 2026-2027\n"
                "\n"
                "48 credit hours across 5 semesters. Online courses run in 8-week accelerated terms, five terms per academic year.\n"
                "\n"
                "Semester 1 Fall:\n"
                "- HMAP 5300 Introduction to Health Management and Policy (3)\n"
                "- HMAP 5302 Healthcare Data Management and Analysis (3)\n"
                "- HMAP 5306 Health Finance I (3)\n"
                "- HMAP 5314 Health Insurance and Managed Care (3)\n"
                "\n"
                "Semester 2 Spring:\n"
                "- HMAP 5310 Healthcare Operations Management (3)\n"
                "- HMAP 5312 Process Improvement (3)\n"
                "- HMAP 5116 MHA Internship I (1)\n"
                "\n"
                "Semester 3 Summer:\n"
                "- HMAP 5216 MHA Internship II (2)\n"
                "\n"
                "Semester 4 Fall:\n"
                "- HMAP 5324 Strategic Management & Health Economics (3)\n"
                "- HMAP 5326 Health Finance II (3)\n"
                "- HMAP 5330 Healthcare Operations Management II (3)\n"
                "- HMAP XXXX: Elective (3)\n"
                "\n"
                "Semester 5 Spring:\n"
                "- HMAP 5328 Organizational Leadership (3)\n"
                "- HMAP 5320 Health Care Law (3)\n"
                "- HMAP 5338 MHA Capstone (3)\n"
                "- HMAP XXXX: Elective (3)\n"
                "- HMAP XXXX: Elective (3)"
            ),
        ),
        UNTHSC_TUITION: Page(
            url=UNTHSC_TUITION,
            site="www.unthealth.edu",
            title="MHA Online Year 1 Tuition and Fees - UNT Health Science Center",
            content=(
                "# MHA Online Year 1 Tuition and Fees\n"
                "\n"
                "- Board Authorized: $174.00\n"
                "- Board Designated Tuition: $510.00\n"
                "- Instructional Fee - Academic Resources Fee: $18.00 (per semester)\n"
                "\n"
                "See the tuition calculator for full per-semester totals."
            ),
        ),
        UNTHSC_NEWS: Page(
            url=UNTHSC_NEWS,
            site="www.unthealth.edu",
            title="HSC's MHA Online Program Ranked as One of the Best in Texas by EduMed.org - UNT Health Science Center",
            content=(
                "# HSC's MHA Online Program Ranked as One of the Best in Texas by EduMed.org\n"
                "\n"
                "- Competitive tuition rates\n"
                "- The most affordable CAHME-accredited institution in Texas"
            ),
        ),
    }


def _default_page_last_updated() -> Dict[str, Optional[str]]:
    return {
        UTD_CATALOG: "2025-08-04",
        UTD_TUITION: None,
        UTD_ADMISSION: None,
        UTD_PROGRAM: None,
        UNT_ONLINE: None,
        UNT_PAHS: None,
        UNT_EDU: None,
        UNT_CATALOG: "2025-07-01",
        UNTHSC_ONLINE_MHA: None,
        UNTHSC_CURRICULUM: None,
        UNTHSC_TUITION: None,
        UNTHSC_NEWS: None,
    }


class TexasHealthAdminGradResearchState(BaseModel):
    """Top-level state model holding the complete environment state."""

    current_time: str = Field(default="2026-01-15T14:02:11Z", description="Current environment clock as an ISO-8601 UTC string.")
    institutions: Dict[str, Institution] = Field(default_factory=_default_institutions, description="Institutions keyed by institution_id.")
    programs: Dict[str, Program] = Field(default_factory=_default_programs, description="Programs keyed by program_id.")
    courses: List[Course] = Field(default_factory=_default_courses, description="Curriculum courses across all programs.")
    deadlines: List[Deadline] = Field(default_factory=_default_deadlines, description="Application deadlines across all programs.")
    tuition_estimates: List[TuitionEstimate] = Field(default_factory=_default_tuition_estimates, description="Tuition estimates across all programs.")
    pages: Dict[str, Page] = Field(default_factory=_default_pages, description="The 12 indexed official pages keyed by URL.")
    page_last_updated: Dict[str, Optional[str]] = Field(default_factory=_default_page_last_updated, description="Published last-updated date per indexed page.")
    fetched_urls: List[str] = Field(default_factory=list, description="URLs fetched earlier in this session.")
    research_notes: List[ResearchNote] = Field(default_factory=list, description="Saved source-cited research notes.")
    note_counter: int = Field(default=0, ge=0, description="Deterministic counter used to generate note IDs.")


DATABASE_SCHEMA = [
    Institution,
    Program,
    Course,
    Deadline,
    TuitionEstimate,
    Page,
    SearchResult,
    ResearchNote,
    ComparisonProgram,
    ComparisonRow,
    Comparison,
    TexasHealthAdminGradResearchState,
]

# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------


class TexasHealthAdminGradResearch:
    """Bounded web research environment for comparing three Texas healthcare
    administration graduate programs.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = TexasHealthAdminGradResearchState(**config)

    # ------------------------- helpers -------------------------

    def _site_of(self, url: str) -> str:
        try:
            return urlparse(url).netloc
        except Exception:
            return ""

    def _indexed_sites(self) -> List[str]:
        return sorted({page.site for page in self.config.pages.values()})

    def _snippet(self, page: Page, tokens: List[str]) -> str:
        content_l = page.content.lower()
        best = None
        for token in tokens:
            idx = content_l.find(token)
            if idx != -1 and (best is None or idx < best):
                best = idx
        if best is None:
            return page.title[:200]
        start = max(0, best - 30)
        end = min(len(page.content), start + 200)
        return page.content[start:end].strip()

    def _search_results(self, query: str, max_results: int) -> List[dict]:
        tokens = [t for t in query.lower().split() if t]
        if not tokens:
            return []
        scored = []
        for url in sorted(self.config.pages):
            page = self.config.pages[url]
            title_l = page.title.lower()
            content_l = page.content.lower()
            title_hits = sum(1 for t in tokens if t in title_l)
            content_hits = sum(1 for t in tokens if t in content_l)
            score = title_hits * 5 + content_hits
            if score > 0:
                scored.append((score, url))
        scored.sort(key=lambda item: (-item[0], item[1]))
        results = []
        for _, url in scored[: max(0, max_results)]:
            page = self.config.pages[url]
            results.append(
                {
                    "title": page.title,
                    "url": url,
                    "site": page.site,
                    "snippet": self._snippet(page, tokens),
                    "last_updated": self.config.page_last_updated.get(url),
                }
            )
        return results

    def _suggestions_for(self, url: str) -> List[dict]:
        path = urlparse(url).path
        segments = [seg for seg in path.split("/") if seg]
        words = []
        if segments:
            parts = re.split(r"[^a-z0-9]+", segments[-1].lower())
            for w in parts:
                if w and w not in {"html", "htm", "php", "aspx"}:
                    words.append(w)
        if not words:
            words = ["program"]
        query = " ".join(words[:4])
        return self._search_results(query, 3)

    def _current_components(self):
        s = self.config.current_time
        date_part = s[:10]
        time_part = s[11:19]
        year, month, day = (int(x) for x in date_part.split("-"))
        hour = int(time_part[:2])
        minute = int(time_part[3:5])
        return (year, month, day, hour, minute)

    def _parse_close_components(self, close_date: str, current_year: int):
        text = close_date.strip().lower()
        month = None
        for abbr, num in _MONTHS.items():
            if abbr in text:
                month = num
                break
        if month is None:
            month = 1
        nums = re.findall(r"\d+", text)
        year = None
        for n in nums:
            if len(n) == 4:
                year = int(n)
        if year is None:
            year = current_year
        day = None
        for n in nums:
            if len(n) == 4:
                continue
            val = int(n)
            if 1 <= val <= 31 and day is None:
                day = val
        if day is None:
            day = 1
        hour = 23
        minute = 59
        time_match = re.search(r"(\d{1,2}):(\d{2})\s*(am|pm)", text)
        if time_match:
            hh = int(time_match.group(1))
            mm = int(time_match.group(2))
            ampm = time_match.group(3)
            if ampm == "pm" and hh != 12:
                hh += 12
            if ampm == "am" and hh == 12:
                hh = 0
            hour = hh
            minute = mm
        return (year, month, day, hour, minute)

    def _admissions_model(self, program_id: str) -> str:
        return {
            "utd-ms-hclm": "priority deadlines with application close dates; rolling review",
            "unt-ms-hsa": "rolling admissions via GradCAS; published close dates per cycle",
            "unthsc-mha-online": "fixed deadlines; reviewed once complete and verified by SOPHAS",
        }[program_id]

    def _deadline_status(self, deadline: Deadline) -> str:
        now = self._current_components()
        close = self._parse_close_components(deadline.close_date, now[0])
        if now >= close:
            return "closed"
        if deadline.program_id == "unt-ms-hsa":
            return "rolling"
        return "open"

    def _institution_label(self, program: Program) -> str:
        return _INSTITUTION_LABELS[program.institution_id]

    def _format_dimension(self, dim: str, program: Program) -> str:
        pid = program.program_id
        if dim == "credits":
            return {
                "utd-ms-hclm": "36 semester credit hours",
                "unt-ms-hsa": "39 credit hours (13 courses)",
                "unthsc-mha-online": "48 credit hours",
            }[pid]
        if dim == "cost":
            return {
                "utd-ms-hclm": "$38,628 total ($4,292/class)",
                "unt-ms-hsa": "~$18K TX resident tuition & fees",
                "unthsc-mha-online": "See Office of Student Finance; ~$174 Board Authorized + $510 Board Designated + $18 Academic Resources per semester",
            }[pid]
        if dim == "curriculum":
            return {
                "utd-ms-hclm": "9 core courses (27 SCH) + 3 electives (9 SCH); optional concentrations in Healthcare Informatics, Internal Auditing, Quality Improvement, Supply Chain Management",
                "unt-ms-hsa": "11 verified courses (33 of 39 SCH); data incomplete - 2 required courses not verifiable",
                "unthsc-mha-online": "17 courses across 5 semesters (48 SCH); 8-week accelerated terms",
            }[pid]
        if dim == "start_dates":
            return {
                "utd-ms-hclm": "Fall, Spring, Summer",
                "unt-ms-hsa": "Next start Jan 11, 2027; Summer/Fall/Spring",
                "unthsc-mha-online": "Fall and Spring; 8-week terms",
            }[pid]
        if dim == "deadlines":
            return {
                "utd-ms-hclm": "Priority: Fall May 1 / Spring Oct 1 / Summer Mar 1",
                "unt-ms-hsa": "Rolling; Fall 2026 closes Aug 1, 2026",
                "unthsc-mha-online": "Fall Jul 1 / Spring Dec 1",
            }[pid]
        if dim == "format":
            return program.format
        if dim == "accreditation":
            return {
                "utd-ms-hclm": "Not stated on fetched pages",
                "unt-ms-hsa": "CAHME candidate status (not accredited)",
                "unthsc-mha-online": "CAHME accredited (7-year re-accreditation)",
            }[pid]
        if dim == "admission_requirements":
            return "; ".join(program.admission_requirements)
        return ""

    def _comparison_id(self, program_ids: List[str], dimensions: List[str]) -> str:
        seed = "|".join(sorted(program_ids)) + "::" + "|".join(sorted(dimensions))
        h = 2166136261
        for ch in seed:
            h ^= ord(ch)
            h = (h * 16777619) & 0xFFFFFFFF
        return "cmp-" + format(h, "x")[:4]

    def _tuition_summary(self, program_id: str, residency: str) -> str:
        base = {
            "utd-ms-hclm": "Cost per class $4,292; total program cost $38,628 (36 credits, on-campus). Cost varies by residency status.",
            "unt-ms-hsa": "~$18K estimated TX resident tuition & fees (39 credit hours, 100% online). Estimate varies by state residency.",
            "unthsc-mha-online": "Year 1 MHA Online fee line items: Board Authorized $174.00; Board Designated Tuition $510.00; Academic Resources Fee $18.00 per semester. See Office of Student Finance for full per-semester totals.",
        }[program_id]
        if residency == "any":
            return base
        label = "TX-resident estimate" if residency == "tx_resident" else "Nonresident estimate"
        return f"{label}: {base}"

    def _course_sort_key(self, course: Course):
        if course.term_sequence:
            parts = course.term_sequence.lower().replace(":", " ").split()
            for p in parts:
                if p.isdigit():
                    term_order = int(p)
                    break
            else:
                term_order = 99
        else:
            term_order = 99
        category_order = _CATEGORY_ORDER.get(course.category, 9)
        return (term_order, category_order, course.course_id)

    # ------------------------- tools -------------------------

    @tool
    def web_search(self, query: str, max_results: int = 10) -> dict:
        """Search the indexed set of official program pages by keyword.

        Args:
            query: Keyword search over page titles and content.
            max_results: Maximum number of SearchResult rows to return.

        Returns:
            Dictionary with the query, total result count, and matching results.
        """
        if not query or not query.strip():
            return {"error": "invalid_query", "message": "Query was empty or no indexed pages matched."}
        results = self._search_results(query, max_results)
        if not results:
            return {"error": "no_results", "message": "Query was empty or no indexed pages matched."}
        return {"query": query, "total_results": len(results), "results": results}

    @tool
    def fetch_page(self, url: str) -> dict:
        """Fetch an indexed official web page.

        Args:
            url: Official page URL discovered via web_search.

        Returns:
            The page with title, site, retrieved_at, and markdown content.
        """
        if url in self.config.pages:
            page = self.config.pages[url]
            if url not in self.config.fetched_urls:
                self.config.fetched_urls.append(url)
            return {
                "url": url,
                "site": page.site,
                "title": page.title,
                "retrieved_at": self.config.current_time,
                "content": page.content,
            }
        if self._site_of(url) in self._indexed_sites():
            return {
                "error": "page_not_found",
                "message": "The URL is not in the indexed page set and cannot be fetched.",
                "suggestions": self._suggestions_for(url),
            }
        return {
            "error": "url_not_allowed",
            "message": "The URL is not in the indexed page set and cannot be fetched.",
        }

    @tool
    def list_programs(self) -> dict:
        """List the three programs with their identifiers and canonical URLs.

        Args:
            None.

        Returns:
            Dictionary with a summary for every Program.
        """
        programs = []
        for pid in sorted(self.config.programs):
            p = self.config.programs[pid]
            programs.append(
                {
                    "program_id": p.program_id,
                    "name": p.name,
                    "degree": p.degree,
                    "institution_id": p.institution_id,
                    "total_credits": p.total_credits,
                    "canonical_url": p.canonical_url,
                }
            )
        return {"programs": programs}

    @tool
    def get_program_overview(self, program_id: str) -> dict:
        """Read normalized program facts for one program.

        Args:
            program_id: Program identifier obtained from list_programs.

        Returns:
            The full Program object as a dictionary.
        """
        if program_id not in self.config.programs:
            return {"error": "unknown_program", "message": "No program exists with that program_id."}
        return self.config.programs[program_id].model_dump()

    @tool
    def get_curriculum(self, program_id: str) -> dict:
        """Return a program's curriculum with credit verification.

        Args:
            program_id: Program identifier obtained from list_programs.

        Returns:
            Curriculum object with courses and credit-verification fields.
        """
        if program_id not in self.config.programs:
            return {"error": "unknown_program", "message": "No program exists with that program_id."}
        prog = self.config.programs[program_id]
        courses = [c for c in self.config.courses if c.program_id == program_id]
        courses.sort(key=self._course_sort_key)
        verified = sum(c.credits for c in courses if c.category != "prerequisite")
        total = prog.total_credits
        data_complete = verified == total
        credits_missing = max(0, total - verified)
        if data_complete:
            verification_note = None
        else:
            verified_count = len([c for c in courses if c.category != "prerequisite"])
            catalog_course_count = total // 3 if total % 3 == 0 else None
            if catalog_course_count is not None:
                verification_note = (
                    f"{verified_count} of {catalog_course_count} required courses verified; "
                    f"{credits_missing} credit hours could not be verified from indexed pages."
                )
            else:
                verification_note = f"{credits_missing} credit hours could not be verified from indexed pages."
        return {
            "program_id": program_id,
            "total_credits_verified": verified,
            "catalog_total_credits": total,
            "data_complete": data_complete,
            "credits_missing": credits_missing,
            "verification_note": verification_note,
            "courses": [c.model_dump() for c in courses],
        }

    @tool
    def get_tuition_estimate(self, program_id: str, residency: str = "tx_resident") -> dict:
        """Return residency-sensitive tuition estimates for a program.

        Args:
            program_id: Program identifier obtained from list_programs.
            residency: Residency filter: tx_resident, nonresident, or any.

        Returns:
            Dictionary with the residency, summary, and estimate rows.
        """
        if program_id not in self.config.programs:
            return {"error": "unknown_program", "message": "No program exists with that program_id."}
        if residency not in ("tx_resident", "nonresident", "any"):
            return {"error": "unsupported_residency", "message": "The program or residency value is not supported."}
        estimates = [e for e in self.config.tuition_estimates if e.program_id == program_id]
        any_rows = [e for e in estimates if e.residency == "any"]
        specific_rows = [e for e in estimates if e.residency == residency and residency != "any"]
        selected = any_rows + specific_rows
        if not selected:
            return {"error": "unsupported_residency", "message": "The program or residency value is not supported."}
        selected.sort(key=lambda e: e.estimate_id)
        return {
            "program_id": program_id,
            "residency": residency,
            "currency": "USD",
            "summary": self._tuition_summary(program_id, residency),
            "estimates": [e.model_dump() for e in selected],
        }

    @tool
    def get_admission_deadlines(self, program_id: str, term: Optional[str] = None) -> dict:
        """Return application deadlines for a program, optionally filtered by term.

        Args:
            program_id: Program identifier obtained from list_programs.
            term: Optional deadline term filter: fall, spring, or summer.

        Returns:
            Dictionary with the admissions model and deadline rows including status.
        """
        if program_id not in self.config.programs:
            return {"error": "unknown_program", "message": "No program exists with that program_id."}
        prog = self.config.programs[program_id]
        if term is not None and term not in prog.start_terms:
            return {"error": "unsupported_term", "message": "No program exists with that program_id, or the term is not offered."}
        deadlines = [d for d in self.config.deadlines if d.program_id == program_id]
        if term is not None:
            deadlines = [d for d in deadlines if d.term == term]
        deadlines.sort(key=lambda d: (_TERM_INDEX.get(d.term, 9), d.deadline_id))
        return {
            "program_id": program_id,
            "admissions_model": self._admissions_model(program_id),
            "deadlines": [
                {
                    "deadline_id": d.deadline_id,
                    "term": d.term,
                    "cycle_label": d.cycle_label,
                    "application_opens": d.application_opens,
                    "priority_deadline": d.priority_deadline,
                    "close_date": d.close_date,
                    "status": self._deadline_status(d),
                    "notes": d.notes,
                    "source_url": d.source_url,
                }
                for d in deadlines
            ],
        }

    @tool
    def compare_programs(self, program_ids: List[str], dimensions: Optional[List[str]] = None) -> dict:
        """Produce a side-by-side comparison of selected programs.

        Args:
            program_ids: Two or more program_ids to compare.
            dimensions: Comparison dimensions to include.

        Returns:
            Dictionary with the comparison_id, programs, dimensions, rows, and notes.
        """
        if dimensions is None:
            dimensions = DEFAULT_DIMENSIONS
        if not isinstance(program_ids, list) or len(program_ids) < 2:
            return {"error": "too_few_programs", "message": "The comparison request is invalid."}
        for pid in program_ids:
            if pid not in self.config.programs:
                return {"error": "unknown_program", "message": "No program exists with that program_id."}
        for dim in dimensions:
            if dim not in ALLOWED_DIMENSIONS:
                return {"error": "invalid_dimension", "message": "The comparison request is invalid."}
        rows = []
        for dim in dimensions:
            values = {}
            for pid in program_ids:
                values[pid] = self._format_dimension(dim, self.config.programs[pid])
            rows.append({"dimension": dim, "values": values})
        notes = [n.model_dump() for n in self.config.research_notes if n.program_id in program_ids]
        notes.sort(key=lambda n: n["note_id"])
        programs = []
        for pid in program_ids:
            p = self.config.programs[pid]
            programs.append(
                {
                    "program_id": pid,
                    "name": p.name,
                    "institution": self._institution_label(p),
                }
            )
        return {
            "comparison_id": self._comparison_id(program_ids, dimensions),
            "generated_at": self.config.current_time,
            "programs": programs,
            "dimensions": list(dimensions),
            "rows": rows,
            "notes": notes,
        }

    @tool
    def save_research_note(self, program_id: str, dimension: str, finding: str, source_url: str) -> dict:
        """Persist a source-cited research finding for a program.

        Args:
            program_id: Program identifier for the note.
            dimension: Comparison dimension for the finding.
            finding: The research finding text to save.
            source_url: Previously fetched official page URL cited as the source.

        Returns:
            The created ResearchNote as a dictionary.
        """
        if program_id not in self.config.programs:
            return {"error": "unknown_program", "message": "No program exists with that program_id."}
        if dimension not in ALLOWED_DIMENSIONS:
            return {"error": "invalid_dimension", "message": "The dimension is not valid for a research note."}
        if source_url not in self.config.fetched_urls:
            return {"error": "source_not_fetched", "message": f"Fetch {source_url} before citing it in a note."}
        for existing in self.config.research_notes:
            if (
                existing.program_id == program_id
                and existing.dimension == dimension
                and existing.finding == finding
                and existing.source_url == source_url
            ):
                return existing.model_dump()
        self.config.note_counter += 1
        note = ResearchNote(
            note_id=f"note-{self.config.note_counter:04d}",
            program_id=program_id,
            dimension=dimension,
            finding=finding,
            source_url=source_url,
            created_at=self.config.current_time,
        )
        self.config.research_notes.append(note)
        return note.model_dump()

    @tool
    def list_research_notes(self, program_id: Optional[str] = None) -> dict:
        """Review accumulated research notes, optionally filtered to one program.

        Args:
            program_id: Optional program filter; null returns all notes.

        Returns:
            Dictionary with the matching ResearchNote rows.
        """
        if program_id is not None and program_id not in self.config.programs:
            return {"error": "unknown_program", "message": "No program exists with that program_id."}
        notes = self.config.research_notes
        if program_id is not None:
            notes = [n for n in notes if n.program_id == program_id]
        notes = sorted(notes, key=lambda n: n.note_id)
        return {"notes": [n.model_dump() for n in notes]}

    @tool
    def clear_research(self) -> dict:
        """Wipe all saved research notes.

        Args:
            None.

        Returns:
            Dictionary with the number of notes removed.
        """
        cleared = len(self.config.research_notes)
        self.config.research_notes = []
        return {"cleared": cleared}


TOOL_CLASS = TexasHealthAdminGradResearch
