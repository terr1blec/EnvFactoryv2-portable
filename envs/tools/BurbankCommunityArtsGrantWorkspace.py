"""City of Burbank Community Arts Grant workspace environment.

Models a municipal arts-grant application lifecycle end to end: applicant and
project creation, program-narrative sections, a line-item project budget, an
evaluation plan, a supporting-document checklist, finalization with a
confirmation tracker, and a countdown to the Friday December 12, 5:00 PM PST
deadline.
"""

import re
from datetime import date, datetime
from pathlib import Path
from typing import Dict, List, Optional, Union

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Reference data (immutable constants used to seed and validate state)
# ---------------------------------------------------------------------------

NARRATIVE_PROMPTS = {
    "project_description": {
        "prompt": "1-2 sentences. This description will be used to describe the project in any public listings. Complete this sentence: Funding from the City of Burbank will support….",
        "word_limit": "1-2 sentences",
    },
    "project_narrative": {
        "prompt": "This section consists of questions that highlight the details of your proposed project (who, what, when, where…). IMPORTANT: Community Arts Project Grants require a public benefit via an interactive component or culminating performance, exhibition, or event that is open to the general public.",
        "word_limit": None,
    },
    "artistic_statement": {
        "prompt": "This section consists of questions for individual artist applicants only. Please provide an artistic statement (individual artists) describing your creative practice, artistic intent, and the quality of the proposed work.",
        "word_limit": None,
    },
    "community_access_impact": {
        "prompt": "Project includes a high level of community engagement and outreach that will make a positive impact for Burbank residents, businesses, and visitors.",
        "word_limit": None,
    },
    "project_viability": {
        "prompt": "The applicant submits a thorough application with realistic project budget, timeline, goals, and evaluation plan.",
        "word_limit": None,
    },
    "cultural_equity_inclusion": {
        "prompt": "Applicants and projects demonstrate values, policies, and practices that all people are represented and included.",
        "word_limit": None,
    },
}

DISCIPLINES = [
    "theatre", "dance", "music", "visual_arts", "multi_disciplinary",
    "film", "literary_arts", "other",
]

PUBLIC_BENEFIT_TYPES = [
    "interactive_component", "culminating_performance", "exhibition", "event",
]

VENUES = [
    "Boys & Girls Club of Burbank and the Greater East Valley",
    "The Colony Theatre",
    "First Christian Church",
    "First Presbyterian Church",
    "LA Connection Comedy Theatre",
    "Lincoln Beer Company",
    "Salit Conservatory of Music",
    "Stough Canyon Park",
    "Stu Space",
    "The Victory Theatre Center",
]

LA_COUNTY_CITIES = frozenset({
    "Agoura Hills", "Alhambra", "Arcadia", "Artesia", "Avalon", "Azusa",
    "Baldwin Park", "Bell", "Bell Gardens", "Bellflower", "Beverly Hills",
    "Bradbury", "Burbank", "Calabasas", "Carson", "Cerritos", "Claremont",
    "Commerce", "Compton", "Covina", "Cudahy", "Culver City", "Diamond Bar",
    "Downey", "Duarte", "El Monte", "El Segundo", "Gardena", "Glendale",
    "Glendora", "Hawaiian Gardens", "Hawthorne", "Hermosa Beach", "Hidden Hills",
    "Huntington Park", "Industry", "Inglewood", "Irwindale", "La Cañada Flintridge",
    "La Habra Heights", "La Mirada", "La Puente", "La Verne", "Lakewood",
    "Lancaster", "Lawndale", "Lomita", "Long Beach", "Los Angeles", "Lynwood",
    "Malibu", "Manhattan Beach", "Maywood", "Monrovia", "Montebello",
    "Monterey Park", "Norwalk", "Palmdale", "Palos Verdes Estates", "Paramount",
    "Pasadena", "Pico Rivera", "Pomona", "Rancho Palos Verdes", "Redondo Beach",
    "Rolling Hills", "Rolling Hills Estates", "Rosemead", "San Dimas",
    "San Fernando", "San Gabriel", "San Marino", "Santa Clarita", "Santa Fe Springs",
    "Santa Monica", "Sierra Madre", "Signal Hill", "South El Monte",
    "South Gate", "South Pasadena", "Temple City", "Torrance", "Vernon",
    "Walnut", "West Covina", "West Hollywood", "Westlake Village", "Whittier",
})

BUDGET_WORKBOOK = {
    "income": {
        "earned": [
            "Ticket Sales", "Merchandise/Concession Sales", "Parking",
            "Dues/Subscriptions", "Contracted Services/Fees", "Rental Income",
            "Advertising Income", "Sponsorship Income", "Other",
        ],
        "contributed": [
            "City of Burbank Grant Request", "Individual/Board Contributions",
            "Corporate Contributions", "Foundation Contributions", "Government – Other",
            "Special Events/Fundraisers", "Other", "In-kind*",
        ],
    },
    "expense": {
        "personnel": [
            "Artists/Performers – Salaries", "Technical Staff – Salaries",
            "Fundraising Staff – Salaries", "General/Administrative Staff – Salaries",
            "Fringe Benefits",
        ],
        "operating": [
            "Accounting", "Advertising, Marketing & PR", "Artist/Performer Fees (Non-Salaried)",
            "Catering/Hospitality", "Cost of Sales", "Equipment Rental", "Fundraising",
            "Honoraria", "Insurance", "Internet/Website", "Lodging/Meals", "Permits",
            "Postage/Shipping", "Printing", "Production/Exhibition Costs",
            "Space Rental Fees", "Supplies", "Telephone", "Travel", "Utilities",
            "Other", "In-kind*",
        ],
    },
}

GREYED_CATEGORIES = ["Fundraising", "Catering/Hospitality", "Cost of Sales", "Lodging/Meals"]

INDIVIDUAL_REQUIRED_DOCUMENTS = [
    "artist_resume_cv", "venue_letter_of_intent", "work_sample_1", "work_sample_2",
]
ORG_REQUIRED_DOCUMENTS = [
    "proof_of_nonprofit_501c3", "board_of_directors_list",
    "organizational_financial_statement", "ca_sos_active_status",
    "venue_letter_of_intent", "work_sample_1", "work_sample_2",
]
SUPPORT_MATERIAL_TYPES = ["support_material_1", "support_material_2"]

REVIEW_CRITERIA = {
    "artistic_quality_and_merit": {"name": "Artistic Quality and Merit", "points": 40},
    "community_access_and_impact": {"name": "Community Access and Impact", "points": 30},
    "project_viability": {"name": "Project Viability/Managerial and Fiscal Competence", "points": 20},
    "cultural_equity_inclusion": {"name": "Cultural Equity & Inclusion", "points": 10},
    "burbank_residency_credit": {"name": "Burbank Residency Credit (automatic)", "points": 5},
}

TIMELINE_ORDER = ["opens", "workshop", "office_hours", "deadline", "panel_review", "notification", "project_period"]
TIMELINE_MILESTONES = {
    "opens": {"label": "Grant Opportunity Opens", "date": "2026-09-08"},
    "workshop": {"label": "Application Workshop 4:00pm – 5:00pm (Zoom)", "date": "2026-11-18"},
    "office_hours": {"label": "Office Hours Workshop/Q&A 11:00am", "date": "2026-12-02"},
    "deadline": {"label": "Applications Due no later than 5pm PST", "date": "2026-12-12"},
    "panel_review": {"label": "Panel Review", "date": "2026-12-15"},
    "notification": {"label": "Grant Recipient Notification", "date": "2027-01-18"},
    "project_period": {"label": "Project Period (Mar 1 – Feb 28)", "date": "2027-03-01"},
}

TRACKER_KEYS = [
    "application_created", "narrative_complete", "budget_balanced",
    "documents_uploaded", "finalized_submitted",
]


def _parse_dt(value: str) -> datetime:
    """Parse an ISO-8601 datetime string, tolerating a trailing Z."""
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _parse_date(value: str) -> date:
    """Parse an ISO-8601 date string."""
    return date.fromisoformat(value)


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------

class GrantCycle(BaseModel):
    """The single active Community Arts Grant funding cycle."""

    id: str = Field(default="CAG-2026", description="Cycle identifier, e.g. CAG-2026.")
    name: str = Field(default="Community Arts Grant Program", description="Program name.")
    opens_on: str = Field(default="2026-09-08T09:00:00-07:00", description="Grant Opportunity Opens.")
    workshop_on: str = Field(default="2026-11-18T16:00:00-08:00", description="Application Workshop 4:00pm-5:00pm via Zoom.")
    office_hours_on: str = Field(default="2026-12-02T11:00:00-08:00", description="Office Hours Workshop/Q&A 11:00am.")
    deadline: str = Field(default="2026-12-12T17:00:00-08:00", description="Applications Due Friday December 12 at 5:00 PM PST.")
    panel_review_start: str = Field(default="2026-12-14", description="Panel Review start date.")
    panel_review_end: str = Field(default="2027-01-08", description="Panel Review end date.")
    notification_date: str = Field(default="2027-01-18", description="Grant Recipient Notification date.")
    project_period_start: str = Field(default="2027-03-01", description="Project Period start (March 1).")
    project_period_end: str = Field(default="2028-02-28", description="Project Period end (February 28).")
    min_grant: float = Field(default=1000.0, ge=0, description="Minimum grant request, $1,000.")
    max_grant: float = Field(default=5000.0, ge=0, description="Maximum grant request, $5,000.")
    status: str = Field(default="open", description="Lifecycle state: open, panel_review, notification, or closed.")


class Applicant(BaseModel):
    """An individual artist or nonprofit arts organization applying for a grant."""

    id: str = Field(..., description="Stable id assigned at creation.")
    applicant_type: str = Field(..., description="individual_artist or nonprofit_arts_organization.")
    legal_name: str = Field(..., description="The organization or artist that will contract with the City of Burbank.")
    doing_business_as: str = Field(default="", description="Optional alternate public-facing name.")
    email: str = Field(..., description="Required contact email.")
    phone: str = Field(..., description="Required contact phone.")
    mailing_address: str = Field(..., description="Mailing address used to compute Burbank residency.")
    city: str = Field(..., description="Applicant base city; must be in Los Angeles County.")
    website: str = Field(default="", description="Optional website.")
    tax_id: str = Field(default="", description="EIN for organizations; SSN/ITIN for individuals.")
    is_burbank_resident: bool = Field(default=False, description="Computed from mailing_address; drives the 5-point residency credit.")
    years_practicing: int = Field(default=0, ge=0, description="Individual applicants only; must be at least 2.")
    age: int = Field(default=0, ge=0, description="Individual applicants only; must be at least 21.")
    is_501c3: bool = Field(default=False, description="Organizations only; must be true.")
    years_public_programming: int = Field(default=0, ge=0, description="Organizations only; must be at least 2.")
    prior_city_funding: str = Field(default="", description="Optional history of prior City of Burbank funding.")


class Project(BaseModel):
    """The proposed arts project completed in Burbank."""

    id: str = Field(..., description="Stable id assigned at creation.")
    title: str = Field(..., description="Project title; used for the duplicate-project check.")
    discipline: str = Field(..., description="One of the allowed disciplines.")
    start_date: str = Field(..., description="Project start; must fall within the cycle project period.")
    end_date: str = Field(..., description="Project end; must fall within the cycle project period.")
    venue: str = Field(..., description="Venue from the official Burbank venues list.")
    venue_address: str = Field(..., description="Venue address.")
    public_benefit_type: str = Field(..., description="Required public benefit type.")
    target_audience: str = Field(..., description="Description of the intended audience.")
    estimated_attendance: Optional[int] = Field(default=None, ge=0, description="Optional attendance estimate.")


class Application(BaseModel):
    """The submission record tying an applicant and project to narrative, budget, documents, and confirmation."""

    id: str = Field(..., description="Stable id assigned at creation.")
    cycle_id: str = Field(..., description="Foreign key to the active GrantCycle.")
    applicant_id: str = Field(..., description="Foreign key to the Applicant.")
    project_id: str = Field(..., description="Foreign key to the Project.")
    status: str = Field(default="draft", description="Lifecycle: draft, finalized, submitted, or withdrawn.")
    grant_request_amount: float = Field(..., ge=0, description="City of Burbank grant request between $1,000 and $5,000.")
    created_at: str = Field(..., description="Timestamp when the application was created.")
    updated_at: str = Field(..., description="Timestamp of the last content change.")
    finalized_at: Optional[str] = Field(default=None, description="Set by finalize_application.")
    submitted_at: Optional[str] = Field(default=None, description="Set by finalize_application.")
    confirmation_id: Optional[str] = Field(default=None, description="Issued by finalize_application.")
    tracker_milestones: Dict[str, str] = Field(default_factory=dict, description="Confirmed-at timestamps for tracker milestones.")


class NarrativeSection(BaseModel):
    """One prompt plus answer block in the program narrative."""

    id: str = Field(..., description="Stable id.")
    application_id: str = Field(..., description="Owning application.")
    section_key: str = Field(..., description="Section key mapped to review criteria.")
    prompt: str = Field(..., description="Immutable official prompt text.")
    content: str = Field(default="", description="Applicant-written answer.")
    word_limit: Optional[str] = Field(default=None, description="Optional posted limit, e.g. 1-2 sentences.")
    is_required: bool = Field(default=True, description="Whether the section must be answered before finalize.")


class Budget(BaseModel):
    """The project budget workbook for an application."""

    id: str = Field(..., description="Stable id.")
    application_id: str = Field(..., description="Owning application.")
    earned_subtotal: float = Field(default=0.0, ge=0, description="Sum of earned income lines.")
    contributed_subtotal: float = Field(default=0.0, ge=0, description="Sum of contributed income lines.")
    grand_total_income: float = Field(default=0.0, ge=0, description="earned + contributed.")
    personnel_subtotal: float = Field(default=0.0, ge=0, description="Sum of personnel expense lines.")
    operating_subtotal: float = Field(default=0.0, ge=0, description="Sum of operating expense lines.")
    grand_total_expenses: float = Field(default=0.0, ge=0, description="personnel + operating.")
    is_balanced: bool = Field(default=False, description="True when the two grand totals are equal.")


class BudgetLineItem(BaseModel):
    """One row of the budget workbook."""

    id: str = Field(..., description="Stable id.")
    budget_id: str = Field(..., description="Owning budget.")
    side: str = Field(..., description="income or expense.")
    group: str = Field(..., description="earned, contributed, personnel, or operating.")
    category: str = Field(..., description="Category from the official budget workbook.")
    amount: float = Field(..., ge=0, description="Full income amount, or expense total (funded_by_city + funded_by_other).")
    funded_by_city: float = Field(default=0.0, ge=0, description="Portion funded by the City of Burbank.")
    funded_by_other: float = Field(default=0.0, ge=0, description="Portion funded by other sources.")
    in_kind: bool = Field(default=False, description="True for in-kind income or expense.")
    notes: str = Field(default="", description="Optional brief explanation.")


class EvaluationPlan(BaseModel):
    """Goals, outcomes, metrics, method, and timeline for evaluating the project."""

    id: str = Field(..., description="Stable id.")
    application_id: str = Field(..., description="Owning application.")
    goals: str = Field(default="", description="Desired end result of the project.")
    outcomes: str = Field(default="", description="Measurable results expected.")
    metrics: str = Field(default="", description="Indicators used to know goals are accomplished.")
    evaluation_method: str = Field(default="", description="How evidence is collected.")
    evaluation_timeline: str = Field(default="", description="When evidence is collected.")


class SupportingDocument(BaseModel):
    """One required or optional upload for an application."""

    id: str = Field(..., description="Stable id.")
    application_id: str = Field(..., description="Owning application.")
    document_type: str = Field(..., description="Checklist document type for the applicant.")
    file_name: str = Field(..., description="Uploaded file name.")
    file_url: str = Field(..., description="Simulated upload location.")
    notes: str = Field(default="", description="Optional notes.")
    uploaded_at: str = Field(..., description="Timestamp of the upload.")
    is_required: bool = Field(default=True, description="Derived from the applicant type's checklist.")


class TrackerMilestone(BaseModel):
    """A tracker milestone with its confirmation timestamp."""

    confirmed_at: str = Field(..., description="Timestamp when the milestone was confirmed.")


class Submission(BaseModel):
    """The confirmation record produced by finalize_application."""

    id: str = Field(..., description="Stable id.")
    application_id: str = Field(..., description="Owning application.")
    confirmation_id: str = Field(..., description="Issued confirmation, e.g. CAG-2026-000123.")
    submitted_at: str = Field(..., description="Actual submission timestamp.")
    deadline_met: bool = Field(..., description="True when submitted at or before the December 12 deadline.")
    method: str = Field(default="online_form", description="Submission method.")
    tracker: Dict[str, TrackerMilestone] = Field(default_factory=dict, description="Milestone confirmed_at timestamps.")


class ReviewCriterion(BaseModel):
    """A read-only peer-review scoring criterion."""

    key: str = Field(..., description="Stable key.")
    name: str = Field(..., description="Display name.")
    points: int = Field(..., ge=0, description="Maximum points.")


class TimelineMilestone(BaseModel):
    """A read-only Important Dates milestone."""

    milestone_key: str = Field(..., description="Stable key.")
    label: str = Field(..., description="Official label.")
    date: str = Field(..., description="Date of the milestone.")


def _default_review_criteria() -> Dict[str, ReviewCriterion]:
    return {
        key: ReviewCriterion(key=key, name=info["name"], points=info["points"])
        for key, info in REVIEW_CRITERIA.items()
    }


def _default_timeline_milestones() -> Dict[str, TimelineMilestone]:
    return {
        key: TimelineMilestone(milestone_key=key, label=info["label"], date=info["date"])
        for key, info in TIMELINE_MILESTONES.items()
    }


class GrantWorkspaceState(BaseModel):
    """Top-level scenario model holding the full grant workspace state."""

    current_time: str = Field(default="2026-12-10T09:00:00-08:00", description="Current time as an ISO-8601 string with offset.")
    cycle: GrantCycle = Field(default_factory=GrantCycle, description="The active grant cycle.")
    applicants: Dict[str, Applicant] = Field(default_factory=dict, description="Applicants keyed by applicant id.")
    projects: Dict[str, Project] = Field(default_factory=dict, description="Projects keyed by project id.")
    applications: Dict[str, Application] = Field(default_factory=dict, description="Applications keyed by application id.")
    narrative_sections: Dict[str, List[NarrativeSection]] = Field(default_factory=dict, description="Narrative sections keyed by application id.")
    budgets: Dict[str, Budget] = Field(default_factory=dict, description="Budgets keyed by application id.")
    budget_line_items: Dict[str, List[BudgetLineItem]] = Field(default_factory=dict, description="Budget line items keyed by budget id.")
    evaluation_plans: Dict[str, EvaluationPlan] = Field(default_factory=dict, description="Evaluation plans keyed by application id.")
    supporting_documents: Dict[str, List[SupportingDocument]] = Field(default_factory=dict, description="Supporting documents keyed by application id.")
    submissions: Dict[str, Submission] = Field(default_factory=dict, description="Submissions keyed by application id.")
    review_criteria: Dict[str, ReviewCriterion] = Field(default_factory=_default_review_criteria, description="Review scoring criteria.")
    timeline_milestones: Dict[str, TimelineMilestone] = Field(default_factory=_default_timeline_milestones, description="Important Dates milestones.")
    next_applicant_id: int = Field(default=1, ge=1, description="Counter for deterministic applicant ids.")
    next_project_id: int = Field(default=1, ge=1, description="Counter for deterministic project ids.")
    next_application_id: int = Field(default=1, ge=1, description="Counter for deterministic application ids.")
    next_section_id: int = Field(default=1, ge=1, description="Counter for deterministic narrative section ids.")
    next_budget_id: int = Field(default=1, ge=1, description="Counter for deterministic budget ids.")
    next_line_item_id: int = Field(default=1, ge=1, description="Counter for deterministic budget line item ids.")
    next_evaluation_id: int = Field(default=1, ge=1, description="Counter for deterministic evaluation plan ids.")
    next_document_id: int = Field(default=1, ge=1, description="Counter for deterministic document ids.")
    next_submission_id: int = Field(default=1, ge=1, description="Counter for deterministic submission ids.")
    next_confirmation_number: int = Field(default=1, ge=1, description="Counter for deterministic confirmation numbers.")


DATABASE_SCHEMA = [
    GrantCycle,
    Applicant,
    Project,
    Application,
    NarrativeSection,
    Budget,
    BudgetLineItem,
    EvaluationPlan,
    SupportingDocument,
    TrackerMilestone,
    Submission,
    ReviewCriterion,
    TimelineMilestone,
    GrantWorkspaceState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class BurbankCommunityArtsGrantWorkspace:
    """Workspace for preparing and submitting City of Burbank Community Arts Grant applications."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = GrantWorkspaceState(**config)

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _locked_error(self, app: Application) -> Optional[dict]:
        """Return a refusal dict if the application is locked, else None."""
        if app.status == "submitted":
            return {"error": "FINALIZED", "message": "Application is submitted and cannot be amended."}
        if app.status == "withdrawn":
            return {"error": "WITHDRAWN", "message": "Application has been withdrawn and cannot be amended."}
        return None

    def _past_deadline(self) -> bool:
        """True when the current time is strictly after the cycle deadline."""
        return _parse_dt(self.config.current_time) > _parse_dt(self.config.cycle.deadline)

    def _is_on_or_before_deadline(self, dt_str: str) -> bool:
        """True when the given timestamp is at or before the cycle deadline."""
        return _parse_dt(dt_str) <= _parse_dt(self.config.cycle.deadline)

    def _check_eligibility(self, applicant_type: str, applicant: dict, project: dict) -> List[str]:
        """Return the list of failed eligibility bullets for a proposed application."""
        failed: List[str] = []
        city = (applicant.get("city") or "").strip()
        if city not in LA_COUNTY_CITIES:
            failed.append("Applicant must be based in Los Angeles County")

        venue = (project.get("venue") or "").strip()
        venue_address = (project.get("venue_address") or "").lower()
        if venue not in VENUES and "burbank" not in venue_address:
            failed.append("Project must be completed in the City of Burbank and directly serve Burbank residents, businesses, and visitors")

        public_benefit = (project.get("public_benefit_type") or "").strip()
        if public_benefit not in PUBLIC_BENEFIT_TYPES:
            failed.append("Project must provide a public benefit via an interactive component or culminating performance, exhibition, or event open to the general public")

        if applicant_type == "individual_artist":
            age = int(applicant.get("age") or 0)
            years = int(applicant.get("years_practicing") or 0)
            if age < 21:
                failed.append("Applicant is under 21")
            if years < 2:
                failed.append("Applicant has fewer than two years as a practicing artist")
        else:
            is_501c3 = bool(applicant.get("is_501c3"))
            years = int(applicant.get("years_public_programming") or 0)
            if not is_501c3:
                failed.append("Applicant is not an established 501(c)(3) nonprofit with arts and culture as a primary mission")
            if years < 2:
                failed.append("Organization has fewer than two years of public programming experience")

        return failed

    def _single_application_per_project(self, app: Application) -> bool:
        """True when no other live application in the cycle uses the same project title."""
        project = self.config.projects[app.project_id]
        for other_id, other in self.config.applications.items():
            if other_id == app.id or other.status == "withdrawn":
                continue
            if other.cycle_id != app.cycle_id:
                continue
            other_project = self.config.projects.get(other.project_id)
            if other_project and (other_project.title or "").strip() == (project.title or "").strip():
                return False
        return True

    def _narrative_complete(self, application_id: str) -> bool:
        """True when every required narrative section has non-empty content."""
        sections = self.config.narrative_sections.get(application_id, [])
        return all(s.content.strip() for s in sections if s.is_required)

    def _evaluation_complete(self, plan: EvaluationPlan) -> bool:
        """True when all five evaluation-plan fields are non-empty."""
        return all(
            [
                plan.goals.strip(),
                plan.outcomes.strip(),
                plan.metrics.strip(),
                plan.evaluation_method.strip(),
                plan.evaluation_timeline.strip(),
            ]
        )

    def _document_checklist(self, app: Application) -> List[tuple]:
        """Return [(document_type, is_required), ...] for the applicant type."""
        applicant = self.config.applicants[app.applicant_id]
        if applicant.applicant_type == "individual_artist":
            required = list(INDIVIDUAL_REQUIRED_DOCUMENTS)
            if applicant.is_burbank_resident:
                required.insert(0, "proof_of_residency")
        else:
            required = list(ORG_REQUIRED_DOCUMENTS)
        checklist = [(dt, True) for dt in required] + [(dt, False) for dt in SUPPORT_MATERIAL_TYPES]
        return checklist

    def _document_checklist_summary(self, app: Application) -> dict:
        """Return {'uploaded': [...], 'missing': [...]} in checklist order."""
        checklist = self._document_checklist(app)
        docs = self.config.supporting_documents.get(app.id, [])
        uploaded_types = {d.document_type for d in docs}
        uploaded = [dt for dt, _req in checklist if dt in uploaded_types]
        missing = [dt for dt, req in checklist if req and dt not in uploaded_types]
        return {"uploaded": uploaded, "missing": missing}

    def _document_checklist_output(self, app: Application) -> dict:
        """Return the full document-checklist payload."""
        checklist = self._document_checklist(app)
        docs = self.config.supporting_documents.get(app.id, [])
        uploaded_types = {d.document_type for d in docs}
        ids_by_type: Dict[str, List[str]] = {}
        for d in docs:
            ids_by_type.setdefault(d.document_type, []).append(d.id)
        documents = []
        for dt, req in checklist:
            entry = {
                "document_type": dt,
                "required": req,
                "status": "uploaded" if dt in uploaded_types else "missing",
            }
            if dt in uploaded_types:
                entry["document_id"] = ids_by_type[dt][0]
            documents.append(entry)
        uploaded = [dt for dt, _req in checklist if dt in uploaded_types]
        missing = [dt for dt, req in checklist if req and dt not in uploaded_types]
        return {
            "application_id": app.id,
            "applicant_type": self.config.applicants[app.applicant_id].applicant_type,
            "documents": documents,
            "uploaded": uploaded,
            "missing": missing,
        }

    def _documents_complete(self, application_id: str) -> bool:
        """True when every required document type has at least one upload."""
        app = self.config.applications[application_id]
        checklist = self._document_checklist(app)
        docs = self.config.supporting_documents.get(application_id, [])
        uploaded_types = {d.document_type for d in docs}
        return all(dt in uploaded_types for dt, req in checklist if req)

    def _update_milestone(self, app: Application, key: str) -> None:
        """Record a tracker milestone confirmation timestamp when achieved."""
        if key in app.tracker_milestones:
            return
        if key == "narrative_complete" and self._narrative_complete(app.id):
            app.tracker_milestones[key] = self.config.current_time
        elif key == "budget_balanced" and self.config.budgets[app.id].is_balanced:
            app.tracker_milestones[key] = self.config.current_time
        elif key == "documents_uploaded" and self._documents_complete(app.id):
            app.tracker_milestones[key] = self.config.current_time

    def _recompute_budget(self, budget: Budget) -> None:
        """Recompute budget subtotals, grand totals, and is_balanced from lines."""
        lines = self.config.budget_line_items.get(budget.id, [])
        earned = sum(l.amount for l in lines if l.side == "income" and l.group == "earned")
        contributed = sum(l.amount for l in lines if l.side == "income" and l.group == "contributed")
        personnel = sum(l.amount for l in lines if l.side == "expense" and l.group == "personnel")
        operating = sum(l.amount for l in lines if l.side == "expense" and l.group == "operating")
        budget.earned_subtotal = round(earned, 2)
        budget.contributed_subtotal = round(contributed, 2)
        budget.grand_total_income = round(earned + contributed, 2)
        budget.personnel_subtotal = round(personnel, 2)
        budget.operating_subtotal = round(operating, 2)
        budget.grand_total_expenses = round(personnel + operating, 2)
        budget.is_balanced = abs(budget.grand_total_income - budget.grand_total_expenses) < 0.005

    def _line_output(self, line: BudgetLineItem) -> dict:
        """Return a line item payload for set_budget_line."""
        out = {
            "id": line.id,
            "side": line.side,
            "group": line.group,
            "category": line.category,
            "amount": line.amount,
            "in_kind": line.in_kind,
            "notes": line.notes,
        }
        if line.side == "expense":
            out["funded_by_city"] = line.funded_by_city
            out["funded_by_other"] = line.funded_by_other
            out["total"] = line.amount
        return out

    def _budget_line_summary(self, line: BudgetLineItem) -> dict:
        """Return a line item payload for validate_budget."""
        if line.side == "income":
            out = {
                "side": "income",
                "group": line.group,
                "category": line.category,
                "amount": line.amount,
                "notes": line.notes,
            }
        else:
            out = {
                "side": "expense",
                "group": line.group,
                "category": line.category,
                "funded_by_city": line.funded_by_city,
                "funded_by_other": line.funded_by_other,
                "total": line.amount,
                "notes": line.notes,
            }
        if line.in_kind:
            out["in_kind"] = True
        return out

    def _eligibility_flags(self, app: Application) -> dict:
        """Return the current eligibility flags for an application."""
        applicant = self.config.applicants[app.applicant_id]
        project = self.config.projects[app.project_id]
        flags = {
            "la_county_based": applicant.city in LA_COUNTY_CITIES,
            "burbank_project": project.venue in VENUES or "burbank" in project.venue_address.lower(),
            "public_benefit": project.public_benefit_type in PUBLIC_BENEFIT_TYPES,
            "single_application_per_project": self._single_application_per_project(app),
        }
        if applicant.applicant_type == "individual_artist":
            flags["individual_21_and_2_years"] = applicant.age >= 21 and applicant.years_practicing >= 2
        else:
            flags["organization_501c3_and_2_years"] = applicant.is_501c3 and applicant.years_public_programming >= 2
        return flags

    def _build_report(self, app: Application) -> dict:
        """Build the completeness-report payload for an application."""
        sections = self.config.narrative_sections.get(app.id, [])
        sections_output: Dict[str, dict] = {}
        for s in sections:
            if s.content.strip():
                preview = s.content.strip()
                if len(preview) > 80:
                    preview = preview[:80].rstrip() + "…"
                sections_output[s.section_key] = {"complete": True, "content_preview": preview}
            else:
                sections_output[s.section_key] = {"complete": False}

        budget = self.config.budgets[app.id]
        plan = self.config.evaluation_plans[app.id]
        checklist = self._document_checklist_summary(app)
        eligibility = self._eligibility_flags(app)

        blocking: List[str] = []
        incomplete = [s.section_key for s in sections if s.is_required and not s.content.strip()]
        if incomplete:
            blocking.append("Narrative sections incomplete: " + ", ".join(incomplete))
        if not budget.is_balanced:
            blocking.append("Budget is unbalanced")
        elif not self.config.budget_line_items.get(budget.id):
            blocking.append("Budget is empty")
        if not self._evaluation_complete(plan):
            blocking.append("Evaluation plan missing")
        for dt in checklist["missing"]:
            blocking.append("Missing required document: " + dt)

        if not eligibility.get("la_county_based"):
            blocking.append("Applicant is not based in Los Angeles County")
        if not eligibility.get("burbank_project"):
            blocking.append("Project is not completed in the City of Burbank")
        if not eligibility.get("public_benefit"):
            blocking.append("Project does not provide a required public benefit")
        if not eligibility.get("individual_21_and_2_years", True):
            blocking.append("Applicant does not meet the age/practice requirements for individual artists")
        if not eligibility.get("organization_501c3_and_2_years", True):
            blocking.append("Organization does not meet the 501(c)(3) and public programming requirements")
        if not eligibility.get("single_application_per_project"):
            blocking.append("Only one application per project will be accepted")

        ready = not blocking and all(eligibility.values())

        return {
            "application_id": app.id,
            "status": app.status,
            "sections": sections_output,
            "budget": {"balanced": budget.is_balanced, "request_amount": app.grant_request_amount},
            "evaluation_plan": {"complete": self._evaluation_complete(plan)},
            "documents": checklist,
            "eligibility": eligibility,
            "ready_to_finalize": ready,
            "blocking_issues": blocking,
        }

    def _build_tracker(self, app: Application, now: str) -> Dict[str, TrackerMilestone]:
        """Build the five-milestone tracker for a submission."""
        tracker: Dict[str, TrackerMilestone] = {}
        for key in TRACKER_KEYS:
            confirmed = app.tracker_milestones.get(key)
            if key == "application_created":
                confirmed = confirmed or app.created_at
            elif key == "finalized_submitted":
                confirmed = now
            else:
                confirmed = confirmed or now
            tracker[key] = TrackerMilestone(confirmed_at=confirmed)
        return tracker

    # ------------------------------------------------------------------
    # Agent tools
    # ------------------------------------------------------------------

    @tool
    def create_application(self, applicant_type: str, applicant: dict, project: dict, grant_request_amount: float) -> dict:
        """Create an applicant, project, and draft application in the active open cycle.

        Args:
            applicant_type: individual_artist or nonprofit_arts_organization.
            applicant: Applicant fields as a dict (legal_name, email, phone, mailing_address,
                city, plus type-specific fields such as age, years_practicing, is_501c3, years_public_programming).
            project: Project fields as a dict (title, discipline, start_date, end_date, venue,
                venue_address, public_benefit_type, target_audience, estimated_attendance).
            grant_request_amount: Grant request from the City of Burbank; must be at least $1,000 and at most $5,000.

        Returns:
            Dictionary with the created application id, cycle, status, seeded narrative sections, and references.
        """
        if self.config.cycle.status != "open":
            return {"error": "CYCLE_NOT_OPEN", "message": "The current grant cycle is not open."}
        if applicant_type not in ("individual_artist", "nonprofit_arts_organization"):
            return {"error": "INVALID_APPLICANT_TYPE", "message": "Applicant type must be individual_artist or nonprofit_arts_organization."}
        try:
            grant_request_amount = float(grant_request_amount)
        except (TypeError, ValueError):
            return {"error": "GRANT_REQUEST_OUT_OF_RANGE", "message": "Grant request must be between $1,000 and $5,000."}
        if grant_request_amount < self.config.cycle.min_grant or grant_request_amount > self.config.cycle.max_grant:
            return {"error": "GRANT_REQUEST_OUT_OF_RANGE", "message": "Grant request must be between $1,000 and $5,000."}

        title = (project.get("title") or "").strip()
        for app in self.config.applications.values():
            if app.status == "withdrawn" or app.cycle_id != self.config.cycle.id:
                continue
            existing_project = self.config.projects.get(app.project_id)
            if existing_project and (existing_project.title or "").strip() == title:
                return {"error": "DUPLICATE_PROJECT", "message": "Only one application per project will be accepted."}

        failed = self._check_eligibility(applicant_type, applicant, project)
        if failed:
            return {
                "error": "INELIGIBLE",
                "message": "Applicant does not meet eligibility requirements.",
                "failed": failed,
            }

        now = self.config.current_time
        applicant_id = f"applicant_{self.config.next_applicant_id:02d}"
        self.config.next_applicant_id += 1
        project_id = f"project_{self.config.next_project_id:02d}"
        self.config.next_project_id += 1
        application_id = f"app_{self.config.next_application_id:02d}"
        self.config.next_application_id += 1

        try:
            applicant_obj = Applicant(
                id=applicant_id,
                applicant_type=applicant_type,
                legal_name=applicant.get("legal_name", ""),
                doing_business_as=applicant.get("doing_business_as", ""),
                email=applicant.get("email", ""),
                phone=applicant.get("phone", ""),
                mailing_address=applicant.get("mailing_address", ""),
                city=applicant.get("city", ""),
                website=applicant.get("website", ""),
                tax_id=applicant.get("tax_id", ""),
                is_burbank_resident="burbank" in (applicant.get("mailing_address") or "").lower(),
                years_practicing=int(applicant.get("years_practicing") or 0),
                age=int(applicant.get("age") or 0),
                is_501c3=bool(applicant.get("is_501c3")),
                years_public_programming=int(applicant.get("years_public_programming") or 0),
                prior_city_funding=applicant.get("prior_city_funding", ""),
            )
            project_obj = Project(
                id=project_id,
                title=project.get("title", ""),
                discipline=project.get("discipline", ""),
                start_date=project.get("start_date", ""),
                end_date=project.get("end_date", ""),
                venue=project.get("venue", ""),
                venue_address=project.get("venue_address", ""),
                public_benefit_type=project.get("public_benefit_type", ""),
                target_audience=project.get("target_audience", ""),
                estimated_attendance=project.get("estimated_attendance"),
            )
        except ValidationError:
            return {
                "error": "INVALID_APPLICATION_DATA",
                "message": "Applicant or project data is missing required fields.",
            }

        application_obj = Application(
            id=application_id,
            cycle_id=self.config.cycle.id,
            applicant_id=applicant_id,
            project_id=project_id,
            status="draft",
            grant_request_amount=float(grant_request_amount),
            created_at=now,
            updated_at=now,
            tracker_milestones={"application_created": now},
        )

        sections = []
        for section_key, info in NARRATIVE_PROMPTS.items():
            is_required = section_key != "artistic_statement" or applicant_type == "individual_artist"
            section = NarrativeSection(
                id=f"section_{self.config.next_section_id:02d}",
                application_id=application_id,
                section_key=section_key,
                prompt=info["prompt"],
                content="",
                word_limit=info.get("word_limit"),
                is_required=is_required,
            )
            self.config.next_section_id += 1
            sections.append(section)
        self.config.narrative_sections[application_id] = sections

        budget_id = f"budget_{self.config.next_budget_id:02d}"
        self.config.next_budget_id += 1
        budget = Budget(id=budget_id, application_id=application_id)
        self.config.budgets[application_id] = budget
        self.config.budget_line_items[budget_id] = []

        evaluation_id = f"eval_{self.config.next_evaluation_id:02d}"
        self.config.next_evaluation_id += 1
        self.config.evaluation_plans[application_id] = EvaluationPlan(id=evaluation_id, application_id=application_id)

        self.config.applicants[applicant_id] = applicant_obj
        self.config.projects[project_id] = project_obj
        self.config.applications[application_id] = application_obj

        return {
            "application_id": application_id,
            "cycle_id": self.config.cycle.id,
            "status": "draft",
            "grant_request_amount": float(grant_request_amount),
            "applicant_id": applicant_id,
            "project_id": project_id,
            "sections": [
                {
                    "section_key": s.section_key,
                    "prompt": s.prompt,
                    "is_required": s.is_required,
                }
                for s in sections
            ],
        }

    @tool
    def set_project_details(
        self,
        application_id: str,
        title: Optional[str] = None,
        discipline: Optional[str] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        venue: Optional[str] = None,
        venue_address: Optional[str] = None,
        public_benefit_type: Optional[str] = None,
        target_audience: Optional[str] = None,
        estimated_attendance: Optional[int] = None,
    ) -> dict:
        """Update project details for an application; null parameters are ignored.

        Args:
            application_id: Target application.
            title: Project title.
            discipline: One of the allowed disciplines.
            start_date: Project start date (ISO format), must fall within the cycle project period.
            end_date: Project end date (ISO format), must fall within the cycle project period.
            venue: Venue from the official Burbank venues list.
            venue_address: Venue address.
            public_benefit_type: interactive_component, culminating_performance, exhibition, or event.
            target_audience: Target audience description.
            estimated_attendance: Optional attendance estimate.

        Returns:
            Dictionary with the updated application and project.
        """
        app = self.config.applications.get(application_id)
        if app is None:
            return {"error": "NOT_FOUND", "message": "Application not found."}
        locked = self._locked_error(app)
        if locked:
            return locked

        project = self.config.projects[app.project_id]
        updates: Dict[str, Union[str, int]] = {}
        if title is not None:
            updates["title"] = title
        if discipline is not None:
            updates["discipline"] = discipline
        if start_date is not None:
            updates["start_date"] = start_date
        if end_date is not None:
            updates["end_date"] = end_date
        if venue is not None:
            updates["venue"] = venue
        if venue_address is not None:
            updates["venue_address"] = venue_address
        if public_benefit_type is not None:
            updates["public_benefit_type"] = public_benefit_type
        if target_audience is not None:
            updates["target_audience"] = target_audience
        if estimated_attendance is not None:
            updates["estimated_attendance"] = estimated_attendance

        if start_date is not None or end_date is not None:
            try:
                period_start = _parse_date(self.config.cycle.project_period_start)
                period_end = _parse_date(self.config.cycle.project_period_end)
                if start_date is not None:
                    sd = _parse_date(str(updates.get("start_date", project.start_date)))
                    if sd < period_start or sd > period_end:
                        return {"error": "PROJECT_DATE_OUTSIDE_PERIOD", "message": "Project dates must fall within the cycle project period."}
                if end_date is not None:
                    ed = _parse_date(str(updates.get("end_date", project.end_date)))
                    if ed < period_start or ed > period_end:
                        return {"error": "PROJECT_DATE_OUTSIDE_PERIOD", "message": "Project dates must fall within the cycle project period."}
            except ValueError:
                return {"error": "PROJECT_DATE_OUTSIDE_PERIOD", "message": "Project dates must fall within the cycle project period."}

        resulting_benefit = updates.get("public_benefit_type", project.public_benefit_type)
        if not resulting_benefit:
            return {"error": "MISSING_PUBLIC_BENEFIT", "message": "A public benefit type is required."}

        for key, value in updates.items():
            setattr(project, key, value)
        app.updated_at = self.config.current_time

        return {
            "application_id": application_id,
            "project": {
                "title": project.title,
                "discipline": project.discipline,
                "start_date": project.start_date,
                "end_date": project.end_date,
                "venue": project.venue,
                "venue_address": project.venue_address,
                "public_benefit_type": project.public_benefit_type,
                "target_audience": project.target_audience,
                "estimated_attendance": project.estimated_attendance,
            },
        }

    @tool
    def get_narrative_prompt(self, section_key: str) -> dict:
        """Return the official narrative prompt text for a section.

        Args:
            section_key: One of project_description, project_narrative, artistic_statement,
                community_access_impact, project_viability, cultural_equity_inclusion.

        Returns:
            Dictionary with the prompt, required flag, and word limit.
        """
        if section_key not in NARRATIVE_PROMPTS:
            return {"error": "INVALID_SECTION", "message": "Unknown narrative section."}
        info = NARRATIVE_PROMPTS[section_key]
        return {
            "section_key": section_key,
            "prompt": info["prompt"],
            "is_required": True,
            "word_limit": info.get("word_limit"),
        }

    @tool
    def write_narrative(self, application_id: str, section_key: str, content: str) -> dict:
        """Set the content of a narrative section, enforcing posted limits.

        Args:
            application_id: Target application.
            section_key: Narrative section to write.
            content: Section answer text.

        Returns:
            Dictionary with the updated narrative section.
        """
        if section_key not in NARRATIVE_PROMPTS:
            return {"error": "INVALID_SECTION", "message": "Unknown narrative section."}
        app = self.config.applications.get(application_id)
        if app is None:
            return {"error": "NOT_FOUND", "message": "Application not found."}
        locked = self._locked_error(app)
        if locked:
            return locked
        content = content or ""

        sections = self.config.narrative_sections.get(application_id, [])
        section = next((s for s in sections if s.section_key == section_key), None)
        if section is None:
            return {"error": "NOT_FOUND", "message": "Narrative section not found."}

        if section_key == "project_description":
            sentences = [s for s in re.split(r"(?<=[.!?])\s+", content.strip()) if s.strip()]
            if len(sentences) > 2:
                return {"error": "LIMIT_EXCEEDED", "message": "This section exceeds its posted word/sentence limit."}

        section.content = content
        app.updated_at = self.config.current_time
        self._update_milestone(app, "narrative_complete")

        return {
            "section_key": section.section_key,
            "content": section.content,
            "is_required": section.is_required,
            "word_limit": section.word_limit,
        }

    @tool
    def get_budget_template(self) -> dict:
        """Return the official budget workbook and its rules.

        Returns:
            Dictionary with income/expense groups, categories, and rules.
        """
        return {
            "workbook": "City of Burbank Community Arts Grant Project Budget",
            "income": BUDGET_WORKBOOK["income"],
            "expense": BUDGET_WORKBOOK["expense"],
            "rules": {
                "grant_request_cap": 5000,
                "city_funded_ineligible_categories": list(GREYED_CATEGORIES),
                "note": "Do not enter expenses in greyed out fields - they are not eligible for City of Burbank funds.",
                "in_kind_matching_rule": "In-kind income must match in-kind expense.",
            },
        }

    @tool
    def set_budget_line(
        self,
        application_id: str,
        side: str,
        group: str,
        category: str,
        amount: float = 0.0,
        funded_by_city: float = 0.0,
        funded_by_other: float = 0.0,
        in_kind: bool = False,
        notes: str = "",
    ) -> dict:
        """Set (upsert) a budget line item and recompute budget totals.

        Args:
            application_id: Target application.
            side: income or expense.
            group: earned, contributed, personnel, or operating, depending on side.
            category: Category name from the official budget workbook.
            amount: Full income amount for income lines; for expense lines this is funded_by_city + funded_by_other.
            funded_by_city: Portion funded by the City of Burbank; must be 0 for greyed categories.
            funded_by_other: Portion funded by other sources.
            in_kind: Whether this is an in-kind line.
            notes: Optional explanation.

        Returns:
            Dictionary with the line item and updated budget totals.
        """
        app = self.config.applications.get(application_id)
        if app is None:
            return {"error": "NOT_FOUND", "message": "Application not found."}
        locked = self._locked_error(app)
        if locked:
            return locked

        if side not in BUDGET_WORKBOOK or group not in BUDGET_WORKBOOK[side] or category not in BUDGET_WORKBOOK[side][group]:
            return {"error": "INVALID_CATEGORY", "message": "Category is not in the official budget workbook."}
        try:
            amount = float(amount)
            funded_by_city = float(funded_by_city)
            funded_by_other = float(funded_by_other)
        except (TypeError, ValueError):
            return {"error": "NEGATIVE_AMOUNT", "message": "Budget amounts cannot be negative."}
        if amount < 0 or funded_by_city < 0 or funded_by_other < 0:
            return {"error": "NEGATIVE_AMOUNT", "message": "Budget amounts cannot be negative."}
        if category in GREYED_CATEGORIES and funded_by_city > 0:
            return {"error": "INELIGIBLE_CITY_FUNDING", "message": "This category is greyed out and cannot be funded by City of Burbank funds."}

        if category == "City of Burbank Grant Request" and not notes:
            notes = "Maximum request $5,000"

        budget = self.config.budgets[application_id]
        lines = self.config.budget_line_items[budget.id]
        line = next((l for l in lines if l.side == side and l.group == group and l.category == category), None)
        if side == "expense":
            amount_value = round(float(funded_by_city) + float(funded_by_other), 2)
        else:
            amount_value = float(amount)

        if line is None:
            line = BudgetLineItem(
                id=f"line_{self.config.next_line_item_id:02d}",
                budget_id=budget.id,
                side=side,
                group=group,
                category=category,
                amount=amount_value,
                funded_by_city=float(funded_by_city),
                funded_by_other=float(funded_by_other),
                in_kind=bool(in_kind),
                notes=notes or "",
            )
            self.config.next_line_item_id += 1
            lines.append(line)
        else:
            line.amount = amount_value
            line.funded_by_city = float(funded_by_city)
            line.funded_by_other = float(funded_by_other)
            line.in_kind = bool(in_kind)
            line.notes = notes or ""

        self._recompute_budget(budget)
        app.updated_at = self.config.current_time
        self._update_milestone(app, "budget_balanced")

        return {
            "line_item": self._line_output(line),
            "budget": {
                "grand_total_income": budget.grand_total_income,
                "grand_total_expenses": budget.grand_total_expenses,
                "is_balanced": budget.is_balanced,
            },
        }

    @tool
    def remove_budget_line(self, application_id: str, line_item_id: str) -> dict:
        """Remove a budget line item and recompute budget totals.

        Args:
            application_id: Target application.
            line_item_id: Budget line item to remove.

        Returns:
            Dictionary with the removed line id and updated totals.
        """
        app = self.config.applications.get(application_id)
        if app is None:
            return {"error": "NOT_FOUND", "message": "Application not found."}
        locked = self._locked_error(app)
        if locked:
            return locked

        budget = self.config.budgets[application_id]
        lines = self.config.budget_line_items[budget.id]
        line = next((l for l in lines if l.id == line_item_id), None)
        if line is None:
            return {"error": "NOT_FOUND", "message": "Budget line item not found."}

        lines.remove(line)
        self._recompute_budget(budget)
        app.updated_at = self.config.current_time

        return {
            "application_id": application_id,
            "removed_line_item_id": line_item_id,
            "grand_total_income": budget.grand_total_income,
            "grand_total_expenses": budget.grand_total_expenses,
            "is_balanced": budget.is_balanced,
        }

    @tool
    def validate_budget(self, application_id: str) -> dict:
        """Validate the budget for an application.

        Args:
            application_id: Target application.

        Returns:
            Dictionary with subtotals, flags, and line items.
        """
        app = self.config.applications.get(application_id)
        if app is None:
            return {"error": "NOT_FOUND", "message": "Application not found."}

        budget = self.config.budgets[application_id]
        lines = self.config.budget_line_items[budget.id]

        in_kind_income = sum(l.amount for l in lines if l.side == "income" and l.in_kind)
        in_kind_expense = sum(l.amount for l in lines if l.side == "expense" and l.in_kind)
        in_kind_matched = abs(in_kind_income - in_kind_expense) < 0.005
        request_within_range = self.config.cycle.min_grant <= app.grant_request_amount <= self.config.cycle.max_grant
        ineligible = [l.category for l in lines if l.side == "expense" and l.category in GREYED_CATEGORIES and l.funded_by_city > 0]

        return {
            "application_id": application_id,
            "earned_subtotal": budget.earned_subtotal,
            "contributed_subtotal": budget.contributed_subtotal,
            "grand_total_income": budget.grand_total_income,
            "personnel_subtotal": budget.personnel_subtotal,
            "operating_subtotal": budget.operating_subtotal,
            "grand_total_expenses": budget.grand_total_expenses,
            "flags": {
                "balanced": budget.is_balanced,
                "request_within_range": request_within_range,
                "in_kind_matched": in_kind_matched,
                "city_funded_ineligible_categories": ineligible,
                "warnings": ["Applicants are encouraged to present matching funds equal to or greater than the request."],
            },
            "lines": [self._budget_line_summary(l) for l in lines],
        }

    @tool
    def get_evaluation_plan_template(self) -> dict:
        """Return the evaluation-plan template tied to the Project Viability criterion.

        Returns:
            Dictionary with the template, criterion, prompt, and fields.
        """
        return {
            "template": "Evaluation Plan",
            "criterion": "Project Viability/Managerial and Fiscal Competence",
            "prompt": "The applicant submits a thorough application with realistic project budget, timeline, goals, and evaluation plan.",
            "fields": [
                {"name": "goals", "label": "Goals", "required": True},
                {"name": "outcomes", "label": "Outcomes", "required": True},
                {"name": "metrics", "label": "Metrics", "required": True},
                {"name": "evaluation_method", "label": "Evaluation Method", "required": True},
                {"name": "evaluation_timeline", "label": "Evaluation Timeline", "required": True},
            ],
        }

    @tool
    def write_evaluation_plan(
        self,
        application_id: str,
        goals: str,
        outcomes: str,
        metrics: str,
        evaluation_method: str,
        evaluation_timeline: str,
    ) -> dict:
        """Save the evaluation plan for an application.

        Args:
            application_id: Target application.
            goals: Project goals.
            outcomes: Measurable outcomes.
            metrics: How success is measured.
            evaluation_method: Surveys, counts, documentation, etc.
            evaluation_timeline: When evidence is collected.

        Returns:
            Dictionary with the saved evaluation plan and completion flag.
        """
        app = self.config.applications.get(application_id)
        if app is None:
            return {"error": "NOT_FOUND", "message": "Application not found."}
        locked = self._locked_error(app)
        if locked:
            return locked

        plan = self.config.evaluation_plans[application_id]
        plan.goals = goals or ""
        plan.outcomes = outcomes or ""
        plan.metrics = metrics or ""
        plan.evaluation_method = evaluation_method or ""
        plan.evaluation_timeline = evaluation_timeline or ""
        app.updated_at = self.config.current_time

        return {
            "application_id": application_id,
            "evaluation_plan": {
                "goals": plan.goals,
                "outcomes": plan.outcomes,
                "metrics": plan.metrics,
                "evaluation_method": plan.evaluation_method,
                "evaluation_timeline": plan.evaluation_timeline,
            },
            "complete": self._evaluation_complete(plan),
        }

    @tool
    def upload_document(self, application_id: str, document_type: str, file_name: str, notes: str = "") -> dict:
        """Upload a supporting document for an application.

        Args:
            application_id: Target application.
            document_type: Checklist document type for the applicant.
            file_name: Name of the uploaded file.
            notes: Optional upload notes.

        Returns:
            Dictionary with the new supporting document.
        """
        app = self.config.applications.get(application_id)
        if app is None:
            return {"error": "NOT_FOUND", "message": "Application not found."}
        locked = self._locked_error(app)
        if locked:
            return locked

        checklist = self._document_checklist(app)
        valid_types = [dt for dt, _req in checklist]
        if document_type not in valid_types:
            return {"error": "INVALID_DOCUMENT_TYPE_FOR_APPLICANT", "message": "Document type is not on this applicant's checklist."}

        if document_type in SUPPORT_MATERIAL_TYPES:
            docs = self.config.supporting_documents.get(application_id, [])
            support_count = sum(1 for d in docs if d.document_type in SUPPORT_MATERIAL_TYPES)
            if support_count >= 2:
                return {"error": "SUPPORT_MATERIAL_LIMIT", "message": "Support Materials are optional – max 2."}

        is_required = dict(checklist).get(document_type, False)
        doc_id = f"doc_{self.config.next_document_id:02d}"
        self.config.next_document_id += 1
        ext = Path(file_name).suffix
        file_url = f"https://uploads.burbank.gov/{application_id}/{document_type}{ext}"

        doc = SupportingDocument(
            id=doc_id,
            application_id=application_id,
            document_type=document_type,
            file_name=file_name,
            file_url=file_url,
            notes=notes or "",
            uploaded_at=self.config.current_time,
            is_required=is_required,
        )
        self.config.supporting_documents.setdefault(application_id, []).append(doc)
        app.updated_at = self.config.current_time
        self._update_milestone(app, "documents_uploaded")

        return {
            "supporting_document": {
                "id": doc_id,
                "application_id": application_id,
                "document_type": document_type,
                "file_name": file_name,
                "file_url": file_url,
                "uploaded_at": self.config.current_time,
                "is_required": is_required,
            }
        }

    @tool
    def remove_document(self, application_id: str, document_id: str) -> dict:
        """Remove a supporting document upload.

        Args:
            application_id: Target application.
            document_id: Supporting document to remove.

        Returns:
            Dictionary with the removed document id and updated checklist.
        """
        app = self.config.applications.get(application_id)
        if app is None:
            return {"error": "NOT_FOUND", "message": "Application not found."}
        locked = self._locked_error(app)
        if locked:
            return locked

        docs = self.config.supporting_documents.get(application_id, [])
        doc = next((d for d in docs if d.id == document_id), None)
        if doc is None:
            return {"error": "NOT_FOUND", "message": "Document not found."}

        docs.remove(doc)
        app.updated_at = self.config.current_time

        return {
            "application_id": application_id,
            "removed_document_id": document_id,
            "checklist": self._document_checklist_summary(app),
        }

    @tool
    def get_document_checklist(self, application_id: str) -> dict:
        """Return the applicant type's document checklist with uploaded/missing status.

        Args:
            application_id: Target application.

        Returns:
            Dictionary with the full checklist, uploaded, and missing lists.
        """
        app = self.config.applications.get(application_id)
        if app is None:
            return {"error": "NOT_FOUND", "message": "Application not found."}
        return self._document_checklist_output(app)

    @tool
    def get_completeness_report(self, application_id: str) -> dict:
        """Return a completeness report for an application.

        Args:
            application_id: Target application.

        Returns:
            Dictionary with per-section statuses, eligibility flags, ready_to_finalize, and blocking issues.
        """
        app = self.config.applications.get(application_id)
        if app is None:
            return {"error": "NOT_FOUND", "message": "Application not found."}
        return self._build_report(app)

    @tool
    def finalize_application(self, application_id: str) -> dict:
        """Finalize and submit a complete application before the deadline.

        Args:
            application_id: Target application.

        Returns:
            Dictionary with the confirmation id, submission time, deadline, and tracker milestones.
        """
        app = self.config.applications.get(application_id)
        if app is None:
            return {"error": "NOT_FOUND", "message": "Application not found."}
        if app.status == "submitted":
            return {"error": "ALREADY_SUBMITTED", "message": "This application has already been submitted."}
        if app.status == "withdrawn":
            return {"error": "WITHDRAWN", "message": "This application has been withdrawn and cannot be submitted."}
        if self._past_deadline():
            return {"error": "PAST_DEADLINE", "message": "Applications are due no later than 5pm PST. The December 12 deadline has passed; no late submittals are accepted."}

        budget = self.config.budgets[application_id]
        if not budget.is_balanced:
            return {"error": "BUDGET_UNBALANCED", "message": "Grand total income must equal grand total expenses."}

        report = self._build_report(app)
        if not report["ready_to_finalize"]:
            return {
                "error": "INCOMPLETE_APPLICATION",
                "message": "The application is not ready to finalize.",
                "blocking_issues": report["blocking_issues"],
            }

        now = self.config.current_time
        confirmation_number = self.config.next_confirmation_number
        self.config.next_confirmation_number += 1
        year = self.config.cycle.id.split("-")[1]
        confirmation_id = f"CAG-{year}-{confirmation_number:06d}"

        app.status = "submitted"
        app.finalized_at = now
        app.submitted_at = now
        app.confirmation_id = confirmation_id
        app.updated_at = now

        tracker = self._build_tracker(app, now)
        submission_id = f"submission_{self.config.next_submission_id:02d}"
        self.config.next_submission_id += 1
        submission = Submission(
            id=submission_id,
            application_id=application_id,
            confirmation_id=confirmation_id,
            submitted_at=now,
            deadline_met=self._is_on_or_before_deadline(now),
            method="online_form",
            tracker=tracker,
        )
        self.config.submissions[application_id] = submission

        return {
            "application_id": application_id,
            "status": "submitted",
            "confirmation_id": confirmation_id,
            "submitted_at": now,
            "deadline": self.config.cycle.deadline,
            "deadline_met": submission.deadline_met,
            "method": "online_form",
            "tracker": {k: {"confirmed_at": v.confirmed_at} for k, v in tracker.items()},
        }

    @tool
    def get_deadline_status(self) -> dict:
        """Return the current deadline status and countdown.

        Returns:
            Dictionary with now, deadline, days/hours remaining, cycle status, and next milestones.
        """
        now_dt = _parse_dt(self.config.current_time)
        deadline_dt = _parse_dt(self.config.cycle.deadline)
        total_seconds = max(0, (deadline_dt - now_dt).total_seconds())
        hours = int(total_seconds // 3600)
        days = int(hours // 24)

        today = now_dt.date()
        milestones = []
        for mk in TIMELINE_ORDER:
            m = self.config.timeline_milestones[mk]
            try:
                mdate = _parse_date(m.date)
            except ValueError:
                continue
            if mdate >= today:
                milestones.append({"milestone": m.label, "date": m.date})

        cycle_status = "closed" if now_dt > deadline_dt else self.config.cycle.status

        return {
            "cycle_id": self.config.cycle.id,
            "cycle_status": cycle_status,
            "now": self.config.current_time,
            "deadline": self.config.cycle.deadline,
            "days_remaining": days,
            "hours_remaining": hours,
            "next_milestones": milestones,
            "commission_note": "Reviewed by the Burbank Cultural Arts Commission and Parks and Recreation staff; panel review follows the deadline.",
        }

    @tool
    def get_confirmation(self, application_id: str) -> dict:
        """Return the confirmation record for a submitted application.

        Args:
            application_id: Target application.

        Returns:
            Dictionary with the confirmation details and tracker milestone statuses.
        """
        app = self.config.applications.get(application_id)
        if app is None:
            return {"error": "NOT_FOUND", "message": "Application not found."}
        submission = self.config.submissions.get(application_id)
        if submission is None:
            return {"error": "NOT_SUBMITTED", "message": "This application has not been submitted."}

        tracker = {}
        for key in TRACKER_KEYS:
            if key in submission.tracker:
                tracker[key] = {"confirmed_at": submission.tracker[key].confirmed_at}

        return {
            "application_id": application_id,
            "status": app.status,
            "confirmation_id": submission.confirmation_id,
            "submitted_at": submission.submitted_at,
            "deadline": self.config.cycle.deadline,
            "deadline_met": submission.deadline_met,
            "method": submission.method,
            "tracker": tracker,
        }

    @tool
    def withdraw_application(self, application_id: str) -> dict:
        """Withdraw an application before the deadline, voiding any confirmation.

        Args:
            application_id: Target application.

        Returns:
            Dictionary with the updated status and confirmation_voided flag.
        """
        app = self.config.applications.get(application_id)
        if app is None:
            return {"error": "NOT_FOUND", "message": "Application not found."}
        if self._past_deadline():
            return {"error": "PAST_DEADLINE", "message": "Applications are due no later than 5pm PST. The December 12 deadline has passed; no late submittals are accepted."}
        if app.status == "withdrawn":
            return {"error": "ALREADY_WITHDRAWN", "message": "This application has already been withdrawn."}

        had_confirmation = bool(app.confirmation_id)
        app.status = "withdrawn"
        app.confirmation_id = None
        app.updated_at = self.config.current_time
        if had_confirmation and application_id in self.config.submissions:
            del self.config.submissions[application_id]

        return {
            "application_id": application_id,
            "status": "withdrawn",
            "confirmation_voided": had_confirmation,
        }


TOOL_CLASS = BurbankCommunityArtsGrantWorkspace
