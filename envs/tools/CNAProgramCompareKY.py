"""CNA Program Compare KY.

A consumer-side nurse-aide (SRNA) training-program comparison and contact CRM for the
London–Somerset, Kentucky region. This module exposes a Pydantic v2 state model
(CNAProgramCompareKYState) plus a tool class (CNAProgramCompareKY) with 25 agent tools.
All state lives in self.config; tools read and mutate it and return plain dicts.
"""

from datetime import datetime, timedelta
from typing import Dict, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ===========================================================================
# Database schema
# ===========================================================================

class Institution(BaseModel):
    """Provider that sponsors at least one nurse aide training program in the region."""
    id: str = Field(..., description="Slug identifier, e.g. scc.")
    name: str = Field(..., description="Display name, e.g. Somerset Community College.")
    type: str = Field(..., description="Enum: college | hospital | long_term_care_facility.")
    address: Optional[str] = Field(default=None, description="Street address of the institution.")
    city: str = Field(..., description="Institution city.")
    county: str = Field(..., description="Kentucky county, e.g. Pulaski, Rockcastle, Whitley.")
    zip: Optional[str] = Field(default=None, description="Postal code.")
    phone: str = Field(..., description="Public phone line or apply-in-person note.")
    website: Optional[str] = Field(default=None, description="Institution website URL.")
    notes: Optional[str] = Field(default=None, description="Contextual notes such as KCTCS affiliation.")


class Program(BaseModel):
    """A nurse aide course offering at one campus or site."""
    id: str = Field(..., description="Unique program id, e.g. scc-naa100-laurel-south.")
    institution_id: str = Field(..., description="Foreign key to Institution.")
    name: str = Field(..., description="Course name, e.g. NAA 100 – Nursing Assistant Skills I.")
    campus: str = Field(..., description="Campus or site name, e.g. Laurel Campus South.")
    city: str = Field(..., description="Program city.")
    county: str = Field(..., description="Program county, e.g. Laurel.")
    cost_range_min: int = Field(default=0, ge=0, description="Low end of tuition cost range in USD; 0 for funded programs.")
    cost_range_max: int = Field(default=0, ge=0, description="High end of tuition cost range in USD.")
    cost_notes: Optional[str] = Field(default=None, description="Cost clarifications, e.g. exam not included.")
    hours_total: int = Field(default=75, ge=0, description="Total clock hours; Kentucky baseline is 75.")
    hours_theory: int = Field(default=59, ge=0, description="Theory clock hours, e.g. 59.")
    hours_clinical: int = Field(default=16, ge=0, description="Supervised clinical clock hours; baseline is at least 16.")
    length_weeks: Optional[int] = Field(default=None, ge=0, description="Program length in weeks; None for rolling self-paced.")
    schedule_type: str = Field(..., description="Enum: day | evening | weekend | self_paced | hybrid.")
    format: str = Field(..., description="Enum: in_person | hybrid | online_self_paced.")
    clinical_setting: Optional[str] = Field(default=None, description="Where clinical hours occur, e.g. Area nursing homes.")
    state_approved: bool = Field(default=True, description="True when the program is Kentucky state-approved.")
    funding_notes: Optional[str] = Field(default=None, description="Funding arrangements, e.g. AHEC-funded free cohort.")
    notes: Optional[str] = Field(default=None, description="Additional program context.")


class Prerequisite(BaseModel):
    """A required admission or training condition for a program."""
    id: str = Field(..., description="Unique prerequisite id.")
    program_id: str = Field(..., description="Foreign key to Program.")
    category: str = Field(..., description="Enum: age | education | health_screening | background_check | supplies | completion | exam | employment | enrollment.")
    description: str = Field(..., description="Verbatim requirement text.")
    required: bool = Field(default=True, description="Whether the requirement is mandatory.")
    source: Optional[str] = Field(default=None, description="Authoritative page citation.")
    notes: Optional[str] = Field(default=None, description="Additional prerequisite context.")


class Cohort(BaseModel):
    """A concrete training session with a start date and tracked seats."""
    id: str = Field(..., description="Unique cohort id.")
    program_id: str = Field(..., description="Foreign key to Program.")
    label: Optional[str] = Field(default=None, description="Human label, e.g. Spring 8-week AM/PM.")
    start_date: str = Field(..., description="Announced start date, ISO date.")
    end_date: Optional[str] = Field(default=None, description="Announced or derived end date, ISO date.")
    application_deadline: Optional[str] = Field(default=None, description="Registration deadline; determines future visibility.")
    seats_capacity: int = Field(default=0, ge=0, description="Total seats.")
    seats_remaining: int = Field(default=0, ge=0, description="Open seats; decremented by successful applications.")
    status: str = Field(default="open", description="Enum: open | waitlist | full | closed | started | completed.")
    meeting_pattern: Optional[str] = Field(default=None, description="Meeting cadence, e.g. Meets one day a week.")
    notes: Optional[str] = Field(default=None, description="Cohort-specific notes.")


class Contact(BaseModel):
    """A person or office users reach for program questions."""
    id: str = Field(..., description="Unique contact id.")
    program_id: str = Field(..., description="Foreign key to Program.")
    name: str = Field(..., description="Contact name.")
    role: Optional[str] = Field(default=None, description="Role, e.g. Nurse Aide instructor / testing coordinator.")
    phone: Optional[str] = Field(default=None, description="Phone number.")
    email: Optional[str] = Field(default=None, description="Email address.")
    office_location: Optional[str] = Field(default=None, description="Office or division.")
    source: Optional[str] = Field(default=None, description="Citation for the contact.")
    notes: Optional[str] = Field(default=None, description="Additional contact notes.")


class Interaction(BaseModel):
    """A logged outreach event with a Contact, optionally generating a pending follow-up."""
    id: str = Field(..., description="Unique interaction id.")
    contact_id: str = Field(..., description="Foreign key to Contact.")
    interaction_type: str = Field(..., description="Enum: phone_call | email | in_person | text | other.")
    direction: str = Field(default="outbound", description="Enum: outbound (default) | inbound.")
    occurred_at: str = Field(..., description="Datetime in Kentucky local time (America/New_York), ISO 8601.")
    summary: str = Field(..., description="Free-text summary.")
    follow_up_at: Optional[str] = Field(default=None, description="Optional scheduled follow-up datetime.")
    follow_up_status: str = Field(default="none", description="Enum: none | pending | done.")


class ProgressPlan(BaseModel):
    """A user's prerequisite checklist for a target program."""
    id: str = Field(..., description="Unique plan id.")
    applicant_name: str = Field(..., description="Name of the user/applicant.")
    program_id: str = Field(..., description="Foreign key to Program.")
    created_at: str = Field(..., description="Creation datetime, Kentucky local.")
    readiness: bool = Field(default=False, description="Derived: true iff every required prerequisite item is completed or waived.")


class ProgressItem(BaseModel):
    """One prerequisite's status inside a Progress Plan."""
    id: str = Field(..., description="Unique progress item id.")
    plan_id: str = Field(..., description="Foreign key to ProgressPlan.")
    prerequisite_id: str = Field(..., description="Foreign key to Prerequisite.")
    status: str = Field(default="not_started", description="Enum: not_started | in_progress | completed | waived.")
    updated_at: Optional[str] = Field(default=None, description="Last status update datetime, Kentucky local.")


class Application(BaseModel):
    """A user's application to a specific cohort (or program) and its admission lifecycle."""
    id: str = Field(..., description="Unique application id.")
    program_id: str = Field(..., description="Foreign key to Program.")
    cohort_id: Optional[str] = Field(default=None, description="Foreign key to Cohort; nullable.")
    applicant_name: str = Field(..., description="Name of the applicant.")
    submitted_at: str = Field(..., description="Application submission datetime, Kentucky local.")
    status: str = Field(default="applied", description="Enum: draft | applied | awaiting_documents | scheduled | accepted | enrolled | denied | withdrawn.")
    decision_date: Optional[str] = Field(default=None, description="Date of decision when accepted/denied/enrolled.")
    decision_notes: Optional[str] = Field(default=None, description="Notes attached to a decision.")
    notes: Optional[str] = Field(default=None, description="Free-form application notes.")


# ===========================================================================
# Seed data
# ===========================================================================

def _seed_institutions() -> Dict[str, Institution]:
    return {
        "scc": Institution(
            id="scc", name="Somerset Community College", type="college",
            address="808 Monticello St", city="Somerset", county="Pulaski", zip="42501",
            phone="(877) 629-9722", website="https://somerset.kctcs.edu",
            notes="Part of KCTCS; KCTCS administers the KY nurse aide program per agreement with CHFS."),
        "rockcastle-regional": Institution(
            id="rockcastle-regional", name="Rockcastle Regional Hospital & Respiratory Care Center", type="hospital",
            address="145 Newcomb Ave", city="Mt. Vernon", county="Rockcastle", zip="40456",
            phone="(888) 515-ROCK", website="https://rockcastleregional.org",
            notes="Hospital-based employer-sponsored SRNA program."),
        "corbin-hnr": Institution(
            id="corbin-hnr", name="Corbin Health & Rehabilitation Center", type="long_term_care_facility",
            address="270 Bacon Creek Rd", city="Corbin", county="Whitley", zip="40701",
            phone="Apply in person", website=None,
            notes="Long-term care facility offering a paid nurse-aide-trainee position."),
    }


def _seed_programs() -> Dict[str, Program]:
    scc_cost_notes = "Exam not included: $95 full SRNA exam, $40 written, $55 oral written (administered at SCC)"
    return {
        "scc-naa100-somerset": Program(
            id="scc-naa100-somerset", institution_id="scc", name="NAA 100 – Nursing Assistant Skills I",
            campus="Somerset Campus", city="Somerset", county="Pulaski",
            cost_range_min=700, cost_range_max=800, cost_notes=scc_cost_notes,
            hours_total=75, hours_theory=59, hours_clinical=16, length_weeks=8,
            schedule_type="hybrid", format="hybrid", clinical_setting="Area nursing homes",
            funding_notes="KCTCS tuition assistance may apply",
            notes="Fall/Spring: 8 week classes (meets one day a week); Summer: 3 week classes. "
                  "NAA 100 is required for SCC Practical Nursing and Associate Degree Nursing programs."),
        "scc-naa100-laurel": Program(
            id="scc-naa100-laurel", institution_id="scc", name="NAA 100 – Nursing Assistant Skills I",
            campus="Laurel Campus (100 University Dr)", city="London", county="Laurel",
            cost_range_min=700, cost_range_max=800, cost_notes=scc_cost_notes,
            hours_total=75, hours_theory=59, hours_clinical=16, length_weeks=8,
            schedule_type="hybrid", format="hybrid", clinical_setting="Area nursing homes",
            funding_notes="KCTCS tuition assistance may apply",
            notes="8-week hybrid class at Laurel Campus; meets one day a week."),
        "scc-naa100-laurel-south": Program(
            id="scc-naa100-laurel-south", institution_id="scc", name="NAA 100 – Nursing Assistant Skills I",
            campus="Laurel Campus South (235 S Laurel Rd)", city="London", county="Laurel",
            cost_range_min=700, cost_range_max=800, cost_notes=scc_cost_notes,
            hours_total=75, hours_theory=59, hours_clinical=16, length_weeks=8,
            schedule_type="hybrid", format="hybrid", clinical_setting="Area nursing homes",
            funding_notes="KCTCS tuition assistance may apply",
            notes="8-week hybrid class at Laurel Campus South in London, KY."),
        "scc-naa100-russell": Program(
            id="scc-naa100-russell", institution_id="scc", name="NAA 100 – Nursing Assistant Skills I",
            campus="Russell Center", city="Russell Springs", county="Russell",
            cost_range_min=700, cost_range_max=800, cost_notes=scc_cost_notes,
            hours_total=75, hours_theory=59, hours_clinical=16, length_weeks=8,
            schedule_type="hybrid", format="hybrid", clinical_setting="Area nursing homes",
            funding_notes="KCTCS tuition assistance may apply",
            notes="8-week hybrid class at SCC Russell Center."),
        "scc-naa100-mccreary": Program(
            id="scc-naa100-mccreary", institution_id="scc", name="NAA 100 – Nursing Assistant Skills I",
            campus="McCreary Center (141 College St)", city="Whitley City", county="McCreary",
            cost_range_min=0, cost_range_max=0,
            cost_notes="AHEC-funded; paid $15/hr to attend. Some cohorts charge a ~$30 fee.",
            hours_total=75, hours_theory=59, hours_clinical=16, length_weeks=8,
            schedule_type="hybrid", format="hybrid", clinical_setting="Area nursing homes",
            funding_notes="McCreary AHEC-funded cohort FREE; participants paid $15/hour to attend (contact 859-218-6164).",
            notes="8-week class at McCreary Center; AHEC-funded cohorts are free with a $15/hr stipend."),
        "rockcastle-srna": Program(
            id="rockcastle-srna", institution_id="rockcastle-regional", name="SRNA Class",
            campus="Hospital Main Campus", city="Mt. Vernon", county="Rockcastle",
            cost_range_min=0, cost_range_max=0,
            cost_notes="Employer-sponsored; class materials provided.",
            hours_total=75, hours_theory=59, hours_clinical=16, length_weeks=None,
            schedule_type="self_paced", format="online_self_paced",
            clinical_setting="on-site skills lab and clinical hours",
            funding_notes="Employer-sponsored; paid trainee option.",
            notes="Program is online and self-paced with access to instructor. Class materials are provided. "
                  "Rockcastle Regional provides on-site skills lab and clinical hours."),
        "corbin-trainee": Program(
            id="corbin-trainee", institution_id="corbin-hnr", name="Nurse Aide Trainee (paid)",
            campus="Corbin Health & Rehabilitation Center", city="Corbin", county="Whitley",
            cost_range_min=0, cost_range_max=0,
            cost_notes="$0 tuition; paid $12/hr training.",
            hours_total=75, hours_theory=59, hours_clinical=16, length_weeks=8,
            schedule_type="day", format="in_person",
            clinical_setting="on-the-job at Corbin Health & Rehabilitation Center",
            funding_notes="Paid nurse-aide-trainee position ($12/hr); apply in person.",
            notes="8-10 week combined classroom/on-the-job training as a paid nurse aide trainee."),
    }


def _seed_prerequisites() -> Dict[str, Prerequisite]:
    result: Dict[str, Prerequisite] = {}
    scc_programs = [
        ("scc-naa100-somerset", "High school diploma or equivalent", "SCC program page"),
        ("scc-naa100-laurel", "High school diploma or equivalent", "SCC program page"),
        ("scc-naa100-laurel-south", "Diploma or G.E.D.", "caregiverlist.com – SCC Laurel Campus South"),
        ("scc-naa100-russell", "High school diploma or equivalent", "SCC program page"),
        ("scc-naa100-mccreary", "High school diploma or equivalent", "SCC program page"),
    ]
    for pid, educ_desc, educ_source in scc_programs:
        result[f"{pid}-tb"] = Prerequisite(
            id=f"{pid}-tb", program_id=pid, category="health_screening",
            description="2-step TB skin test required", required=True,
            source="SCC program page", notes="Instructions to obtain this given in class.")
        result[f"{pid}-bg"] = Prerequisite(
            id=f"{pid}-bg", program_id=pid, category="background_check",
            description="Background check/drug screen required", required=True,
            source="SCC program page", notes="Instructions to obtain this given in class.")
        result[f"{pid}-educ"] = Prerequisite(
            id=f"{pid}-educ", program_id=pid, category="education",
            description=educ_desc, required=True, source=educ_source)
        result[f"{pid}-age"] = Prerequisite(
            id=f"{pid}-age", program_id=pid, category="age",
            description="Minimum 16 years old", required=True, source="KBN; RightChoice FAQ")
        result[f"{pid}-supplies"] = Prerequisite(
            id=f"{pid}-supplies", program_id=pid, category="supplies",
            description="White scrubs and shoes", required=True, source="SCC program page")
        result[f"{pid}-completion"] = Prerequisite(
            id=f"{pid}-completion", program_id=pid, category="completion",
            description="Complete all 75 clock hours and pass NAA 100 with a 'C' or greater",
            required=True, source="SCC program page")
        result[f"{pid}-exam"] = Prerequisite(
            id=f"{pid}-exam", program_id=pid, category="exam",
            description="Pass state nurse aide written + skills exam", required=True,
            source="SCC program page; nursinghome411.org")
        result[f"{pid}-coreq"] = Prerequisite(
            id=f"{pid}-coreq", program_id=pid, category="education",
            description="Reading, math, writing minimums for certificate programs (if not met, co-requisite courses)",
            required=False, source="SCC")

    result["rockcastle-educ"] = Prerequisite(
        id="rockcastle-educ", program_id="rockcastle-srna", category="education",
        description="High school diploma or equivalent is required", required=True, source="Rockcastle page")
    result["rockcastle-age"] = Prerequisite(
        id="rockcastle-age", program_id="rockcastle-srna", category="age",
        description="Minimum 16 years old", required=True, source="KBN; RightChoice FAQ")
    result["rockcastle-tb"] = Prerequisite(
        id="rockcastle-tb", program_id="rockcastle-srna", category="health_screening",
        description="Negative two-step TB skin test (or blood test) before clinical", required=True,
        source="RightChoice FAQ")
    result["rockcastle-bg"] = Prerequisite(
        id="rockcastle-bg", program_id="rockcastle-srna", category="background_check",
        description="Background check per KRS 216.789; not listed on KY Nurse Aide Abuse Registry or "
                    "Kentucky Adult Caregiver Misconduct Registry", required=True, source="RightChoice FAQ")
    result["rockcastle-exam"] = Prerequisite(
        id="rockcastle-exam", program_id="rockcastle-srna", category="exam",
        description="Pass state nurse aide written + skills exam", required=True, source="nursinghome411.org")
    result["rockcastle-enroll"] = Prerequisite(
        id="rockcastle-enroll", program_id="rockcastle-srna", category="enrollment",
        description="Limited to 10 eligible students", required=True, source="South Central KY AHEC Facebook")

    result["corbin-educ"] = Prerequisite(
        id="corbin-educ", program_id="corbin-trainee", category="education",
        description="High school diploma or equivalent", required=True, source="Indeed listing; Corbin Facebook")
    result["corbin-age"] = Prerequisite(
        id="corbin-age", program_id="corbin-trainee", category="age",
        description="Minimum 16 years old", required=True, source="KBN; RightChoice FAQ")
    result["corbin-tb"] = Prerequisite(
        id="corbin-tb", program_id="corbin-trainee", category="health_screening",
        description="Negative two-step TB skin test (or blood test) before clinical", required=True,
        source="RightChoice FAQ")
    result["corbin-bg"] = Prerequisite(
        id="corbin-bg", program_id="corbin-trainee", category="background_check",
        description="Background check per KRS 216.789; not listed on KY Nurse Aide Abuse Registry or "
                    "Kentucky Adult Caregiver Misconduct Registry", required=True, source="RightChoice FAQ")
    result["corbin-exam"] = Prerequisite(
        id="corbin-exam", program_id="corbin-trainee", category="exam",
        description="Pass state nurse aide written + skills exam", required=True, source="nursinghome411.org")
    result["corbin-employment"] = Prerequisite(
        id="corbin-employment", program_id="corbin-trainee", category="employment",
        description="Accept nurse-aide-trainee position (paid $12/hr); apply in person", required=True,
        source="Indeed listing; Corbin Facebook")
    return result


def _seed_cohorts() -> Dict[str, Cohort]:
    return {
        "mccreary-apr17": Cohort(
            id="mccreary-apr17", program_id="scc-naa100-mccreary", label="Spring 8-week AM/PM",
            start_date="2025-04-17", end_date="2025-06-12", application_deadline="2025-04-10",
            seats_capacity=10, seats_remaining=8, status="open", meeting_pattern="Meets one day a week",
            notes="8-week class starting April 17."),
        "mccreary-aug17": Cohort(
            id="mccreary-aug17", program_id="scc-naa100-mccreary", label="8-week NAA 100",
            start_date="2025-08-17", end_date="2025-10-12", application_deadline="2025-08-10",
            seats_capacity=10, seats_remaining=10, status="open", meeting_pattern="Meets one day a week"),
        "mccreary-ahec-free": Cohort(
            id="mccreary-ahec-free", program_id="scc-naa100-mccreary", label="AHEC-funded free cohort ($15/hr stipend)",
            start_date="2025-05-05", end_date="2025-06-30", application_deadline="2025-04-28",
            seats_capacity=12, seats_remaining=12, status="open", meeting_pattern="Meets one day a week",
            notes="FREE; participants paid $15/hour to attend. Contact 859-218-6164."),
        "scc-somerset-spring": Cohort(
            id="scc-somerset-spring", program_id="scc-naa100-somerset", label="Spring 8-week AM/PM",
            start_date="2025-04-15", end_date="2025-06-10", application_deadline="2025-04-08",
            seats_capacity=12, seats_remaining=12, status="open", meeting_pattern="Meets one day a week"),
        "scc-somerset-fall24-bi2": Cohort(
            id="scc-somerset-fall24-bi2", program_id="scc-naa100-somerset", label="Fall 2024 Second Bi-term",
            start_date="2024-10-15", end_date="2024-12-10", application_deadline="2024-10-08",
            seats_capacity=12, seats_remaining=0, status="completed", meeting_pattern="Meets one day a week"),
        "scc-laurel-south-spring": Cohort(
            id="scc-laurel-south-spring", program_id="scc-naa100-laurel-south", label="Spring 8-week AM/PM",
            start_date="2025-04-16", end_date="2025-06-11", application_deadline="2025-04-09",
            seats_capacity=10, seats_remaining=10, status="open", meeting_pattern="Meets one day a week"),
        "scc-laurel-south-fall24-bi2": Cohort(
            id="scc-laurel-south-fall24-bi2", program_id="scc-naa100-laurel-south", label="Fall 2024 Second Bi-term",
            start_date="2024-10-16", end_date="2024-12-11", application_deadline="2024-10-09",
            seats_capacity=10, seats_remaining=0, status="completed", meeting_pattern="Meets one day a week"),
        "scc-laurel-spring": Cohort(
            id="scc-laurel-spring", program_id="scc-naa100-laurel", label="Spring 8-week AM/PM",
            start_date="2025-04-16", end_date="2025-06-11", application_deadline="2025-04-09",
            seats_capacity=10, seats_remaining=10, status="open", meeting_pattern="Meets one day a week"),
        "scc-russell-spring": Cohort(
            id="scc-russell-spring", program_id="scc-naa100-russell", label="Spring 8-week",
            start_date="2025-04-17", end_date="2025-06-12", application_deadline="2025-04-10",
            seats_capacity=10, seats_remaining=10, status="open", meeting_pattern="Meets one day a week"),
    }


def _seed_contacts() -> Dict[str, Contact]:
    return {
        "c-christy": Contact(
            id="c-christy", program_id="scc-naa100-laurel-south", name="Christy Crabtree",
            role="Nurse Aide instructor / testing coordinator", phone="606-451-6841",
            email="christy.crabtree@kctcs.edu", office_location="SCC Health Sciences Division",
            source="SCC program page"),
        "c-scc-laurel-south": Contact(
            id="c-scc-laurel-south", program_id="scc-naa100-laurel-south", name="SCC Laurel Campus South",
            role="Campus line", phone="(606) 864-7311", email=None,
            office_location="235 S Laurel Rd, London KY", source="AACC profile"),
        "c-ahec": Contact(
            id="c-ahec", program_id="scc-naa100-mccreary", name="McCreary AHEC-funded program",
            role="Program coordinator", phone="859-218-6164", email=None,
            office_location="McCreary Center", source="SCC McCreary Facebook"),
        "c-scc-mccreary": Contact(
            id="c-scc-mccreary", program_id="scc-naa100-mccreary", name="SCC McCreary Center",
            role="Campus line", phone="(606) 376-7505", email=None,
            office_location="McCreary Center", source="SCC campuses page"),
        "c-rockcastle": Contact(
            id="c-rockcastle", program_id="rockcastle-srna", name="Rockcastle Regional",
            role="SRNA class coordinator", phone="(888) 515-ROCK", email="info@rhrcc.org",
            office_location="145 Newcomb Ave, Mt. Vernon KY", source="Rockcastle page"),
        "c-scc-somerset": Contact(
            id="c-scc-somerset", program_id="scc-naa100-somerset", name="SCC Somerset / Laurel",
            role="Campus line", phone="(606) 679-8501", email=None,
            office_location="SCC Health Sciences Division", source="SCC campuses page"),
        "c-frances": Contact(
            id="c-frances", program_id="scc-naa100-somerset", name="Frances Beaty",
            role="Bi-Term Instructor", phone=None, email=None,
            office_location="SCC Health Sciences Division", source="SCC program page"),
        "c-tanya": Contact(
            id="c-tanya", program_id="scc-naa100-somerset", name="Tanya Cowan",
            role="SCC Health Sciences Division Assistant", phone="606-451-6764",
            email="tanya.cowan@kctcs.edu", office_location="SCC Health Sciences Division",
            source="SCC campuses page"),
        "c-scc-tollfree": Contact(
            id="c-scc-tollfree", program_id="scc-naa100-somerset", name="SCC Admissions (toll-free)",
            role="Admissions", phone="(877) 629-9722", email=None, office_location=None,
            source="SCC campuses page"),
        "c-kctcs": Contact(
            id="c-kctcs", program_id="scc-naa100-somerset", name="KCTCS Nurse Aide Training",
            role="State program line", phone="859-256-3455", email="KYNurseAideTraining@kctcs.edu",
            office_location="KCTCS System Office", source="nurseaide.kctcs.edu"),
        "c-exam": Contact(
            id="c-exam", program_id="scc-naa100-somerset", name="KCTCS Nurse Aide Testing",
            role="Exam scheduling", phone=None, email="nurseaidetesting@kctcs.edu",
            office_location="KCTCS", source="SCC program page"),
        "c-kbn": Contact(
            id="c-kbn", program_id="scc-naa100-somerset", name="KY Board of Nursing Registry",
            role="Registry", phone="(502) 429-3300 / (888) 530-1919", email=None,
            office_location="KY Board of Nursing", source="kbn.ky.gov"),
    }


class CNAProgramCompareKYState(BaseModel):
    """Top-level state model holding the complete environment state."""
    current_time: str = Field(default="2025-03-01T09:00:00-05:00",
                              description="Current time, Kentucky local (America/New_York), ISO 8601.")
    institutions: Dict[str, Institution] = Field(default_factory=_seed_institutions, description="Training providers keyed by id.")
    programs: Dict[str, Program] = Field(default_factory=_seed_programs, description="Nurse aide programs keyed by id.")
    prerequisites: Dict[str, Prerequisite] = Field(default_factory=_seed_prerequisites, description="Prerequisites keyed by id.")
    cohorts: Dict[str, Cohort] = Field(default_factory=_seed_cohorts, description="Training cohorts keyed by id.")
    contacts: Dict[str, Contact] = Field(default_factory=_seed_contacts, description="Program contacts keyed by id.")
    interactions: Dict[str, Interaction] = Field(default_factory=dict, description="Logged interactions keyed by id.")
    progress_plans: Dict[str, ProgressPlan] = Field(default_factory=dict, description="Progress plans keyed by id.")
    progress_items: Dict[str, ProgressItem] = Field(default_factory=dict, description="Progress items keyed by id.")
    applications: Dict[str, Application] = Field(default_factory=dict, description="Applications keyed by id.")
    application_seq: int = Field(default=0, ge=0, description="Deterministic application id counter.")
    interaction_seq: int = Field(default=0, ge=0, description="Deterministic interaction id counter.")
    plan_seq: int = Field(default=0, ge=0, description="Deterministic progress plan id counter.")
    item_seq: int = Field(default=0, ge=0, description="Deterministic progress item id counter.")
    contact_seq: int = Field(default=0, ge=0, description="Deterministic contact id counter.")


DATABASE_SCHEMA = [
    Institution,
    Program,
    Prerequisite,
    Cohort,
    Contact,
    Interaction,
    ProgressPlan,
    ProgressItem,
    Application,
    CNAProgramCompareKYState,
]


# ===========================================================================
# Environment class
# ===========================================================================

VALID_PROGRAM_FORMATS = {"in_person", "hybrid", "online_self_paced"}
VALID_SCHEDULE_TYPES = {"day", "evening", "weekend", "self_paced", "hybrid"}
VALID_INTERACTION_TYPES = {"phone_call", "email", "in_person", "text", "other"}
VALID_DIRECTIONS = {"outbound", "inbound"}
VALID_ITEM_STATUSES = {"not_started", "in_progress", "completed", "waived"}
VALID_APPLICATION_STATUSES = {
    "draft", "applied", "awaiting_documents", "scheduled", "accepted", "enrolled", "denied", "withdrawn",
}
APPLICATION_TRANSITIONS = {
    "draft": {"applied"},
    "applied": {"awaiting_documents", "denied", "withdrawn"},
    "awaiting_documents": {"scheduled", "denied", "withdrawn"},
    "scheduled": {"accepted", "denied", "withdrawn"},
    "accepted": {"enrolled"},
    "enrolled": set(),
    "denied": set(),
    "withdrawn": set(),
}
CATEGORY_ORDER = [
    "age", "education", "health_screening", "background_check",
    "supplies", "completion", "exam", "employment", "enrollment",
]


class CNAProgramCompareKY:
    """Consumer-side nurse-aide training comparison and contact CRM for the London–Somerset, KY region."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = CNAProgramCompareKYState(**config)

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _today_str(self) -> str:
        return self.config.current_time[:10]

    def _cohort_effective_status(self, cohort: Cohort) -> str:
        """Apply date-based transitions: started on start_date, completed after end_date."""
        today = self._today_str()
        if cohort.end_date and today > cohort.end_date:
            return "completed"
        if today >= cohort.start_date:
            return "started"
        return cohort.status

    def _cohort_future_visible(self, cohort: Cohort, today: str) -> bool:
        """G4: a cohort is future-visible when its deadline (or start) is still in the future."""
        if cohort.application_deadline:
            return cohort.application_deadline >= today
        return cohort.start_date > today

    def _next_cohort(self, program_id: str) -> Optional[Cohort]:
        """Earliest open/waitlist future cohort for a program, or None."""
        today = self._today_str()
        candidates = []
        for cohort in self.config.cohorts.values():
            if cohort.program_id != program_id:
                continue
            eff = self._cohort_effective_status(cohort)
            if eff not in ("open", "waitlist"):
                continue
            if not self._cohort_future_visible(cohort, today):
                continue
            candidates.append(cohort)
        candidates.sort(key=lambda c: (c.start_date, c.id))
        return candidates[0] if candidates else None

    def _primary_contact(self, program_id: str) -> Optional[Contact]:
        for contact in self.config.contacts.values():
            if contact.program_id == program_id:
                return contact
        return None

    def _top_prerequisite_gap(self, program: Program) -> Optional[Prerequisite]:
        for pr in self.config.prerequisites.values():
            if pr.program_id == program.id and pr.required:
                return pr
        return None

    def _compute_readiness(self, plan_id: str) -> bool:
        plan = self.config.progress_plans[plan_id]
        items = [i for i in self.config.progress_items.values() if i.plan_id == plan_id]
        required_ids = [
            pr.id for pr in self.config.prerequisites.values()
            if pr.program_id == plan.program_id and pr.required
        ]
        if not required_ids:
            return True
        for prereq_id in required_ids:
            item = next((i for i in items if i.prerequisite_id == prereq_id), None)
            if item is None or item.status not in ("completed", "waived"):
                return False
        return True

    def _find_item(self, plan_id: str, prerequisite_id: str) -> Optional[ProgressItem]:
        for item in self.config.progress_items.values():
            if item.plan_id == plan_id and item.prerequisite_id == prerequisite_id:
                return item
        return None

    def _institution_summary(self, inst: Institution) -> dict:
        return {
            "id": inst.id,
            "name": inst.name,
            "type": inst.type,
            "city": inst.city,
            "county": inst.county,
            "phone": inst.phone,
            "website": inst.website,
        }

    def _prereq_dict(self, pr: Prerequisite) -> dict:
        return {
            "id": pr.id,
            "category": pr.category,
            "description": pr.description,
            "required": pr.required,
            "source": pr.source,
            "notes": pr.notes,
        }

    def _cohort_dict_with_eff(self, cohort: Cohort, eff: Optional[str] = None) -> dict:
        eff = eff or self._cohort_effective_status(cohort)
        return {
            "id": cohort.id,
            "program_id": cohort.program_id,
            "label": cohort.label,
            "start_date": cohort.start_date,
            "end_date": cohort.end_date,
            "application_deadline": cohort.application_deadline,
            "seats_capacity": cohort.seats_capacity,
            "seats_remaining": cohort.seats_remaining,
            "status": eff,
            "meeting_pattern": cohort.meeting_pattern,
            "notes": cohort.notes,
        }

    def _cohort_summary(self, cohort: Cohort) -> dict:
        return {
            "id": cohort.id,
            "start_date": cohort.start_date,
            "status": self._cohort_effective_status(cohort),
            "seats_remaining": cohort.seats_remaining,
        }

    def _contact_dict(self, contact: Contact) -> dict:
        return {
            "id": contact.id,
            "program_id": contact.program_id,
            "name": contact.name,
            "role": contact.role,
            "phone": contact.phone,
            "email": contact.email,
            "office_location": contact.office_location,
            "source": contact.source,
            "notes": contact.notes,
        }

    def _interaction_dict(self, interaction: Interaction) -> dict:
        return {
            "id": interaction.id,
            "contact_id": interaction.contact_id,
            "interaction_type": interaction.interaction_type,
            "direction": interaction.direction,
            "occurred_at": interaction.occurred_at,
            "summary": interaction.summary,
            "follow_up_at": interaction.follow_up_at,
            "follow_up_status": interaction.follow_up_status,
        }

    def _plan_dict(self, plan: ProgressPlan) -> dict:
        return {
            "id": plan.id,
            "applicant_name": plan.applicant_name,
            "program_id": plan.program_id,
            "created_at": plan.created_at,
            "readiness": plan.readiness,
        }

    def _application_short(self, app: Application) -> dict:
        return {
            "id": app.id,
            "program_id": app.program_id,
            "cohort_id": app.cohort_id,
            "applicant_name": app.applicant_name,
            "submitted_at": app.submitted_at,
            "status": app.status,
        }

    def _application_full(self, app: Application) -> dict:
        return {
            "id": app.id,
            "program_id": app.program_id,
            "cohort_id": app.cohort_id,
            "applicant_name": app.applicant_name,
            "submitted_at": app.submitted_at,
            "status": app.status,
            "decision_date": app.decision_date,
            "decision_notes": app.decision_notes,
            "notes": app.notes,
        }

    # ------------------------------------------------------------------
    # Discovery & comparison
    # ------------------------------------------------------------------

    @tool
    def list_institutions(self) -> dict:
        """Enumerate all training providers.

        Args:
            None.

        Returns:
            Dictionary with an institutions array sorted by name.
        """
        insts = sorted(self.config.institutions.values(), key=lambda i: (i.name, i.id))
        return {"institutions": [self._institution_summary(i) for i in insts]}

    @tool
    def get_institution(self, institution_id: str) -> dict:
        """Retrieve one institution with its programs.

        Args:
            institution_id: Slug id of the institution, e.g. scc.

        Returns:
            Institution details plus its program summaries, or a not_found refusal.
        """
        if institution_id not in self.config.institutions:
            return {"error": "not_found", "message": "Institution not found."}
        inst = self.config.institutions[institution_id]
        programs = [p for p in self.config.programs.values() if p.institution_id == institution_id]
        programs.sort(key=lambda p: (p.name, p.id))
        return {
            "id": inst.id,
            "name": inst.name,
            "type": inst.type,
            "address": inst.address,
            "city": inst.city,
            "county": inst.county,
            "zip": inst.zip,
            "phone": inst.phone,
            "website": inst.website,
            "notes": inst.notes,
            "programs": [
                {
                    "id": p.id,
                    "name": p.name,
                    "campus": p.campus,
                    "city": p.city,
                    "county": p.county,
                    "cost_range": {"min": p.cost_range_min, "max": p.cost_range_max},
                }
                for p in programs
            ],
        }

    @tool
    def search_programs(self, city: Optional[str] = None, county: Optional[str] = None,
                        max_cost: Optional[int] = None, format: Optional[str] = None,
                        schedule_type: Optional[str] = None,
                        upcoming_start_after: Optional[str] = None,
                        institution_id: Optional[str] = None) -> dict:
        """Search programs by location, cost, format, schedule, or upcoming start.

        Args:
            city: Filter by program city.
            county: Filter by program county.
            max_cost: Include programs whose cost_range_min is at most this value.
            format: Enum filter (in_person | hybrid | online_self_paced).
            schedule_type: Enum filter (day | evening | weekend | self_paced | hybrid).
            upcoming_start_after: ISO date; only programs with a next start after this date or rolling self-paced.
            institution_id: Filter by institution id.

        Returns:
            Array of program summaries, or an invalid_filter refusal.
        """
        if format is not None and format not in VALID_PROGRAM_FORMATS:
            return {"error": "invalid_filter", "message": "Unknown format or schedule_type value."}
        if schedule_type is not None and schedule_type not in VALID_SCHEDULE_TYPES:
            return {"error": "invalid_filter", "message": "Unknown format or schedule_type value."}
        programs = [p for p in self.config.programs.values()]
        if city is not None:
            programs = [p for p in programs if p.city == city]
        if county is not None:
            programs = [p for p in programs if p.county == county]
        if max_cost is not None:
            programs = [p for p in programs if p.cost_range_min <= max_cost]
        if format is not None:
            programs = [p for p in programs if p.format == format]
        if schedule_type is not None:
            programs = [p for p in programs if p.schedule_type == schedule_type]
        if institution_id is not None:
            programs = [p for p in programs if p.institution_id == institution_id]

        results = []
        for p in programs:
            next_cohort = self._next_cohort(p.id)
            if upcoming_start_after is not None:
                if next_cohort is not None and next_cohort.start_date <= upcoming_start_after:
                    continue
            next_start = next_cohort.start_date if next_cohort else "rolling (self-paced)"
            contact = self._primary_contact(p.id)
            results.append({
                "id": p.id,
                "name": p.name,
                "city": p.city,
                "cost_range": {"min": p.cost_range_min, "max": p.cost_range_max, "notes": p.cost_notes},
                "next_start": next_start,
                "format": p.format,
                "contact_phone": contact.phone if contact else None,
            })
        results.sort(key=lambda r: r["id"])
        return results

    @tool
    def get_program(self, program_id: str) -> dict:
        """Return the full program record used for deep comparison.

        Args:
            program_id: Program id, e.g. scc-naa100-laurel-south.

        Returns:
            Full program details with institution, cost, hours, prerequisites, next cohort, contacts.
        """
        if program_id not in self.config.programs:
            return {"error": "not_found", "message": "Program not found."}
        p = self.config.programs[program_id]
        inst = self.config.institutions[p.institution_id]
        prereqs = [pr for pr in self.config.prerequisites.values() if pr.program_id == program_id]
        next_c = self._next_cohort(program_id)
        contacts = [c for c in self.config.contacts.values() if c.program_id == program_id]
        return {
            "id": p.id,
            "name": p.name,
            "institution": {"id": inst.id, "name": inst.name},
            "campus": p.campus,
            "city": p.city,
            "county": p.county,
            "cost_range": {
                "min": p.cost_range_min,
                "max": p.cost_range_max,
                "currency": "USD",
                "exam_included": False,
                "notes": p.cost_notes,
            },
            "hours": {"total": p.hours_total, "theory": p.hours_theory, "clinical": p.hours_clinical},
            "length_weeks": p.length_weeks,
            "format": p.format,
            "schedule_type": p.schedule_type,
            "clinical_setting": p.clinical_setting,
            "state_approved": p.state_approved,
            "funding_notes": p.funding_notes,
            "notes": p.notes,
            "non_compliant": (p.hours_total < 75 or p.hours_clinical < 16),
            "prerequisites": [self._prereq_dict(pr) for pr in prereqs],
            "next_cohort": self._cohort_summary(next_c) if next_c else None,
            "contacts": [
                {"id": c.id, "name": c.name, "role": c.role, "phone": c.phone, "email": c.email}
                for c in contacts
            ],
        }

    @tool
    def list_program_prerequisites(self, program_id: str) -> dict:
        """List a program's prerequisites grouped by category, state baseline first.

        Args:
            program_id: Program id.

        Returns:
            Dictionary with program_id and groups, or a not_found refusal.
        """
        if program_id not in self.config.programs:
            return {"error": "not_found", "message": "Program not found."}
        prereqs = [pr for pr in self.config.prerequisites.values() if pr.program_id == program_id]
        groups = []
        for cat in CATEGORY_ORDER:
            items = [pr for pr in prereqs if pr.category == cat]
            if items:
                items.sort(key=lambda pr: pr.id)
                groups.append({"category": cat, "items": [self._prereq_dict(pr) for pr in items]})
        seen = set(CATEGORY_ORDER)
        for pr in prereqs:
            if pr.category not in seen:
                seen.add(pr.category)
                items = [x for x in prereqs if x.category == pr.category]
                items.sort(key=lambda x: x.id)
                groups.append({"category": pr.category, "items": [self._prereq_dict(x) for x in items]})
        return {"program_id": program_id, "groups": groups}

    @tool
    def list_cohorts(self, program_id: str, status: Optional[str] = None) -> dict:
        """List a program's cohorts, honoring registration-window visibility.

        Args:
            program_id: Program id.
            status: Optional cohort status filter; default shows future cohorts.

        Returns:
            Dictionary with program_id and cohorts, or a not_found refusal.
        """
        if program_id not in self.config.programs:
            return {"error": "not_found", "message": "Program not found."}
        today = self._today_str()
        cohorts = [c for c in self.config.cohorts.values() if c.program_id == program_id]
        cohorts.sort(key=lambda c: (c.start_date, c.id))
        result = []
        for c in cohorts:
            eff = self._cohort_effective_status(c)
            if status is not None:
                if eff == status:
                    result.append(self._cohort_dict_with_eff(c, eff))
            else:
                if eff in ("open", "waitlist", "full", "closed") and self._cohort_future_visible(c, today):
                    result.append(self._cohort_dict_with_eff(c, eff))
        return {"program_id": program_id, "cohorts": result}

    @tool
    def get_cohort(self, cohort_id: str) -> dict:
        """Read a single cohort's seat and status state.

        Args:
            cohort_id: Cohort id, e.g. mccreary-apr17.

        Returns:
            Cohort details with effective status, or a not_found refusal.
        """
        if cohort_id not in self.config.cohorts:
            return {"error": "not_found", "message": "Cohort not found."}
        cohort = self.config.cohorts[cohort_id]
        return self._cohort_dict_with_eff(cohort)

    @tool
    def get_state_requirements(self) -> dict:
        """Return the Kentucky SRNA regulatory baseline.

        Args:
            None.

        Returns:
            Dictionary of Kentucky minimum-hour, exam, registry, renewal, in-service, and background rules.
        """
        return {
            "minimum_hours": 75,
            "minimum_clinical_hours": 16,
            "regulation": "907 KAR 1:450",
            "exam": "Written + skills, administered by KCTCS; registry: KY Nurse Aide Registry (KY Board of Nursing)",
            "renewal": "8 hours of nursing duties every 24 months",
            "in_service": "12 hours annually (LTC)",
            "background": "KRS 216.789; KY Nurse Aide Abuse Registry / Adult Caregiver Misconduct Registry check",
        }

    @tool
    def list_exam_options(self) -> dict:
        """Return the exam fee schedule used when estimating total program cost.

        Args:
            None.

        Returns:
            Dictionary with site-specific exam fees and the scheduling contact.
        """
        return {
            "sites": [
                {"site": "SCC", "full_srna_exam": 95, "written": 40, "oral_written": 55},
                {"site": "KCTCS (Ashland)", "both": 115, "written": 40, "skills": 75},
            ],
            "scheduling_contact": "nurseaidetesting@kctcs.edu",
        }

    @tool
    def compare_programs(self, program_ids: list) -> dict:
        """Compare 2-4 programs side by side.

        Args:
            program_ids: List of 2-4 distinct program ids.

        Returns:
            Comparison rows, or too_many/not_found refusals.
        """
        if not isinstance(program_ids, list):
            program_ids = [program_ids]
        if len(program_ids) < 2:
            return {"error": "too_many", "message": "At least 2 programs are required for comparison."}
        if len(program_ids) > 4:
            return {"error": "too_many", "message": "At most 4 programs can be compared."}
        for pid in program_ids:
            if pid not in self.config.programs:
                return {"error": "not_found", "message": "One or more programs not found."}
        comparison = []
        for pid in program_ids:
            p = self.config.programs[pid]
            next_c = self._next_cohort(pid)
            next_start = next_c.start_date if next_c else "rolling (self-paced)"
            gap = self._top_prerequisite_gap(p)
            contact = self._primary_contact(pid)
            comparison.append({
                "program_id": p.id,
                "name": p.name,
                "cost_range": {"min": p.cost_range_min, "max": p.cost_range_max, "exam_included": False},
                "hours_total": p.hours_total,
                "length_weeks": p.length_weeks,
                "format": p.format,
                "next_start": next_start,
                "top_prerequisite_gap": gap.description if gap else None,
                "primary_contact": contact.name if contact else None,
            })
        return {"comparison": comparison}

    # ------------------------------------------------------------------
    # Prerequisite tracking
    # ------------------------------------------------------------------

    @tool
    def create_progress_plan(self, applicant_name: str, program_id: str) -> dict:
        """Create a prerequisite checklist for a target program.

        Args:
            applicant_name: User/applicant name.
            program_id: Program id.

        Returns:
            Plan with materialized items, or a not_found refusal.
        """
        if program_id not in self.config.programs:
            return {"error": "not_found", "message": "Program not found."}
        self.config.plan_seq += 1
        plan_id = f"plan-{self.config.plan_seq}"
        plan = ProgressPlan(
            id=plan_id, applicant_name=applicant_name, program_id=program_id,
            created_at=self.config.current_time, readiness=False,
        )
        self.config.progress_plans[plan_id] = plan
        items = []
        required_prereqs = [
            pr for pr in self.config.prerequisites.values()
            if pr.program_id == program_id and pr.required
        ]
        for pr in required_prereqs:
            self.config.item_seq += 1
            item_id = f"pi-{self.config.item_seq}"
            item = ProgressItem(
                id=item_id, plan_id=plan_id, prerequisite_id=pr.id,
                status="not_started", updated_at=None,
            )
            self.config.progress_items[item_id] = item
            items.append(item)
        plan.readiness = self._compute_readiness(plan_id)
        return {
            "plan": self._plan_dict(plan),
            "items": [
                {"id": item.id, "prerequisite_id": item.prerequisite_id,
                 "status": item.status, "updated_at": item.updated_at}
                for item in items
            ],
        }

    @tool
    def update_prerequisite_status(self, plan_id: str, prerequisite_id: str, status: str) -> dict:
        """Mark progress toward prerequisites and recompute plan readiness.

        Args:
            plan_id: Progress plan id.
            prerequisite_id: Prerequisite id that belongs to the plan.
            status: Enum: not_started | in_progress | completed | waived.

        Returns:
            Updated item, plan id, and readiness, or not_found/invalid_status refusals.
        """
        if plan_id not in self.config.progress_plans:
            return {"error": "not_found", "message": "Plan or prerequisite not found."}
        if status not in VALID_ITEM_STATUSES:
            return {"error": "invalid_status", "message": "Status must be not_started, in_progress, completed, or waived."}
        item = self._find_item(plan_id, prerequisite_id)
        if item is None:
            return {"error": "not_found", "message": "Plan or prerequisite not found."}
        item.status = status
        item.updated_at = self.config.current_time
        plan = self.config.progress_plans[plan_id]
        plan.readiness = self._compute_readiness(plan_id)
        return {
            "plan_id": plan_id,
            "item": {"id": item.id, "prerequisite_id": item.prerequisite_id,
                     "status": item.status, "updated_at": item.updated_at},
            "readiness": plan.readiness,
        }

    @tool
    def get_progress_plan(self, plan_id: str) -> dict:
        """Read current prerequisite statuses, readiness, and next available cohort.

        Args:
            plan_id: Progress plan id.

        Returns:
            Plan, items, readiness, and next cohort, or a not_found refusal.
        """
        if plan_id not in self.config.progress_plans:
            return {"error": "not_found", "message": "Progress plan not found."}
        plan = self.config.progress_plans[plan_id]
        items = [i for i in self.config.progress_items.values() if i.plan_id == plan_id]
        items.sort(key=lambda i: i.id)
        next_c = self._next_cohort(plan.program_id)
        return {
            "plan": self._plan_dict(plan),
            "items": [{"prerequisite_id": i.prerequisite_id, "status": i.status} for i in items],
            "next_cohort": (
                {"id": next_c.id, "start_date": next_c.start_date, "status": self._cohort_effective_status(next_c)}
                if next_c else None
            ),
        }

    # ------------------------------------------------------------------
    # Applications
    # ------------------------------------------------------------------

    @tool
    def create_application(self, program_id: str, cohort_id: Optional[str] = None,
                           applicant_name: str = "", submitted_at: Optional[str] = None,
                           notes: Optional[str] = None) -> dict:
        """Apply to a cohort (or a program without a fixed cohort), consuming a seat when available.

        Args:
            program_id: Program id.
            cohort_id: Optional cohort id; omitted when applying to a program without a fixed cohort.
            applicant_name: Applicant name.
            submitted_at: Submission datetime; defaults to current Kentucky time.
            notes: Optional application notes.

        Returns:
            Application and updated cohort, or a refusal with no state change.
        """
        if program_id not in self.config.programs:
            return {"error": "not_found", "message": "Program or cohort not found."}
        cohort = None
        if cohort_id is not None:
            if cohort_id not in self.config.cohorts:
                return {"error": "not_found", "message": "Program or cohort not found."}
            cohort = self.config.cohorts[cohort_id]
            if cohort.program_id != program_id:
                return {"error": "not_found", "message": "Program or cohort not found."}
            eff = self._cohort_effective_status(cohort)
            if eff in ("full", "closed", "completed"):
                return {"error": "cohort_full_or_closed", "message": "This cohort is full, closed, or completed."}
            if eff == "started":
                return {"error": "cohort_started", "message": "This cohort has already started."}
            if eff == "open" and cohort.seats_remaining > 0:
                cohort.seats_remaining -= 1
                if cohort.seats_remaining == 0:
                    cohort.status = "waitlist"

        self.config.application_seq += 1
        app_id = f"app-{self.config.application_seq}"
        submitted = submitted_at if submitted_at else self.config.current_time
        app = Application(
            id=app_id, program_id=program_id, cohort_id=cohort_id,
            applicant_name=applicant_name, submitted_at=submitted, status="applied",
            decision_date=None, decision_notes=None, notes=notes,
        )
        self.config.applications[app_id] = app
        cohort_after = None
        if cohort is not None:
            cohort_after = {
                "id": cohort.id,
                "seats_remaining": cohort.seats_remaining,
                "status": self._cohort_effective_status(cohort),
            }
        return {
            "application_id": app_id,
            "status": app.status,
            "submitted_at": submitted,
            "program_id": program_id,
            "cohort_id": cohort_id,
            "cohort_after": cohort_after,
        }

    @tool
    def update_application_status(self, application_id: str, status: str,
                                  decision_date: Optional[str] = None,
                                  decision_notes: Optional[str] = None) -> dict:
        """Advance or withdraw an application through its lifecycle.

        Args:
            application_id: Application id.
            status: Target application status.
            decision_date: Optional decision date.
            decision_notes: Optional notes for the decision.

        Returns:
            Updated application, or not_found/invalid_transition refusals.
        """
        if application_id not in self.config.applications:
            return {"error": "not_found", "message": "Application not found."}
        app = self.config.applications[application_id]
        if status not in VALID_APPLICATION_STATUSES:
            return {"error": "invalid_transition", "message": "Cannot move application to that status."}
        if status not in APPLICATION_TRANSITIONS.get(app.status, set()):
            return {"error": "invalid_transition", "message": "Cannot move application to that status."}
        app.status = status
        if decision_date is not None:
            app.decision_date = decision_date
        if decision_notes is not None:
            app.decision_notes = decision_notes
        return {"application": self._application_full(app)}

    @tool
    def list_applications(self, status: Optional[str] = None, program_id: Optional[str] = None) -> dict:
        """List applications, optionally filtered by status or program.

        Args:
            status: Optional application status filter.
            program_id: Optional program filter.

        Returns:
            Dictionary with applications sorted by submitted_at descending.
        """
        apps = [
            a for a in self.config.applications.values()
            if (status is None or a.status == status)
            and (program_id is None or a.program_id == program_id)
        ]
        apps.sort(key=lambda a: (a.submitted_at, a.id), reverse=True)
        return {"applications": [self._application_short(a) for a in apps]}

    @tool
    def get_application(self, application_id: str) -> dict:
        """Drill into one application with its program, cohort, and contact interactions.

        Args:
            application_id: Application id.

        Returns:
            Application, program, cohort, and interactions, or a not_found refusal.
        """
        if application_id not in self.config.applications:
            return {"error": "not_found", "message": "Application not found."}
        app = self.config.applications[application_id]
        program = self.config.programs[app.program_id]
        cohort = self.config.cohorts.get(app.cohort_id) if app.cohort_id else None
        contact_ids = [c.id for c in self.config.contacts.values() if c.program_id == app.program_id]
        interactions = [i for i in self.config.interactions.values() if i.contact_id in contact_ids]
        interactions.sort(key=lambda i: (i.occurred_at, i.id), reverse=True)
        return {
            "application": self._application_full(app),
            "program": {"id": program.id, "name": program.name, "city": program.city},
            "cohort": (
                {
                    "id": cohort.id,
                    "start_date": cohort.start_date,
                    "status": self._cohort_effective_status(cohort),
                    "seats_remaining": cohort.seats_remaining,
                }
                if cohort else None
            ),
            "interactions": [
                {"id": i.id, "contact_id": i.contact_id, "summary": i.summary, "occurred_at": i.occurred_at}
                for i in interactions
            ],
        }

    # ------------------------------------------------------------------
    # Contact tracking (CRM)
    # ------------------------------------------------------------------

    @tool
    def list_contacts(self, program_id: Optional[str] = None) -> dict:
        """List program contacts with pending follow-up counts.

        Args:
            program_id: Optional program filter.

        Returns:
            Dictionary with contacts, each including a pending_follow_ups count.
        """
        contacts = [c for c in self.config.contacts.values() if program_id is None or c.program_id == program_id]
        contacts.sort(key=lambda c: (c.name, c.id))
        result = []
        for c in contacts:
            pending = sum(
                1 for i in self.config.interactions.values()
                if i.contact_id == c.id and i.follow_up_status == "pending"
            )
            result.append({
                "id": c.id,
                "program_id": c.program_id,
                "name": c.name,
                "role": c.role,
                "phone": c.phone,
                "email": c.email,
                "office_location": c.office_location,
                "pending_follow_ups": pending,
            })
        return {"contacts": result}

    @tool
    def get_contact(self, contact_id: str) -> dict:
        """View one contact and the full history of interactions with them.

        Args:
            contact_id: Contact id.

        Returns:
            Contact plus interactions sorted descending, or a not_found refusal.
        """
        if contact_id not in self.config.contacts:
            return {"error": "not_found", "message": "Contact not found."}
        contact = self.config.contacts[contact_id]
        interactions = [i for i in self.config.interactions.values() if i.contact_id == contact_id]
        interactions.sort(key=lambda i: (i.occurred_at, i.id), reverse=True)
        return {
            "contact": self._contact_dict(contact),
            "interactions": [self._interaction_dict(i) for i in interactions],
        }

    @tool
    def create_contact(self, program_id: str, name: str = "", role: Optional[str] = None,
                       phone: Optional[str] = None, email: Optional[str] = None,
                       office_location: Optional[str] = None, notes: Optional[str] = None) -> dict:
        """Add a program contact to the CRM.

        Args:
            program_id: Program id.
            name: Contact name (required).
            role: Contact role.
            phone: Contact phone.
            email: Contact email.
            office_location: Office or division.
            notes: Extra notes.

        Returns:
            Created contact, or not_found/missing_name refusals.
        """
        if program_id not in self.config.programs:
            return {"error": "not_found", "message": "Program not found."}
        if not name or not name.strip():
            return {"error": "missing_name", "message": "Contact name is required."}
        self.config.contact_seq += 1
        cid = f"c-{self.config.contact_seq}"
        contact = Contact(
            id=cid, program_id=program_id, name=name, role=role, phone=phone, email=email,
            office_location=office_location, source=None, notes=notes,
        )
        self.config.contacts[cid] = contact
        return {"contact": self._contact_dict(contact)}

    @tool
    def update_contact(self, contact_id: str, name: Optional[str] = None, role: Optional[str] = None,
                       phone: Optional[str] = None, email: Optional[str] = None,
                       office_location: Optional[str] = None, notes: Optional[str] = None) -> dict:
        """Update mutable contact details.

        Args:
            contact_id: Contact id.
            name: Updated name.
            role: Updated role.
            phone: Updated phone.
            email: Updated email.
            office_location: Updated office location.
            notes: Updated notes.

        Returns:
            Updated contact, or a not_found refusal.
        """
        if contact_id not in self.config.contacts:
            return {"error": "not_found", "message": "Contact not found."}
        contact = self.config.contacts[contact_id]
        if name is not None:
            contact.name = name
        if role is not None:
            contact.role = role
        if phone is not None:
            contact.phone = phone
        if email is not None:
            contact.email = email
        if office_location is not None:
            contact.office_location = office_location
        if notes is not None:
            contact.notes = notes
        return {"contact": self._contact_dict(contact)}

    @tool
    def log_interaction(self, contact_id: str, interaction_type: str, direction: str = "outbound",
                        occurred_at: Optional[str] = None, summary: str = "",
                        follow_up_at: Optional[str] = None) -> dict:
        """Record an outreach event with a contact, optionally creating a follow-up.

        Args:
            contact_id: Contact id.
            interaction_type: Enum: phone_call | email | in_person | text | other.
            direction: Enum: outbound (default) | inbound.
            occurred_at: Interaction datetime; defaults to current Kentucky time.
            summary: Free-text summary.
            follow_up_at: Optional scheduled follow-up datetime.

        Returns:
            Created interaction, or a refusal.
        """
        if contact_id not in self.config.contacts:
            return {"error": "not_found", "message": "Contact not found."}
        if interaction_type not in VALID_INTERACTION_TYPES:
            return {"error": "invalid_interaction_type",
                    "message": "interaction_type must be one of phone_call, email, in_person, text, other."}
        if direction not in VALID_DIRECTIONS:
            return {"error": "invalid_direction", "message": "direction must be outbound or inbound."}
        self.config.interaction_seq += 1
        iid = f"int-{self.config.interaction_seq}"
        occurred = occurred_at if occurred_at else self.config.current_time
        follow_up_status = "pending" if follow_up_at else "none"
        interaction = Interaction(
            id=iid, contact_id=contact_id, interaction_type=interaction_type,
            direction=direction, occurred_at=occurred, summary=summary,
            follow_up_at=follow_up_at, follow_up_status=follow_up_status,
        )
        self.config.interactions[iid] = interaction
        return self._interaction_dict(interaction)

    @tool
    def list_interactions(self, contact_id: str, since: Optional[str] = None) -> dict:
        """Read the chronological interaction history with one contact.

        Args:
            contact_id: Contact id.
            since: Optional ISO date filter; only interactions on or after this date.

        Returns:
            Dictionary with interactions sorted descending by occurred_at.
        """
        if contact_id not in self.config.contacts:
            return {"interactions": []}
        interactions = [i for i in self.config.interactions.values() if i.contact_id == contact_id]
        if since:
            interactions = [i for i in interactions if i.occurred_at[:10] >= since]
        interactions.sort(key=lambda i: (i.occurred_at, i.id), reverse=True)
        return {"interactions": [self._interaction_dict(i) for i in interactions]}

    @tool
    def list_follow_ups(self, due_before: Optional[str] = None, status: str = "pending") -> dict:
        """Serve as the CRM to-do view: pending follow-ups due within a window.

        Args:
            due_before: ISO datetime; defaults to now + 7 days.
            status: Follow-up status filter; defaults to pending.

        Returns:
            Array of follow-up items with contact and program context.
        """
        now = datetime.fromisoformat(self.config.current_time)
        due = datetime.fromisoformat(due_before) if due_before else now + timedelta(days=7)
        results = []
        for interaction in self.config.interactions.values():
            if interaction.follow_up_status != status:
                continue
            if interaction.follow_up_at is None:
                continue
            if datetime.fromisoformat(interaction.follow_up_at) >= due:
                continue
            contact = self.config.contacts.get(interaction.contact_id)
            program_name = None
            if contact is not None:
                prog = self.config.programs.get(contact.program_id)
                program_name = prog.name if prog is not None else contact.program_id
            results.append({
                "follow_up_id": interaction.id,
                "contact": contact.name if contact is not None else interaction.contact_id,
                "program": program_name,
                "due": interaction.follow_up_at,
                "summary": interaction.summary,
            })
        results.sort(key=lambda r: (r["due"], r["follow_up_id"]))
        return results

    @tool
    def complete_follow_up(self, follow_up_id: str) -> dict:
        """Mark a pending follow-up as done.

        Args:
            follow_up_id: Interaction id with follow_up_status pending.

        Returns:
            Updated interaction, or not_found/not_pending refusals.
        """
        if follow_up_id not in self.config.interactions:
            return {"error": "not_found", "message": "Follow-up not found."}
        interaction = self.config.interactions[follow_up_id]
        if interaction.follow_up_status != "pending":
            return {"error": "not_pending", "message": "This interaction has no pending follow-up."}
        interaction.follow_up_status = "done"
        return {"interaction": self._interaction_dict(interaction)}


TOOL_CLASS = CNAProgramCompareKY
