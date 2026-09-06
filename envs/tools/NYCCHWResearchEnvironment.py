"""NYC CHW Program Research Environment.

A web-research environment reproducing the public web corpus an NYC resident
would use to compare two community health worker training programs: LaGuardia
Community College's CHW Certificate Training Program and Columbia University's
free 8-week hybrid InTOuCH program. The simulated current date is January 5,
2027; both programs have open application windows.
"""

from datetime import datetime, timedelta
import re
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

LAGUARDIA = "laguardia-chw-certificate"
COLUMBIA = "columbia-intouch"

ACTIVE_STATUSES = ("submitted", "assessment_required", "under_review", "interview_scheduled", "accepted")
FINAL_STATUSES = ("accepted", "waitlisted", "rejected")

EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"

MONTHS = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]


# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------
class Program(BaseModel):
    """A community health worker training program (static comparison object)."""

    program_id: str = Field(..., description="Enum key: laguardia-chw-certificate or columbia-intouch")
    name: str = Field(..., description="Full program title")
    institution: str = Field(..., description="Owning institution")
    provider: str = Field(..., description="Division or center that offers the program")
    cost: str = Field(..., description="Published cost or scholarship statement")
    stipend: Optional[str] = Field(default=None, description="Stipend statement, or null when none is documented")
    duration: str = Field(..., description="Program length, e.g. 4 months or 8 weeks")
    format: str = Field(..., description="Delivery format")
    instruction_hours: Optional[int] = Field(default=None, ge=0, description="Published instruction hours, or null")
    internship: Optional[str] = Field(default=None, description="Internship statement, or null")
    credits: Optional[str] = Field(default=None, description="College credit statement, or null")
    credential: str = Field(..., description="Certificate of completion awarded")
    location: str = Field(..., description="Physical or virtual location description")
    contact_email: str = Field(..., pattern=EMAIL_PATTERN, description="Public contact email")
    contact_phone: str = Field(..., description="Public contact phone")
    eligibility: List[str] = Field(default_factory=list, description="Published eligibility requirements")
    application_steps: List[str] = Field(default_factory=list, description="Published application process steps")
    outcome_employers: List[str] = Field(default_factory=list, description="Named or regional employers")


class Cohort(BaseModel):
    """A scheduled program run with an application window and lifecycle status."""

    cohort_id: str = Field(..., description="Unique cohort key, e.g. lag-spring-2027 or col-spring-2027")
    program_id: str = Field(..., description="Owning program")
    term: str = Field(..., description="Term label, e.g. Spring 2027")
    application_deadline: str = Field(..., description="ISO datetime deadline; documented deadlines are 5:00 PM ET")
    training_start: str = Field(..., description="ISO date training begins")
    training_end: str = Field(..., description="ISO date training ends")
    days_of_week: List[str] = Field(default_factory=list, description="Recurring class days")
    class_time: str = Field(..., description="Daily class time range")
    online_weeks: int = Field(default=0, ge=0, description="Weeks delivered online; 0 when fully in person")
    inperson_weeks: int = Field(default=0, ge=0, description="Weeks delivered in person")
    location_note: str = Field(..., description="Location of in-person phases")
    internship_note: Optional[str] = Field(default=None, description="Internship statement for the cohort, or null")
    info_sessions: List[str] = Field(default_factory=list, description="Event IDs of LaGuardia info sessions tied to this cohort")
    status: str = Field(default="open", description="Lifecycle state: open, full, in_progress, or completed")


class Event(BaseModel):
    """A public info-session or deadline-reminder event."""

    event_id: str = Field(..., description="Unique event key, e.g. lag-isfeb1-10am-2027")
    program_id: str = Field(..., description="Owning program")
    title: str = Field(..., description="Event title")
    datetime: str = Field(..., description="ISO event datetime in Eastern time")
    format: str = Field(..., description="Virtual via Zoom or In-person")
    rsvp_url: Optional[str] = Field(default=None, description="Simulated registration URL surfaced on the page")
    capacity: Optional[int] = Field(default=None, ge=0, description="Registration capacity, or null for unlimited")
    status: str = Field(default="open", description="Event state: open, full, or passed")


class Applicant(BaseModel):
    """Person submitting an application; eligibility fields drive validation."""

    applicant_id: str = Field(..., description="Generated unique applicant key")
    full_name: str = Field(..., description="Applicant name")
    email: str = Field(..., pattern=EMAIL_PATTERN, description="Email used for RSVP matching")
    phone: str = Field(default="", description="Optional contact phone")
    age_18_plus: bool = Field(default=False, description="Whether the applicant is at least 18")
    nyc_resident: bool = Field(default=False, description="NYC resident; required for LaGuardia")
    work_authorization: str = Field(default="none", description="citizen, permanent_resident, authorized, or none")
    education: str = Field(default="work_experience_only", description="high_school_diploma, ged, some_college, degree, or work_experience_only")
    covid_vaccinated: bool = Field(default=False, description="Fully vaccinated against COVID-19")
    computer_access: bool = Field(default=False, description="Computer or laptop access; required for LaGuardia")
    availability_evenings_weekends: bool = Field(default=False, description="Can study evenings/weekends at least 16 hours/week")
    community_ties: str = Field(default="", description="Columbia 'strong ties to the community' narrative")
    no_sensory_impairment: bool = Field(default=True, description="Columbia requirement of no hearing, visual, or memory impairment")


class Materials(BaseModel):
    """Submitted application materials."""

    resume: str = Field(default="", description="Resume text")
    essay: str = Field(default="", description="Statement / essay text")
    commitment_confirmation: bool = Field(default=False, description="Columbia schedule-commitment confirmation")


class TimelineEntry(BaseModel):
    """A recorded application state transition."""

    date: str = Field(..., description="ISO date of the transition")
    status: str = Field(..., description="Status after the transition")
    note: str = Field(..., description="Human-readable note")


class Application(BaseModel):
    """Core mutable application state."""

    application_id: str = Field(..., description="Unique application key, e.g. APP-2027-0001")
    program_id: str = Field(..., description="Target program")
    cohort_id: Optional[str] = Field(default=None, description="Target cohort, or null if not chosen")
    applicant_id: str = Field(..., description="Owner applicant")
    status: str = Field(default="submitted", description="submitted, assessment_required, under_review, interview_scheduled, accepted, waitlisted, or rejected")
    submitted_at: str = Field(..., description="ISO submission timestamp")
    materials: Materials = Field(default_factory=Materials, description="Submitted materials: resume and essay, plus commitment_confirmation")
    assessment_result: Optional[str] = Field(default=None, description="LaGuardia assessment outcome: passed, failed, or null")
    interview_at: Optional[str] = Field(default=None, description="Scheduled LaGuardia interview datetime, or null")
    decision: Optional[str] = Field(default=None, description="accepted, waitlisted, or rejected after final decision, else null")
    decision_at: Optional[str] = Field(default=None, description="ISO decision timestamp, or null")
    timeline: List[TimelineEntry] = Field(default_factory=list, description="Recorded state transitions")


class Registration(BaseModel):
    """A confirmed info-session RSVP."""

    registration_id: str = Field(..., description="Unique registration key, e.g. REG-2027-0001")
    event_id: str = Field(..., description="Registered event")
    name: str = Field(..., description="Attendee full name")
    email: str = Field(..., pattern=EMAIL_PATTERN, description="Attendee email")
    created_at: str = Field(..., description="ISO registration timestamp")
    status: str = Field(default="confirmed", description="RSVP status")


class WebPage(BaseModel):
    """A read-only page in the simulated corpus."""

    url: str = Field(..., description="Simulated page URL")
    title: str = Field(..., description="Page title")
    page_type: str = Field(..., description="program, event, news, context, career, or policy")
    content_markdown: str = Field(..., description="Verbatim or reconstructed page body")
    program_id: Optional[str] = Field(default=None, description="Program the page belongs to, or null")
    events: Optional[List[str]] = Field(default=None, description="Event IDs embedded on the page, or null")
    related_links: List[str] = Field(default_factory=list, description="Related page URLs")


# ---------------------------------------------------------------------------
# Static seed data builders
# ---------------------------------------------------------------------------
def _build_programs() -> Dict[str, Program]:
    return {
        LAGUARDIA: Program(
            program_id=LAGUARDIA,
            name="Community Health Worker Certificate Training Program",
            institution="LaGuardia Community College (CUNY)",
            provider="Division of Adult and Continuing Education",
            cost="Free — full-tuition scholarship (HRSA-funded)",
            stipend="Up to $2,500 in total stipends",
            duration="4 months",
            format="In-person evening & weekend classes",
            instruction_hours=176,
            internship="125-hour paid internship at a healthcare agency",
            credits="Up to 9 credits toward Human Services AS degree",
            credential="LaGuardia certificate of completion",
            location="LaGuardia Community College, Long Island City, Queens",
            contact_email="LAG.CHWTraining@lagcc.cuny.edu",
            contact_phone="(718) 730-7708",
            eligibility=[
                "Be 18 years or older",
                "Be a New York City resident and legally authorized to work in the United States",
                "Have a High School Diploma or equivalent",
                "Be available to study a minimum of 16 hours per week evenings and weekends",
                "Be COVID-19 vaccinated",
                "Have access to a computer or laptop",
            ],
            application_steps=[
                "Attend a virtual info session",
                "Complete the online application",
                "Pass reading, writing, and computer assessment",
                "Interview with program staff",
                "Start classes",
            ],
            outcome_employers=[
                "Bronx Lebanon Hospital Center",
                "Mount Sinai Hospital",
                "City Health Works",
                "Iora Health",
            ],
        ),
        COLUMBIA: Program(
            program_id=COLUMBIA,
            name="InTOuCH Community Health Worker Training Program",
            institution="Columbia University",
            provider="Columbia Center for Community Health (InTOuCH)",
            cost="Free",
            stipend=None,
            duration="8 weeks",
            format="Hybrid: 6 weeks via Zoom, 2 weeks in person",
            instruction_hours=None,
            internship=None,
            credits=None,
            credential="InTOuCH certificate of completion; graduates are certified as CHWs",
            location="In person: Columbia Center for Community Health, New York, NY 10027 (Manhattanville)",
            contact_email="ccch@columbia.edu",
            contact_phone="(212) 853-1147",
            eligibility=[
                "Be at least 18 years of age",
                "Be fully vaccinated against COVID-19",
                "Have strong ties to the community",
                "Have a high school diploma, GED, or several years of community work experience",
                "Have no hearing, visual, or memory impairment",
                "Be able to commit to Tuesday/Wednesday/Thursday 10:00 am - 1:00 pm for all 8 weeks",
            ],
            application_steps=[
                "Apply online via the program page",
                "Confirm schedule commitment",
                "Receive decision",
                "Complete the 8-week training (6 weeks Zoom + 2 weeks in person)",
            ],
            outcome_employers=[],
        ),
    }


def _build_events() -> Dict[str, Event]:
    return {
        # Spring 2027 LaGuardia info sessions (active window)
        "lag-isfeb1-10am-2027": Event(
            event_id="lag-isfeb1-10am-2027", program_id=LAGUARDIA,
            title="LaGuardia HRSA-CHW Info Session", datetime="2027-02-01T10:00:00-05:00",
            format="Virtual via Zoom", rsvp_url="https://registration.xenegrade.com/laguardia/courseDisplay.cfm?schID=2027A",
            capacity=None, status="open",
        ),
        "lag-isfeb1-6pm-2027": Event(
            event_id="lag-isfeb1-6pm-2027", program_id=LAGUARDIA,
            title="LaGuardia HRSA-CHW Info Session", datetime="2027-02-01T18:00:00-05:00",
            format="Virtual via Zoom", rsvp_url="https://registration.xenegrade.com/laguardia/courseDisplay.cfm?schID=2027B",
            capacity=2, status="open",
        ),
        "lag-isfeb8-12pm-2027": Event(
            event_id="lag-isfeb8-12pm-2027", program_id=LAGUARDIA,
            title="LaGuardia HRSA-CHW Info Session", datetime="2027-02-08T12:00:00-05:00",
            format="Virtual via Zoom", rsvp_url="https://registration.xenegrade.com/laguardia/courseDisplay.cfm?schID=2027C",
            capacity=None, status="open",
        ),
        "lag-isfeb8-4pm-2027": Event(
            event_id="lag-isfeb8-4pm-2027", program_id=LAGUARDIA,
            title="LaGuardia HRSA-CHW Info Session", datetime="2027-02-08T16:00:00-05:00",
            format="Virtual via Zoom", rsvp_url="https://registration.xenegrade.com/laguardia/courseDisplay.cfm?schID=2027D",
            capacity=None, status="open",
        ),
        # Historical LaGuardia info sessions (passed)
        "lag-isfeb1-10am-2023": Event(
            event_id="lag-isfeb1-10am-2023", program_id=LAGUARDIA,
            title="LaGuardia HRSA-CHW Info Session", datetime="2023-02-01T10:00:00-05:00",
            format="Virtual via Zoom", rsvp_url="https://registration.xenegrade.com/laguardia/courseDisplay.cfm?schID=2023A",
            capacity=None, status="passed",
        ),
        "lag-isfeb1-6pm-2023": Event(
            event_id="lag-isfeb1-6pm-2023", program_id=LAGUARDIA,
            title="LaGuardia HRSA-CHW Info Session", datetime="2023-02-01T18:00:00-05:00",
            format="Virtual via Zoom", rsvp_url="https://registration.xenegrade.com/laguardia/courseDisplay.cfm?schID=2023B",
            capacity=None, status="passed",
        ),
        "lag-isfeb8-12pm-2023": Event(
            event_id="lag-isfeb8-12pm-2023", program_id=LAGUARDIA,
            title="LaGuardia HRSA-CHW Info Session", datetime="2023-02-08T12:00:00-05:00",
            format="Virtual via Zoom", rsvp_url="https://registration.xenegrade.com/laguardia/courseDisplay.cfm?schID=2023C",
            capacity=None, status="passed",
        ),
        "lag-isfeb8-4pm-2023": Event(
            event_id="lag-isfeb8-4pm-2023", program_id=LAGUARDIA,
            title="LaGuardia HRSA-CHW Info Session", datetime="2023-02-08T16:00:00-05:00",
            format="Virtual via Zoom", rsvp_url="https://registration.xenegrade.com/laguardia/courseDisplay.cfm?schID=2023D",
            capacity=None, status="passed",
        ),
        "lag-isjun17-2025": Event(
            event_id="lag-isjun17-2025", program_id=LAGUARDIA,
            title="LaGuardia HRSA-CHW Info Session", datetime="2025-06-17T12:00:00-04:00",
            format="Virtual via Zoom", rsvp_url="https://registration.xenegrade.com/laguardia/courseDisplay.cfm?schID=2025S",
            capacity=None, status="passed",
        ),
        "lag-isaug25-2026": Event(
            event_id="lag-isaug25-2026", program_id=LAGUARDIA,
            title="LaGuardia HRSA-CHW Info Session", datetime="2026-08-25T12:00:00-04:00",
            format="Virtual via Zoom", rsvp_url="https://registration.xenegrade.com/laguardia/courseDisplay.cfm?schID=2026F",
            capacity=None, status="passed",
        ),
        # Columbia deadline reminder
        "col-spring2027-deadline": Event(
            event_id="col-spring2027-deadline", program_id=COLUMBIA,
            title="InTOuCH Spring 2027 Training Application Deadline", datetime="2027-01-15T17:00:00-05:00",
            format="Virtual via Zoom", rsvp_url=None, capacity=None, status="open",
        ),
    }


def _build_cohorts() -> Dict[str, Cohort]:
    lag_days = ["Mon", "Tue", "Wed", "Thu", "Sat"]
    col_days = ["Tue", "Wed", "Thu"]
    lag_location = "In-person evening & weekend classes at LaGuardia Community College, Long Island City, Queens"
    col_location = "Zoom + Columbia Center for Community Health, New York, NY 10027 (Manhattanville)"
    lag_internship = "125-hour paid internship at a healthcare agency after the course"
    lag_class_time = "Evenings 6:00-9:00 pm + Saturdays"
    col_class_time = "10:00 am - 1:00 pm"
    return {
        "lag-spring-2023": Cohort(
            cohort_id="lag-spring-2023", program_id=LAGUARDIA, term="Spring 2023",
            application_deadline="2023-02-20T17:00:00-05:00", training_start="2023-03-01", training_end="2023-06-30",
            days_of_week=lag_days, class_time=lag_class_time, online_weeks=0, inperson_weeks=16,
            location_note=lag_location, internship_note=lag_internship,
            info_sessions=["lag-isfeb1-10am-2023", "lag-isfeb1-6pm-2023", "lag-isfeb8-12pm-2023", "lag-isfeb8-4pm-2023"],
            status="completed",
        ),
        "lag-summer-2025": Cohort(
            cohort_id="lag-summer-2025", program_id=LAGUARDIA, term="Summer 2025",
            application_deadline="2025-06-30T17:00:00-04:00", training_start="2025-08-04", training_end="2025-11-30",
            days_of_week=lag_days, class_time=lag_class_time, online_weeks=0, inperson_weeks=16,
            location_note=lag_location, internship_note=lag_internship,
            info_sessions=["lag-isjun17-2025"], status="completed",
        ),
        "lag-fall-2025": Cohort(
            cohort_id="lag-fall-2025", program_id=LAGUARDIA, term="Fall 2025",
            application_deadline="2025-08-15T17:00:00-04:00", training_start="2025-09-01", training_end="2026-02-28",
            days_of_week=lag_days, class_time=lag_class_time, online_weeks=0, inperson_weeks=16,
            location_note=lag_location, internship_note=lag_internship, info_sessions=[], status="completed",
        ),
        "lag-fall-2026": Cohort(
            cohort_id="lag-fall-2026", program_id=LAGUARDIA, term="Fall 2026",
            application_deadline="2026-08-20T17:00:00-04:00", training_start="2026-09-01", training_end="2027-02-28",
            days_of_week=lag_days, class_time=lag_class_time, online_weeks=0, inperson_weeks=16,
            location_note=lag_location, internship_note=lag_internship,
            info_sessions=["lag-isaug25-2026"], status="in_progress",
        ),
        "lag-spring-2027": Cohort(
            cohort_id="lag-spring-2027", program_id=LAGUARDIA, term="Spring 2027",
            application_deadline="2027-02-20T17:00:00-05:00", training_start="2027-03-01", training_end="2027-06-30",
            days_of_week=lag_days, class_time=lag_class_time, online_weeks=0, inperson_weeks=16,
            location_note=lag_location, internship_note=lag_internship,
            info_sessions=["lag-isfeb1-10am-2027", "lag-isfeb1-6pm-2027", "lag-isfeb8-12pm-2027", "lag-isfeb8-4pm-2027"],
            status="open",
        ),
        "col-spring-2023": Cohort(
            cohort_id="col-spring-2023", program_id=COLUMBIA, term="Spring 2023",
            application_deadline="2023-02-10T17:00:00-05:00", training_start="2023-03-01", training_end="2023-04-30",
            days_of_week=col_days, class_time=col_class_time, online_weeks=6, inperson_weeks=2,
            location_note=col_location, internship_note=None, info_sessions=[], status="completed",
        ),
        "col-fall-2024": Cohort(
            cohort_id="col-fall-2024", program_id=COLUMBIA, term="Fall 2024",
            application_deadline="2024-07-26T17:00:00-04:00", training_start="2024-09-01", training_end="2024-10-31",
            days_of_week=col_days, class_time=col_class_time, online_weeks=6, inperson_weeks=2,
            location_note=col_location, internship_note=None, info_sessions=[], status="completed",
        ),
        "col-spring-2025": Cohort(
            cohort_id="col-spring-2025", program_id=COLUMBIA, term="Spring 2025",
            application_deadline="2025-01-15T17:00:00-05:00", training_start="2025-04-08", training_end="2025-05-29",
            days_of_week=col_days, class_time=col_class_time, online_weeks=6, inperson_weeks=2,
            location_note=col_location, internship_note=None, info_sessions=[], status="completed",
        ),
        "col-fall-2026": Cohort(
            cohort_id="col-fall-2026", program_id=COLUMBIA, term="Fall 2026",
            application_deadline="2026-07-31T17:00:00-04:00", training_start="2026-09-01", training_end="2026-10-31",
            days_of_week=col_days, class_time=col_class_time, online_weeks=6, inperson_weeks=2,
            location_note=col_location, internship_note=None, info_sessions=[], status="completed",
        ),
        "col-spring-2027": Cohort(
            cohort_id="col-spring-2027", program_id=COLUMBIA, term="Spring 2027",
            application_deadline="2027-01-15T17:00:00-05:00", training_start="2027-04-06", training_end="2027-05-27",
            days_of_week=col_days, class_time=col_class_time, online_weeks=6, inperson_weeks=2,
            location_note=col_location, internship_note=None, info_sessions=[], status="open",
        ),
    }


LAG_URL = "https://www.laguardia.edu/ce/career-skills-training/community-health-worker-certificate-training-program/"
COL_BECOME_URL = "https://communityhealth.columbia.edu/content/become-community-health-worker-0"
COL_OVERVIEW_URL = "https://communityhealth.columbia.edu/content/intouch-0"
COL_HOWTO_URL = "https://communityhealth.columbia.edu/content/how-become-community-health-worker"
NYCHA_INFO_URL = "https://opportunitynycha.org/events/laguardia-hrsa-chw-info-session/"
NYCHA_TRAIN_URL = "https://opportunitynycha.org/events/laguardia-community-college-community-health-worker-training/"
NEIGHBORS_DEADLINE_URL = "https://neighbors.columbia.edu/events/deadline-intouch-community-health-program-spring-training-application-0"
NEWS_GRANT_URL = "https://www.laguardia.edu/news/laguardia-receives-3-million-grant-for-community-health-worker-training/"
NEWS_TEN_YEARS_URL = "https://neighbors.columbia.edu/news/ten-years-how-intouch-became-national-model"
NASHp_URL = "https://www.nashp.org/state-tracker/state-community-health-worker-policies/new-york/"
NYHEALTH_URL = "https://nyhealthfoundation.org/resource/fact-sheet-community-health-workers-in-new-york-state/"
BLS_OOH_URL = "https://www.bls.gov/ooh/community-and-social-service/community-health-workers.htm"
BLS_OES_URL = "https://www.bls.gov/oes/2023/may/oes211094.htm"
NYC_APP_URL = "https://mentalhealth.cityofnewyork.us/bh-chw-apprenticeship"
LAG_SEARCH_URL = "https://www.laguardia.ce.cuny.edu/searchResults.cfm"
C3_URL = "https://www.c3council.org/roles-competencies"

SPRING_2027_INFO_SESSIONS = ["lag-isfeb1-10am-2027", "lag-isfeb1-6pm-2027", "lag-isfeb8-12pm-2027", "lag-isfeb8-4pm-2027"]


def _build_pages() -> Dict[str, WebPage]:
    return {
        LAG_URL: WebPage(
            url=LAG_URL,
            title="Community Health Worker Certificate Training Program — LaGuardia Community College",
            page_type="program",
            program_id=LAGUARDIA,
            events=SPRING_2027_INFO_SESSIONS,
            content_markdown=(
                "# Community Health Worker Certificate Training Program\n\n"
                "LaGuardia Community College (CUNY) offers a Community Health Worker Certificate Training Program "
                "through its Division of Adult and Continuing Education. The program is FREE thanks to a $3 million "
                "HRSA grant, with full-tuition scholarships and up to $2,500 in total stipends.\n\n"
                "The program offers up to 9 credits towards a degree in Human Services at LaGuardia. It includes 3 "
                "college-level courses: Foundations for Community Health Workers (96 hours), Health and Wellness "
                "(48 hours), and Public Health (32 hours) — 176 hours of instruction total — plus a 125-hour paid "
                "internship at a healthcare agency after the course.\n\n"
                "Classes are in person in the evenings and on weekends over 4 months. Graduates earn the LaGuardia "
                "certificate of completion.\n\n"
                "The projected regional employment growth through 2022 for CHWs is 12.2%. The median regional wage "
                "is $18.87.\n\n"
                "To apply, you must first attend a virtual information session. To apply or ask questions, contact "
                "LAG.CHWTraining@lagcc.cuny.edu or (718) 730-7708."
            ),
            related_links=[NYCHA_INFO_URL, NEWS_GRANT_URL, LAG_SEARCH_URL, BLS_OOH_URL],
        ),
        COL_BECOME_URL: WebPage(
            url=COL_BECOME_URL,
            title="Become a Community Health Worker — Columbia University",
            page_type="program",
            program_id=COLUMBIA,
            events=["col-spring2027-deadline"],
            content_markdown=(
                "# Become a Community Health Worker\n\n"
                "Columbia University's Center for Community Health (InTOuCH) trains community health workers each "
                "fall and spring. The training is free.\n\n"
                "The eight-week program follows a hybrid model. The first six weeks are held via Zoom, and the last "
                "two weeks are held in person at Columbia's Center for Community Health.\n\n"
                "Accepted applicants must be able to commit to the training schedule of Tuesday, Wednesday, and "
                "Thursday from 10:00 am to 1:00 pm for the entire eight weeks.\n\n"
                "Eligibility: at least 18 years of age; fully vaccinated against COVID-19; strong ties to the "
                "community; high school diploma, GED, or several years of community work experience; no hearing, "
                "visual, or memory impairment.\n\n"
                "Graduates receive the InTOuCH certificate of completion and are certified as CHWs.\n\n"
                "Apply online: deadline for Spring 2027 is January 15, 2027 at 5:00 PM."
            ),
            related_links=[COL_OVERVIEW_URL, COL_HOWTO_URL, NEIGHBORS_DEADLINE_URL],
        ),
        COL_OVERVIEW_URL: WebPage(
            url=COL_OVERVIEW_URL,
            title="InTOuCH — Columbia Center for Community Health",
            page_type="program",
            program_id=COLUMBIA,
            events=None,
            content_markdown=(
                "# InTOuCH\n\n"
                "InTOuCH is Columbia University's Community Health Worker training program, delivered by the "
                "Columbia Center for Community Health. It is free and accepts trainees each fall and spring.\n\n"
                "The program is 8 weeks: 6 weeks online via Zoom followed by 2 weeks in person at the Center for "
                "Community Health, New York, NY 10027 (Manhattanville). Classes meet Tuesday, Wednesday, and "
                "Thursday from 10:00 am to 1:00 pm.\n\n"
                "Graduates are certified as community health workers and support health in their communities.\n\n"
                "Contact: ccch@columbia.edu, (212) 853-1147."
            ),
            related_links=[COL_BECOME_URL, COL_HOWTO_URL, NEIGHBORS_DEADLINE_URL],
        ),
        COL_HOWTO_URL: WebPage(
            url=COL_HOWTO_URL,
            title="How to Become a Community Health Worker",
            page_type="context",
            program_id=COLUMBIA,
            events=None,
            content_markdown=(
                "# How to Become a Community Health Worker\n\n"
                "Community health workers (CHWs) are frontline public health workers who are trusted members of the "
                "communities they serve.\n\n"
                "In New York State, there is no certification or licensure requirement for community health workers. "
                "Training programs issue certificates of completion, which many employers require.\n\n"
                "Steps to become a CHW: complete a training program (like InTOuCH at Columbia or the LaGuardia CHW "
                "Certificate Program), gain practical experience, and apply to community health organizations."
            ),
            related_links=[COL_BECOME_URL, COL_OVERVIEW_URL, NASHp_URL, NYHEALTH_URL],
        ),
        NYCHA_INFO_URL: WebPage(
            url=NYCHA_INFO_URL,
            title="LaGuardia HRSA-CHW Info Session — NYCHA Opportunity",
            page_type="event",
            program_id=LAGUARDIA,
            events=SPRING_2027_INFO_SESSIONS,
            content_markdown=(
                "# LaGuardia HRSA-CHW Info Session\n\n"
                "Join a virtual information session for LaGuardia Community College's Community Health Worker "
                "Certificate Training Program. Attendance at an info session is required before you can apply.\n\n"
                "Spring 2027 info sessions:\n"
                "- Tuesday, February 1, 2027 at 10:00 am (Virtual via Zoom)\n"
                "- Tuesday, February 1, 2027 at 6:00 pm (Virtual via Zoom)\n"
                "- Monday, February 8, 2027 at 12:00 pm (Virtual via Zoom)\n"
                "- Monday, February 8, 2027 at 4:00 pm (Virtual via Zoom)\n\n"
                "Classes begin March 1, 2027."
            ),
            related_links=[LAG_URL, NYCHA_TRAIN_URL, LAG_SEARCH_URL],
        ),
        NYCHA_TRAIN_URL: WebPage(
            url=NYCHA_TRAIN_URL,
            title="LaGuardia Community College CHW Training — NYCHA Opportunity",
            page_type="event",
            program_id=LAGUARDIA,
            events=["lag-isfeb1-10am-2023", "lag-isfeb1-6pm-2023", "lag-isfeb8-12pm-2023", "lag-isfeb8-4pm-2023"],
            content_markdown=(
                "# LaGuardia Community College Community Health Worker Training\n\n"
                "Classes begin: March 1, 2023 (Spring 2023 cohort). The program includes a 125-hour paid internship "
                "at a healthcare agency after the course.\n\n"
                "Eligibility requirements:\n"
                "- Be 18 years or older\n"
                "- Be a New York City resident and legally authorized to work in the United States\n"
                "- Have a High School Diploma or equivalent\n"
                "- Be available to study a minimum of 16 hours per week evenings and weekends and complete the "
                "125-hour internship\n"
                "- Be COVID-19 vaccinated\n"
                "- Have access to a computer or laptop\n\n"
                "To apply, you must first attend one of these virtual information sessions for this course."
            ),
            related_links=[LAG_URL, NYCHA_INFO_URL],
        ),
        NEIGHBORS_DEADLINE_URL: WebPage(
            url=NEIGHBORS_DEADLINE_URL,
            title="Deadline: InTOuCH Community Health Program Spring Training Application",
            page_type="event",
            program_id=COLUMBIA,
            events=["col-spring2027-deadline"],
            content_markdown=(
                "# Deadline: InTOuCH Community Health Program Spring Training Application\n\n"
                "The InTOuCH program accepts community health worker trainees each fall and spring. Apply now for "
                "Spring 2027.\n\n"
                "Application deadline: January 15, 2027 at 5:00 PM.\n\n"
                "Training: April 6 – May 27, 2027, Tuesday/Wednesday/Thursday, 10:00 am – 1:00 pm."
            ),
            related_links=[COL_BECOME_URL, COL_OVERVIEW_URL],
        ),
        NEWS_GRANT_URL: WebPage(
            url=NEWS_GRANT_URL,
            title="LaGuardia Receives $3 Million Grant for Community Health Worker Training",
            page_type="news",
            program_id=LAGUARDIA,
            events=None,
            content_markdown=(
                "# LaGuardia Receives $3 Million Grant for Community Health Worker Training\n\n"
                "LaGuardia Community College has received a $3 million grant from the Health Resources and Services "
                "Administration (HRSA) to fund its Community Health Worker Certificate Training Program.\n\n"
                "The grant provides full-tuition scholarships and up to $2,500 in total stipends, making the program "
                "free for participants. The program prepares New Yorkers for careers as community health workers, "
                "with classes in the evenings and on weekends.\n\n"
                "LaGuardia graduates have been hired by organizations including Bronx Lebanon Hospital Center, Mount "
                "Sinai Hospital, City Health Works, and Iora Health."
            ),
            related_links=[LAG_URL, BLS_OOH_URL],
        ),
        NEWS_TEN_YEARS_URL: WebPage(
            url=NEWS_TEN_YEARS_URL,
            title="Ten Years In: How InTOuCH Became a National Model",
            page_type="news",
            program_id=COLUMBIA,
            events=None,
            content_markdown=(
                "# Ten Years In: How InTOuCH Became a National Model\n\n"
                "Columbia's InTOuCH program marks ten years of training community health workers. The free program, "
                "offered each fall and spring, has become a national model for community health worker training.\n\n"
                "The program's hybrid format — six weeks online followed by two weeks in person — and its emphasis "
                "on strong ties to the community have been widely recognized. InTOuCH's 21st cohort graduated on "
                "July 30, 2026."
            ),
            related_links=[COL_OVERVIEW_URL, COL_BECOME_URL],
        ),
        NASHp_URL: WebPage(
            url=NASHp_URL,
            title="New York State Community Health Worker Policies — NASHp",
            page_type="policy",
            program_id=None,
            events=None,
            content_markdown=(
                "# New York State Community Health Worker Policies\n\n"
                "New York State does not currently require certification or licensure for community health workers. "
                "CHWs are not licensed health professionals in New York.\n\n"
                "Training programs issue certificates of completion, which many employers require. Some initiatives "
                "support CHW certification and career advancement, but there is no statewide certification or "
                "licensure requirement."
            ),
            related_links=[NYHEALTH_URL, C3_URL],
        ),
        NYHEALTH_URL: WebPage(
            url=NYHEALTH_URL,
            title="Fact Sheet: Community Health Workers in New York State — NYHealth Foundation",
            page_type="policy",
            program_id=None,
            events=None,
            content_markdown=(
                "# Fact Sheet: Community Health Workers in New York State\n\n"
                "Community health workers (CHWs) are trusted members of the communities they serve, connecting "
                "residents to health care and social services. New York State has no certification or licensure "
                "requirement for CHWs; employers often require completion of a training program.\n\n"
                "CHWs help address health disparities and improve access to care across New York."
            ),
            related_links=[NASHp_URL, C3_URL],
        ),
        BLS_OOH_URL: WebPage(
            url=BLS_OOH_URL,
            title="Community Health Workers — Occupational Outlook Handbook",
            page_type="career",
            program_id=None,
            events=None,
            content_markdown=(
                "# Community Health Workers\n\n"
                "Community health workers promote health within their communities, often helping people access "
                "services and adopt healthy behaviors.\n\n"
                "Median annual wage (May 2024): $51,030. The lowest 10% earned $37,930; the highest 10% earned more "
                "than $70,000.\n\n"
                "Employment of community health workers is projected to grow much faster than average."
            ),
            related_links=[BLS_OES_URL],
        ),
        BLS_OES_URL: WebPage(
            url=BLS_OES_URL,
            title="Occupational Employment and Wages, May 2023 — 21-1094 Community Health Workers",
            page_type="career",
            program_id=None,
            events=None,
            content_markdown=(
                "# Occupational Employment and Wages, May 2023 — 21-1094 Community Health Workers\n\n"
                "National estimates for Community Health Workers (SOC 21-1094): median hourly wage and annual salary "
                "data for the occupation."
            ),
            related_links=[BLS_OOH_URL],
        ),
        NYC_APP_URL: WebPage(
            url=NYC_APP_URL,
            title="NYC Behavioral Health Community Health Worker Apprenticeship",
            page_type="context",
            program_id=None,
            events=None,
            content_markdown=(
                "# NYC Behavioral Health Community Health Worker Apprenticeship\n\n"
                "NYC is investing in behavioral health community health worker career pathways, including "
                "apprenticeship programs that combine on-the-job training with classroom instruction.\n\n"
                "Apprenticeships can be an alternative route into the community health worker field in New York City."
            ),
            related_links=[LAG_URL, BLS_OOH_URL],
        ),
        LAG_SEARCH_URL: WebPage(
            url=LAG_SEARCH_URL,
            title="LaGuardia Continuing Education — Info Session Search Results",
            page_type="event",
            program_id=LAGUARDIA,
            events=SPRING_2027_INFO_SESSIONS,
            content_markdown=(
                "# LaGuardia Continuing Education — Info Session Search Results\n\n"
                "Upcoming Community Health Worker info sessions:\n"
                "- Tuesday, February 1, 2027 at 10:00 am\n"
                "- Tuesday, February 1, 2027 at 6:00 pm\n"
                "- Monday, February 8, 2027 at 12:00 pm\n"
                "- Monday, February 8, 2027 at 4:00 pm"
            ),
            related_links=[LAG_URL, NYCHA_INFO_URL],
        ),
        C3_URL: WebPage(
            url=C3_URL,
            title="CHW Core Consensus (C3) Project — Roles & Competencies",
            page_type="policy",
            program_id=None,
            events=None,
            content_markdown=(
                "# CHW Core Consensus (C3) Project — Roles & Competencies\n\n"
                "The CHW Core Consensus (C3) Project defines 11 core competencies for community health workers:\n\n"
                "1. Outreach and community engagement\n"
                "2. Communication skills (active listening, plain language, written documentation)\n"
                "3. Advocacy\n"
                "4. Community and personal health knowledge\n"
                "5. Health systems navigation and care coordination\n"
                "6. Case management\n"
                "7. Documentation and data collection\n"
                "8. Coaching and social support\n"
                "9. Capacity building\n"
                "10. Home visiting\n"
                "11. Professional conduct and ethics"
            ),
            related_links=[NASHp_URL, NYHEALTH_URL],
        ),
    }


class NYCCHWResearchState(BaseModel):
    """Top-level state holding the complete NYC CHW research environment."""

    current_time: str = Field(default="2027-01-05T00:00:00-05:00", description="Simulated current datetime (ISO, Eastern)")
    application_seq: int = Field(default=0, ge=0, description="Counter used to derive application IDs deterministically")
    registration_seq: int = Field(default=0, ge=0, description="Counter used to derive registration IDs deterministically")
    applicant_seq: int = Field(default=0, ge=0, description="Counter used to derive applicant IDs deterministically")
    programs: Dict[str, Program] = Field(default_factory=_build_programs, description="Programs keyed by program_id")
    cohorts: Dict[str, Cohort] = Field(default_factory=_build_cohorts, description="Cohorts keyed by cohort_id")
    events: Dict[str, Event] = Field(default_factory=_build_events, description="Events keyed by event_id")
    applicants: Dict[str, Applicant] = Field(default_factory=dict, description="Applicants keyed by email")
    applications: Dict[str, Application] = Field(default_factory=dict, description="Applications keyed by application_id")
    registrations: List[Registration] = Field(default_factory=list, description="Confirmed RSVPs")
    pages: Dict[str, WebPage] = Field(default_factory=_build_pages, description="Simulated web corpus keyed by URL")


DATABASE_SCHEMA = [
    Program,
    Cohort,
    Event,
    Applicant,
    Materials,
    TimelineEntry,
    Application,
    Registration,
    WebPage,
    NYCCHWResearchState,
]


# ---------------------------------------------------------------------------
# Static tool lookup tables
# ---------------------------------------------------------------------------
REQUIREMENTS_MATERIALS = {
    LAGUARDIA: [
        "Online application",
        "Reading, writing, and computer assessment (passing score)",
        "Staff interview",
    ],
    COLUMBIA: [
        "Online application",
        "Resume",
        "Statement (essay)",
        "Schedule-commitment confirmation",
    ],
}

REQUIREMENTS_DEADLINE_NOTES = {
    LAGUARDIA: (
        "Applications close after the final info session and before classes begin "
        "(Spring 2027 cohort: classes begin March 1, 2027)."
    ),
    COLUMBIA: (
        "Spring 2027 deadline: January 15, 2027 at 5:00 PM ET. "
        "Training runs April 6 – May 27, 2027."
    ),
}

COMPARE_DIMENSIONS = [
    ("Cost", {
        LAGUARDIA: "Free (HRSA-funded; up to $2,500 in stipends)",
        COLUMBIA: "Free",
    }),
    ("Duration", {
        LAGUARDIA: "4 months",
        COLUMBIA: "8 weeks",
    }),
    ("Format", {
        LAGUARDIA: "In-person evening/weekend",
        COLUMBIA: "Hybrid: 6 weeks Zoom, 2 weeks in person",
    }),
    ("Schedule", {
        LAGUARDIA: "3-4 weekday evenings + Saturdays (min 16 hrs/wk)",
        COLUMBIA: "Tue-Wed-Thu, 10:00 am - 1:00 pm",
    }),
    ("Internship", {
        LAGUARDIA: "125-hour paid internship",
        COLUMBIA: "None documented (2 weeks in-person clinical skills training)",
    }),
    ("College credits", {
        LAGUARDIA: "Up to 9 credits toward Human Services AS",
        COLUMBIA: "Not documented",
    }),
    ("Application", {
        LAGUARDIA: "Info session + assessment + interview",
        COLUMBIA: "Online application (fall & spring cycles)",
    }),
]

DECISION_CYCLE = ["accepted", "waitlisted", "rejected"]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------
class NYCCHWResearchEnvironment:
    """Simulated web corpus and application workflow for two NYC CHW programs."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = NYCCHWResearchState(**config)

    # -- helpers -------------------------------------------------------------
    @staticmethod
    def _parse_dt(iso: str) -> datetime:
        return datetime.fromisoformat(iso)

    @staticmethod
    def _date_str(iso: str) -> str:
        return datetime.fromisoformat(iso).date().isoformat()

    @staticmethod
    def _valid_email(email) -> bool:
        return isinstance(email, str) and bool(re.match(EMAIL_PATTERN, email))

    @staticmethod
    def _as_bool(value, default=False) -> bool:
        if value is None:
            return default
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            return value.strip().lower() in ("1", "true", "yes", "on")
        return bool(value)

    def _fmt_datetime(self, iso: str) -> str:
        dt = self._parse_dt(iso)
        hour = dt.hour
        minute = dt.minute
        ampm = "am" if hour < 12 else "pm"
        h12 = hour % 12
        if h12 == 0:
            h12 = 12
        time_str = f"{h12}:{minute:02d} {ampm}" if minute else f"{h12}:00 {ampm}"
        return f"{MONTHS[dt.month - 1]} {dt.day}, {dt.year} at {time_str}"

    def _fmt_date(self, iso: str) -> str:
        dt = self._parse_dt(iso)
        return f"{MONTHS[dt.month - 1]} {dt.day}, {dt.year}"

    def _fmt_datetime_caps(self, iso: str) -> str:
        dt = self._parse_dt(iso)
        hour = dt.hour
        minute = dt.minute
        ampm = "AM" if hour < 12 else "PM"
        h12 = hour % 12
        if h12 == 0:
            h12 = 12
        time_str = f"{h12}:{minute:02d} {ampm}" if minute else f"{h12}:00 {ampm}"
        return f"{MONTHS[dt.month - 1]} {dt.day}, {dt.year} at {time_str}"

    def _fmt_date_range(self, start_iso: str, end_iso: str) -> str:
        start = self._parse_dt(start_iso)
        end = self._parse_dt(end_iso)
        if start.year == end.year:
            return f"{MONTHS[start.month - 1]} {start.day} - {MONTHS[end.month - 1]} {end.day}, {end.year}"
        return f"{MONTHS[start.month - 1]} {start.day}, {start.year} - {MONTHS[end.month - 1]} {end.day}, {end.year}"

    def _domain(self, url: str) -> str:
        host = url.split("//")[-1].split("/")[0]
        parts = host.split(".")
        if len(parts) >= 3 and parts[0] == "www":
            return ".".join(parts[1:])
        return host

    def _snippet(self, markdown: str) -> str:
        lines = [ln.strip().lstrip("#").strip() for ln in markdown.splitlines() if ln.strip()]
        if not lines:
            return ""
        text = lines[1] if len(lines) > 1 else lines[0]
        return text[:200]

    def _next_cohort(self, program_id: str) -> Optional[Cohort]:
        candidates = [c for c in self.config.cohorts.values() if c.program_id == program_id]
        open_cohorts = [c for c in candidates if c.status == "open"]
        if open_cohorts:
            return min(open_cohorts, key=lambda c: (c.training_start, c.cohort_id))
        active = [c for c in candidates if c.status in ("open", "in_progress")]
        if active:
            return min(active, key=lambda c: (c.training_start, c.cohort_id))
        return min(candidates, key=lambda c: (c.training_start, c.cohort_id)) if candidates else None

    def _applicant_by_email(self, email: str) -> Optional[Applicant]:
        return self.config.applicants.get(email)

    def _applicant_by_id(self, applicant_id: str) -> Optional[Applicant]:
        for applicant in self.config.applicants.values():
            if applicant.applicant_id == applicant_id:
                return applicant
        return None

    def _decision_for(self, application_id: str) -> str:
        try:
            seq = int(application_id.rsplit("-", 1)[-1])
        except (ValueError, IndexError):
            seq = 1
        return DECISION_CYCLE[(seq - 1) % 3]

    def _cohort_term(self, application) -> str:
        cohort = self.config.cohorts.get(application.cohort_id)
        return cohort.term if cohort else "the cohort"

    def _training_start_date(self, application) -> str:
        cohort = self.config.cohorts.get(application.cohort_id)
        return self._fmt_date(cohort.training_start) if cohort else "the training start date"

    # -- transition helpers ---------------------------------------------------
    def _apply_assessment(self, app: Application) -> None:
        submitted = self._parse_dt(app.submitted_at)
        milestone = submitted + timedelta(days=7)
        app.status = "assessment_required"
        app.assessment_result = "passed"
        app.timeline.append(TimelineEntry(
            date=self._date_str(milestone.isoformat()),
            status="assessment_required",
            note="Reading, writing, and computer assessment — passed",
        ))

    def _apply_interview(self, app: Application) -> None:
        submitted = self._parse_dt(app.submitted_at)
        milestone = submitted + timedelta(days=14)
        interview = submitted + timedelta(days=21)
        app.status = "interview_scheduled"
        app.interview_at = interview.isoformat()
        app.timeline.append(TimelineEntry(
            date=self._date_str(milestone.isoformat()),
            status="interview_scheduled",
            note=f"Interview with program staff on {self._date_str(interview.isoformat())}",
        ))

    def _apply_under_review(self, app: Application) -> None:
        milestone = self._parse_dt("2027-01-15T17:00:00-05:00")
        app.status = "under_review"
        app.timeline.append(TimelineEntry(
            date=self._date_str(milestone.isoformat()),
            status="under_review",
            note="Application under review after the January 15 deadline",
        ))

    def _apply_decision(self, app: Application) -> None:
        if app.program_id == LAGUARDIA:
            milestone = self._parse_dt(app.submitted_at) + timedelta(days=28)
        else:
            milestone = self._parse_dt("2027-02-01T17:00:00-05:00")
        decision = self._decision_for(app.application_id)
        app.status = decision
        app.decision = decision
        app.decision_at = milestone.isoformat()
        app.timeline.append(TimelineEntry(
            date=self._date_str(milestone.isoformat()),
            status=decision,
            note=f"Decision: {decision}",
        ))

    def _advance_application(self, app: Application) -> None:
        """Apply the next deterministic stage transition for an application.

        LaGuardia: submitted -> assessment_required -> interview_scheduled ->
        decision. Columbia: submitted -> under_review -> decision. A single
        status check advances through the pre-decision milestones (so the first
        check after a LaGuardia submission reports interview_scheduled, matching
        the documented example), and a subsequent check resolves the decision.
        Final statuses are idempotent.
        """
        if app.status in FINAL_STATUSES:
            return
        if app.program_id == LAGUARDIA:
            if app.status == "submitted":
                self._apply_assessment(app)
                self._apply_interview(app)
            elif app.status == "assessment_required":
                self._apply_interview(app)
            elif app.status == "interview_scheduled":
                self._apply_decision(app)
        else:
            if app.status == "submitted":
                self._apply_under_review(app)
            elif app.status == "under_review":
                self._apply_decision(app)

    def _next_steps(self, app: Application) -> List[str]:
        term = self._cohort_term(app)
        training_start = self._training_start_date(app)
        if app.program_id == LAGUARDIA:
            if app.status == "submitted":
                return ["Complete the reading, writing, and computer assessment", "Await interview invitation"]
            if app.status == "assessment_required":
                return ["Await interview invitation", f"Decision expected before classes begin {training_start}"]
            if app.status == "interview_scheduled":
                return [f"Attend interview on {self._fmt_date(app.interview_at)}", f"Decision expected before classes begin {training_start}"]
            if app.status == "accepted":
                return [f"Reserve your seat in the {term} cohort", f"Classes begin {training_start}"]
            if app.status in ("waitlisted", "rejected"):
                return ["You may reapply in a future cycle"]
        else:
            if app.status == "submitted":
                return ["Application under review after the January 15 deadline", "Decision expected 2-4 weeks after the deadline"]
            if app.status == "under_review":
                return [f"Decision expected before training starts {training_start}"]
            if app.status == "accepted":
                return [f"Reserve your seat in the {term} cohort", f"Training begins {training_start}"]
            if app.status in ("waitlisted", "rejected"):
                return ["You may reapply in a future cycle"]
        return []

    # -- tools ---------------------------------------------------------------
    @tool
    def search_web(self, query: str, max_results: int = 10) -> dict:
        """Search the simulated corpus of pages about CHW training in NYC.

        Args:
            query: Free-text search query.
            max_results: Maximum number of ranked results to return.

        Returns:
            A dict with the query, result_count, and ranked results (rank, title,
            url, snippet, source_domain, date).
        """
        if not isinstance(query, str) or not query.strip():
            return {"error": "EMPTY_QUERY", "message": "Query must not be empty."}
        tokens = [t for t in re.split(r"[^a-z0-9]+", query.lower()) if t]
        if not tokens:
            return {"error": "EMPTY_QUERY", "message": "Query must not be empty."}

        scored = []
        for url, page in self.config.pages.items():
            title_l = page.title.lower()
            content_l = page.content_markdown.lower()
            url_l = page.url.lower()
            score = 0
            for tok in tokens:
                if tok in title_l:
                    score += 4
                if tok in url_l:
                    score += 2
                if tok in content_l:
                    score += 1
            if page.page_type == "program":
                score += 2
            elif page.page_type == "event":
                score += 1
            if score > 0:
                scored.append((score, url, page, self._snippet(page.content_markdown)))

        scored.sort(key=lambda item: (-item[0], item[1]))
        results = []
        for rank, (score, url, page, snippet) in enumerate(scored[:max_results], start=1):
            results.append({
                "rank": rank,
                "title": page.title,
                "url": page.url,
                "snippet": snippet,
                "source_domain": self._domain(page.url),
                "date": None,
            })
        return {"query": query, "result_count": len(results), "results": results}

    @tool
    def open_page(self, url: str) -> dict:
        """Open a page from the simulated corpus.

        Args:
            url: URL of the page to open.

        Returns:
            Rendered page with title, page_type, url, content_markdown,
            structured program data, embedded events, and related_links.
        """
        page = self.config.pages.get(url)
        if page is None:
            return {"error": "UNKNOWN_URL", "message": "No page exists at that URL in the simulated corpus."}
        result = {
            "title": page.title,
            "page_type": page.page_type,
            "url": page.url,
            "content_markdown": page.content_markdown,
        }
        if page.program_id and page.program_id in self.config.programs:
            result["program"] = self.config.programs[page.program_id].model_dump()
        else:
            result["program"] = None
        if page.events:
            result["events"] = [
                self.config.events[eid].model_dump()
                for eid in page.events
                if eid in self.config.events
            ]
        else:
            result["events"] = None
        result["related_links"] = page.related_links
        return result

    @tool
    def get_requirements(self, program_id: str) -> dict:
        """Return a program's eligibility checklist, materials, and steps.

        Args:
            program_id: Target program: laguardia-chw-certificate or columbia-intouch.

        Returns:
            A dict with the eligibility checklist, materials, application steps,
            and deadline note for the program.
        """
        prog = self.config.programs.get(program_id)
        if prog is None:
            return {"error": "INVALID_PROGRAM", "message": "Unknown program_id."}
        eligibility = [{"requirement": req, "verified": True} for req in prog.eligibility]
        return {
            "program_id": program_id,
            "eligibility": eligibility,
            "materials": REQUIREMENTS_MATERIALS[program_id],
            "application_steps": prog.application_steps,
            "deadline_note": REQUIREMENTS_DEADLINE_NOTES[program_id],
        }

    @tool
    def view_schedule(self, program_id: str, cohort_id: str = "next") -> dict:
        """View the active or requested cohort's schedule for a program.

        Args:
            program_id: Target program: laguardia-chw-certificate or columbia-intouch.
            cohort_id: Explicit cohort_id, or 'next' for the next open cohort.

        Returns:
            A dict with cohort key dates, weekly schedule, format phases,
            internship note, and key dates.
        """
        if program_id not in self.config.programs:
            return {"error": "INVALID_PROGRAM", "message": "Unknown program_id."}
        if cohort_id in (None, "", "next"):
            cohort = self._next_cohort(program_id)
            if cohort is None:
                return {"error": "UNKNOWN_COHORT", "message": "No open cohort is available for this program."}
        else:
            cohort = self.config.cohorts.get(cohort_id)
            if cohort is None or cohort.program_id != program_id:
                return {"error": "UNKNOWN_COHORT", "message": "No cohort matches the requested cohort_id for this program."}

        key_dates = []
        if cohort.info_sessions:
            key_dates.append("Info sessions: February 1 & 8, 2027 (virtual; registration required)" if cohort.term == "Spring 2027"
                             else "Info sessions listed on the program event page")
        key_dates.append(f"Application deadline: {self._fmt_datetime_caps(cohort.application_deadline)}")
        key_dates.append(f"Training: {self._fmt_date_range(cohort.training_start, cohort.training_end)} ({'/'.join(cohort.days_of_week)})")

        return {
            "program_id": program_id,
            "cohort": {
                "cohort_id": cohort.cohort_id,
                "term": cohort.term,
                "application_deadline": cohort.application_deadline,
                "training_start": cohort.training_start,
                "training_end": cohort.training_end,
            },
            "weekly_schedule": {"days": cohort.days_of_week, "time": cohort.class_time},
            "format": {
                "online_weeks": cohort.online_weeks,
                "inperson_weeks": cohort.inperson_weeks,
                "note": cohort.location_note,
            },
            "internship": cohort.internship_note,
            "key_dates": key_dates,
        }

    @tool
    def compare_programs(self, program_a: str, program_b: str = "columbia-intouch") -> dict:
        """Compare two programs side by side.

        Args:
            program_a: First program to compare.
            program_b: Second program to compare (defaults to columbia-intouch).

        Returns:
            A dict with the compared IDs, dimension table, and a summary.
        """
        if program_a not in self.config.programs or program_b not in self.config.programs:
            return {"error": "INVALID_PROGRAM", "message": "One or both program_ids are unknown."}
        dimensions = [
            {"dimension": dim, "a": values[program_a], "b": values[program_b]}
            for dim, values in COMPARE_DIMENSIONS
        ]
        if program_a == program_b:
            summary = f"{self.config.programs[program_a].name} compared with itself; review the dimensions for details."
        else:
            parts = []
            for pid in (program_a, program_b):
                if pid == LAGUARDIA:
                    parts.append("LaGuardia is longer, in-person, and includes a paid internship and college credits, but requires info-session attendance, an assessment, and an interview.")
                else:
                    parts.append("Columbia is shorter and hybrid with a daytime schedule, but requires a firm 8-week Tue-Thu 10-1 commitment and strong community ties.")
            summary = " ".join(parts)
        return {"compared": [program_a, program_b], "dimensions": dimensions, "summary": summary}

    @tool
    def register_for_event(self, event_id: str, name: str, email: str) -> dict:
        """Register for an info session and create a confirmed RSVP.

        Args:
            event_id: Event ID from an open_page event object or event listing.
            name: Attendee full name.
            email: Attendee email; must match the email used later for LaGuardia.

        Returns:
            A dict with event_id, registration_id, status, confirmation_message,
            and next_steps.
        """
        if not isinstance(name, str) or not name.strip():
            return {"error": "INVALID_REGISTRATION", "message": "Attendee name is required."}
        if not self._valid_email(email):
            return {"error": "INVALID_REGISTRATION", "message": "A valid attendee email is required."}
        event = self.config.events.get(event_id)
        if event is None:
            return {"error": "UNKNOWN_EVENT", "message": "No event matches that ID."}
        if self._parse_dt(self.config.current_time) >= self._parse_dt(event.datetime):
            return {"error": "EVENT_PASSED", "message": "This event has already passed; no registration was created."}
        if event.status == "full" or (event.capacity is not None and event.capacity <= 0):
            return {"error": "EVENT_FULL", "message": "This info session is at capacity; no registration was created."}

        # Idempotent: a confirmed RSVP for the same email/event is returned as-is.
        for reg in self.config.registrations:
            if reg.email.lower() == email.lower() and reg.event_id == event_id:
                return self._registration_payload(reg, event)

        self.config.registration_seq += 1
        reg = Registration(
            registration_id=f"REG-2027-{self.config.registration_seq:04d}",
            event_id=event_id,
            name=name.strip(),
            email=email,
            created_at=self.config.current_time,
            status="confirmed",
        )
        self.config.registrations.append(reg)
        if event.capacity is not None:
            event.capacity -= 1
            if event.capacity <= 0:
                event.status = "full"
        return self._registration_payload(reg, event)

    def _registration_payload(self, reg: Registration, event: Event) -> dict:
        message = (
            f"You are registered for {event.title} on {self._fmt_datetime(event.datetime)} "
            f"({event.format})."
        )
        if event.program_id == LAGUARDIA:
            next_steps = [
                "Attend the info session",
                "Complete the online application (link provided at the end of the session)",
                "Schedule your reading/writing/computer assessment",
            ]
        else:
            next_steps = [
                "Submit your application before the deadline",
                "Confirm your schedule commitment",
            ]
        return {
            "event_id": event.event_id,
            "registration_id": reg.registration_id,
            "status": reg.status,
            "confirmation_message": message,
            "next_steps": next_steps,
        }

    @tool
    def submit_application(self, program_id: str, application: dict) -> dict:
        """Submit an application after validating eligibility, prerequisites, and window.

        Args:
            program_id: Target program: laguardia-chw-certificate or columbia-intouch.
            application: Applicant fields, materials, and optional cohort_id.

        Returns:
            A dict with the created application_id, program_id, cohort_id,
            status, submitted_at, next_steps, and validation details.
        """
        prog = self.config.programs.get(program_id)
        if prog is None:
            return {"error": "INVALID_PROGRAM", "message": "Unknown program_id."}
        if not isinstance(application, dict):
            return {"error": "INVALID_APPLICANT", "message": "application must be a dictionary."}

        full_name = application.get("full_name")
        email = application.get("email")
        if not isinstance(full_name, str) or not full_name.strip():
            return {"error": "INVALID_APPLICANT", "message": "A non-empty full_name is required."}
        if not self._valid_email(email):
            return {"error": "INVALID_APPLICANT", "message": "A valid applicant email is required."}

        materials = application.get("materials")
        if not isinstance(materials, dict):
            return {"error": "INVALID_APPLICANT", "message": "materials must be a dictionary."}
        resume = materials.get("resume")
        essay = materials.get("essay")
        if not isinstance(resume, str) or not resume.strip():
            return {"error": "INVALID_APPLICANT", "message": "A resume is required in materials."}
        if not isinstance(essay, str) or not essay.strip():
            return {"error": "INVALID_APPLICANT", "message": "An essay/statement is required in materials."}

        # Resolve the target cohort.
        cohort_id = application.get("cohort_id")
        if cohort_id in (None, "", "next"):
            cohort = self._next_cohort(program_id)
            if cohort is None:
                return {"error": "APPLICATION_CLOSED", "message": "No open cohort is available for this program."}
            cohort_id = cohort.cohort_id
        else:
            cohort = self.config.cohorts.get(cohort_id)
            if cohort is None or cohort.program_id != program_id:
                return {"error": "INVALID_APPLICANT", "message": "Unknown or invalid cohort_id for this program."}

        # Cohort window: status must be open and before the deadline.
        if cohort.status != "open":
            return {"error": "APPLICATION_CLOSED", "message": "This cohort is no longer accepting applications."}
        if self._parse_dt(self.config.current_time) >= self._parse_dt(cohort.application_deadline):
            return {"error": "PAST_DEADLINE", "message": "The application deadline for this cohort has passed."}

        # Duplicate-application rule (one active per program; no repeats per cohort).
        existing = self._applicant_by_email(email)
        if existing is not None:
            for app in self.config.applications.values():
                if app.applicant_id == existing.applicant_id and app.program_id == program_id:
                    if app.status in ACTIVE_STATUSES:
                        return {"error": "ALREADY_APPLIED", "message": "You already have an active application for this program."}
                    if app.cohort_id == cohort_id:
                        return {"error": "ALREADY_APPLIED", "message": "You have already applied to this cohort for this program."}

        # Program eligibility validation.
        failed = self._eligibility_failures(program_id, application)
        if failed:
            return {
                "error": "ELIGIBILITY_FAILED",
                "message": "Application does not meet program eligibility requirements.",
                "failed_requirements": failed,
            }

        # Program-specific prerequisites.
        prereq = self._prerequisite(program_id, cohort, email, materials)
        if not prereq["satisfied"]:
            if program_id == LAGUARDIA:
                message = "A confirmed info-session RSVP for this cohort is required before applying to LaGuardia."
            else:
                message = "Schedule-commitment confirmation is required to apply to Columbia InTOuCH."
            return {"error": "MISSING_PREREQUISITE", "message": message}

        # All validation passed; create applicant and application.
        if existing is None:
            self.config.applicant_seq += 1
            applicant = Applicant(
                applicant_id=f"APPL-2027-{self.config.applicant_seq:04d}",
                full_name=full_name.strip(),
                email=email,
                phone=str(application.get("phone") or ""),
                age_18_plus=self._as_bool(application.get("age_18_plus")),
                nyc_resident=self._as_bool(application.get("nyc_resident")),
                work_authorization=str(application.get("work_authorization") or "none"),
                education=str(application.get("education") or "work_experience_only"),
                covid_vaccinated=self._as_bool(application.get("covid_vaccinated")),
                computer_access=self._as_bool(application.get("computer_access")),
                availability_evenings_weekends=self._as_bool(application.get("availability_evenings_weekends")),
                community_ties=str(application.get("community_ties") or ""),
                no_sensory_impairment=self._as_bool(application.get("no_sensory_impairment"), default=True),
            )
            self.config.applicants[email] = applicant
        else:
            applicant = existing

        self.config.application_seq += 1
        application_id = f"APP-2027-{self.config.application_seq:04d}"
        submitted_at = self.config.current_time
        app = Application(
            application_id=application_id,
            program_id=program_id,
            cohort_id=cohort_id,
            applicant_id=applicant.applicant_id,
            status="submitted",
            submitted_at=submitted_at,
            materials=Materials(
                resume=resume.strip(),
                essay=essay.strip(),
                commitment_confirmation=self._as_bool(materials.get("commitment_confirmation")),
            ),
            timeline=[TimelineEntry(date=self._date_str(submitted_at), status="submitted", note="Application received")],
        )
        self.config.applications[application_id] = app

        if program_id == LAGUARDIA:
            next_steps = ["Complete the reading, writing, and computer assessment", "Await interview invitation"]
        else:
            next_steps = ["Application under review after the January 15 deadline", "Decision expected 2-4 weeks after the deadline"]

        return {
            "application_id": application_id,
            "program_id": program_id,
            "cohort_id": cohort_id,
            "status": "submitted",
            "submitted_at": submitted_at,
            "next_steps": next_steps,
            "validation": {"passed": True, "prerequisite": prereq},
        }

    def _eligibility_failures(self, program_id: str, application: dict) -> List[str]:
        failed = []
        if program_id == LAGUARDIA:
            if not self._as_bool(application.get("age_18_plus")):
                failed.append("Be 18 years or older")
            if not self._as_bool(application.get("nyc_resident")):
                failed.append("Be a New York City resident")
            if str(application.get("work_authorization") or "none") not in ("citizen", "permanent_resident", "authorized"):
                failed.append("Be legally authorized to work in the United States")
            if str(application.get("education") or "") not in ("high_school_diploma", "ged", "some_college", "degree"):
                failed.append("Have a High School Diploma or equivalent")
            if not self._as_bool(application.get("covid_vaccinated")):
                failed.append("Be COVID-19 vaccinated")
            if not self._as_bool(application.get("computer_access")):
                failed.append("Have access to a computer or laptop")
            if not self._as_bool(application.get("availability_evenings_weekends")):
                failed.append("Be available to study a minimum of 16 hours per week evenings and weekends")
        else:
            if not self._as_bool(application.get("age_18_plus")):
                failed.append("Be at least 18 years of age")
            if not self._as_bool(application.get("covid_vaccinated")):
                failed.append("Be fully vaccinated against COVID-19")
            if not str(application.get("community_ties") or "").strip():
                failed.append("Have strong ties to the community")
            if str(application.get("education") or "") not in ("high_school_diploma", "ged", "some_college", "degree", "work_experience_only"):
                failed.append("Have a high school diploma, GED, or several years of community work experience")
            if self._as_bool(application.get("no_sensory_impairment"), default=True) is False:
                failed.append("Have no hearing, visual, or memory impairment")
        return failed

    def _prerequisite(self, program_id: str, cohort: Cohort, email: str, materials: dict) -> dict:
        if program_id == LAGUARDIA:
            for reg in self.config.registrations:
                if reg.email.lower() == email.lower() and reg.event_id in cohort.info_sessions:
                    return {"info_session_rsvp": reg.registration_id, "satisfied": True}
            return {"info_session_rsvp": None, "satisfied": False}
        confirmed = self._as_bool(materials.get("commitment_confirmation"))
        return {"schedule_commitment_confirmed": confirmed, "satisfied": confirmed}

    @tool
    def check_application_status(self, application_id: str) -> dict:
        """Check an application's current status and deterministic progression.

        Args:
            application_id: Application ID returned by submit_application.

        Returns:
            A dict with application_id, program_id, applicant_name, current
            status, timeline, and next_steps.
        """
        app = self.config.applications.get(application_id)
        if app is None:
            return {"error": "INVALID_APPLICATION_ID", "message": "No application matches that ID."}
        self._advance_application(app)
        applicant = self._applicant_by_id(app.applicant_id)
        applicant_name = applicant.full_name if applicant else "Unknown"
        return {
            "application_id": app.application_id,
            "program_id": app.program_id,
            "applicant_name": applicant_name,
            "status": app.status,
            "timeline": [entry.model_dump() for entry in app.timeline],
            "next_steps": self._next_steps(app),
        }


TOOL_CLASS = NYCCHWResearchEnvironment
