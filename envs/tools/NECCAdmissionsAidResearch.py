import re
import textwrap
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Error types
# ---------------------------------------------------------------------------
class UnknownPageError(Exception):
    """Raised when navigating to a URL outside the closed site map."""


class NoPageOpenError(Exception):
    """Raised when a browser tool is used before any page is opened."""


class LinkNotFoundError(Exception):
    """Raised when follow_link cannot find the requested anchor text."""


class HistoryEmptyError(Exception):
    """Raised when go_back is called with an empty history."""


class UnknownDocumentError(Exception):
    """Raised when open_document receives an unknown doc_id."""


class UnknownProgramError(Exception):
    """Raised when compare_programs receives an unknown program id."""


class TooManyProgramsError(Exception):
    """Raised when compare_programs receives an invalid number of ids."""


class UnknownNumberError(Exception):
    """Raised when call_phone receives an unlisted number."""


class TextNotSupportedError(Exception):
    """Raised when send_text is used with a line that does not support text."""


class NoFormOpenError(Exception):
    """Raised when a form tool is used before any application is opened."""


class UnknownFieldError(Exception):
    """Raised when fill_form_field receives an unknown field."""


class InvalidValueError(Exception):
    """Raised when fill_form_field receives a malformed value."""


class MissingFieldsError(Exception):
    """Raised when submit_application finds required fields empty."""


class WindowClosedError(Exception):
    """Raised when the scholarship submission window is closed."""


class EligibilityError(Exception):
    """Raised when scholarship eligibility requirements are not met."""


class UnknownScopeError(Exception):
    """Raised when get_deadlines receives an unknown scope."""


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------
class Link(BaseModel):
    """A single anchor on a reproduced page."""
    label: str = Field(..., description="Anchor text.")
    url: str = Field(..., description="Target URL.")


class Page(BaseModel):
    """A reproduced web page in the closed site map."""
    url: str = Field(..., description="Canonical URL of the page, unique in the site map.")
    title: str = Field(..., description="Page h1 heading.")
    content: str = Field(..., description="Verbatim markdown body of the reproduced page.")
    links: List[Link] = Field(default_factory=list, description="Anchor labels and URLs on the page; source for list_links and follow_link.")
    kind: Literal["program", "admissions", "costs_aid", "federal_aid", "forms", "catalog"] = Field(
        ..., description="Tool routing bucket for the page."
    )


class Course(BaseModel):
    """A course named in a program's curriculum."""
    title: str = Field(..., description="Course name.")
    program_id: str = Field(..., description="Slug of the owning Program.")
    notes: Optional[str] = Field(default=None, description="Context or source note.")


class DealerPartner(BaseModel):
    """An advisory-committee member (dealer/employer) listed on a program page."""
    name: str = Field(..., description="Member name.")
    organization: str = Field(..., description="Employer or dealership.")
    program_id: str = Field(..., description="Slug of the program whose advisory committee lists this member.")


class Program(BaseModel):
    """A Northeast Community College program of study."""
    id: str = Field(..., description="Stable program slug.")
    name: str = Field(..., description="Display name.")
    degree_type: Literal["AAS", "Apprenticeship"] = Field(..., description="AAS or Apprenticeship.")
    concentration: Optional[Literal["Agriculture", "Truck"]] = Field(default=None, description="Diesel concentration; null otherwise.")
    duration_years: float = Field(..., ge=0, description="Program length in years.")
    credit_hours: Optional[str] = Field(default=None, description="Credit total or range as printed; null for the apprenticeship.")
    classroom_hours: Optional[int] = Field(default=None, ge=0, description="Classroom instruction hours.")
    delivery_mode: str = Field(..., description="Verbatim delivery description.")
    lab_hours: Optional[str] = Field(default=None, description="Lab-hours note.")
    internship_hours: Optional[str] = Field(default=None, description="Internship note.")
    description: str = Field(..., description="Verbatim program blurb from the page.")
    courses: List[Course] = Field(default_factory=list, description="Courses named on the program page.")
    dealer_partners: List[DealerPartner] = Field(default_factory=list, description="Advisory-committee members.")
    program_guide_url: Optional[str] = Field(default=None, description="URL of the program-guide PDF; null if none.")
    related_programs: List[str] = Field(default_factory=list, description="Related-program links displayed on the page.")
    transfer_notes: Optional[str] = Field(default=None, description="Transfer agreement notes.")
    admission_notes: Optional[str] = Field(default=None, description="Admission caveat from the page.")
    tools_cost_estimate: Optional[str] = Field(default=None, description="Estimated tool cost; mirrors the Tools and Supplies requirement.")


class CostOfAttendance(BaseModel):
    """Tuition, fees, and the financial-aid cost-of-attendance budget."""
    academic_year: str = Field(..., description="Award year, e.g., 2026-2027.")
    residency: Literal["Nebraska Resident", "Border State Resident", "Non-Resident"] = Field(..., description="Residency bucket.")
    tuition_per_credit_hour: float = Field(..., ge=0, description="Tuition rate per credit hour.")
    fees_per_credit_hour: float = Field(..., ge=0, description="Fees rate per credit hour.")
    annual_tuition: float = Field(..., ge=0, description="Tuition for a 30-credit-hour basis.")
    annual_fees: float = Field(..., ge=0, description="Fees for a 30-credit-hour basis.")
    books: float = Field(..., ge=0, description="Estimated books cost.")
    housing_and_food: float = Field(..., ge=0, description="On-campus housing and food estimate.")
    travel: float = Field(..., ge=0, description="Travel cost estimate.")
    miscellaneous: float = Field(..., ge=0, description="Miscellaneous cost estimate.")
    loan_fees: float = Field(..., ge=0, description="Loan fees estimate if applicable.")
    total: float = Field(..., ge=0, description="Total cost-of-attendance budget.")


class Vendor(BaseModel):
    """An authorized tool vendor printed on the Tools and Supplies page."""
    name: str = Field(..., description="Vendor name.")
    contact: str = Field(..., description="Printed contact, e.g., phone/email.")
    programs: List[str] = Field(default_factory=list, description="Program areas served.")


class ToolRequirement(BaseModel):
    """Program tool/supply requirements from the Tools and Supplies page."""
    program_id: str = Field(..., description="Program area key from the tools page.")
    estimated_cost: str = Field(..., description="Estimated cost as printed.")
    required_first_day: bool = Field(default=False, description="True when tools are required on the first day of classes.")
    delivery_instruction: str = Field(..., description="Printed delivery instruction.")
    vendors: List[Vendor] = Field(default_factory=list, description="Authorized tool vendors for the program.")


class Contact(BaseModel):
    """A real campus phone/email line whose scripted call text is returned by phone tools."""
    department: str = Field(..., description="Department name.")
    phone: str = Field(..., description="Phone line as printed.")
    text_supported: bool = Field(default=False, description="True only for the Admissions/Enrollment line.")
    email: Optional[str] = Field(default=None, description="Department email; null if not printed.")
    purpose: str = Field(..., description="Page-grounded purpose of the phone line.")


class Scholarship(BaseModel):
    """The Nebraska Career Scholarship rules, dates, approved programs, and maintenance requirements."""
    name: str = Field(..., description="Scholarship name.")
    award_amount: str = Field(..., description="Award amount as printed.")
    renewable: str = Field(..., description="Renewal terms.")
    academic_year: str = Field(..., description="Award year.")
    application_open: str = Field(..., description="Window open date, YYYY-MM-DD.")
    priority_date: str = Field(..., description="Priority date, YYYY-MM-DD.")
    final_deadline: str = Field(..., description="Final deadline, YYYY-MM-DD.")
    eligibility: List[str] = Field(default_factory=list, description="Eligibility conditions.")
    approved_programs: List[str] = Field(default_factory=list, description="Approved program list of study areas.")
    covered_expenses: List[str] = Field(default_factory=list, description="Qualifying expenses.")
    maintenance_rules: List[str] = Field(default_factory=list, description="Renewal/ongoing eligibility rules.")
    contact: Optional[Contact] = Field(default=None, description="Financial Aid Office Contact record.")


class Deadline(BaseModel):
    """A dated application or enrollment milestone."""
    label: str = Field(..., description="Human-readable deadline label.")
    date: str = Field(..., description="Date in YYYY-MM-DD form; recurring milestones use the printed month and day.")
    scope: Literal["scholarship", "admissions", "fafsa", "registration"] = Field(..., description="Filter bucket.")
    notes: Optional[str] = Field(default=None, description="Optional supporting text.")


class Application(BaseModel):
    """An in-progress or submitted admission/scholarship application."""
    id: str = Field(..., description="Generated application ID.")
    type: Literal["admission", "scholarship"] = Field(..., description="Application type.")
    status: Literal["draft", "submitted", "under_review", "accepted", "rejected"] = Field(
        default="draft", description="Application lifecycle status."
    )
    program_id: Optional[str] = Field(default=None, description="Chosen Program slug (admission) or approved program name (scholarship).")
    fields: Dict[str, str] = Field(default_factory=dict, description="Entered form values keyed by field name.")
    submitted_at: Optional[str] = Field(default=None, description="ISO 8601 datetime of submission; null while draft.")


class MainModel(BaseModel):
    """Top-level scenario model holding the complete NECC research and application state."""
    current_time: str = Field(default="2025-10-15T09:12:00-05:00", description="Current time as an ISO-8601 string.")
    pages: Dict[str, Page] = Field(default_factory=dict, description="Reproduced pages keyed by URL.")
    programs: Dict[str, Program] = Field(default_factory=dict, description="Programs keyed by slug.")
    cost_of_attendance: List[CostOfAttendance] = Field(default_factory=list, description="Tuition and COA budgets.")
    tool_requirements: Dict[str, ToolRequirement] = Field(default_factory=dict, description="Tool requirements keyed by program area.")
    scholarship: Optional[Scholarship] = Field(default=None, description="Nebraska Career Scholarship record.")
    deadlines: List[Deadline] = Field(default_factory=list, description="Application/enrollment milestones.")
    contacts: List[Contact] = Field(default_factory=list, description="Campus phone/email lines.")
    applications: Dict[str, Application] = Field(default_factory=dict, description="Applications keyed by application id.")
    current_page_url: Optional[str] = Field(default=None, description="URL of the current page in the browser.")
    history: List[str] = Field(default_factory=list, description="Stack of previous page URLs.")
    current_application_id: Optional[str] = Field(default=None, description="ID of the currently open application form.")
    application_counter: int = Field(default=0, ge=0, description="Counter for deterministic application IDs.")


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
ADMISSION_APP_URL = "https://northeast.elluciancrmrecruit.com/Apply/Account/Create"
MY_NORTHEAST_URL = "https://my.northeast.edu/"

PROGRAM_IDS = [
    "diesel-technology-agriculture",
    "diesel-technology-truck",
    "mechanized-agriculture",
    "ag-diesel-apprenticeship",
]

PROGRAM_NAME_TO_ID = {
    "Diesel Technology: Agriculture AAS": "diesel-technology-agriculture",
    "Diesel Technology: Truck AAS": "diesel-technology-truck",
    "Mechanized Agriculture AAS": "mechanized-agriculture",
    "Ag Diesel Apprenticeship": "ag-diesel-apprenticeship",
}

ADMISSION_FIELDS = [
    "First name",
    "Last name",
    "Email",
    "Phone",
    "Date of birth",
    "Social Security number",
    "High school / GED",
    "Program of study",
]

SCHOLARSHIP_FIELDS = [
    "Name",
    "NECC student ID",
    "Nebraska residency confirmation",
    "First-time/Transfer status",
    "Approved program of study",
    "Email",
]

DOCUMENTS = {
    "diesel-ag-aas": {
        "url": "https://northeast.edu/_documents/programs/diesel-agriculture-aas.pdf",
        "title": "Diesel Technology: Agriculture, AAS",
        "content": (
            "Diesel Technology: Agriculture, Associate of Applied Science (AAS). "
            "Students will learn to repair and test diesel fuel systems, engines, hydraulic systems, electronic control "
            "systems, power trains, brakes, electrical systems. Program length: 2 years. Credit total: 71.5 credits. "
            "Over 1,000 hours of lab-based training and a 360-hour summer internship. Transfer up to 66 credits to "
            "Wayne State College. Courses include Ag Electrical Systems, Hydraulics, Truck Engines and Fuel Systems, and more."
        ),
    },
    "diesel-truck-aas": {
        "url": "https://northeast.edu/_documents/programs/diesel-truck-aas.pdf",
        "title": "Diesel Technology: Truck, AAS",
        "content": (
            "Diesel Technology: Truck, Associate of Applied Science (AAS). "
            "Students will learn to repair and test diesel fuel systems, engines, hydraulic systems, electronic control "
            "systems, power trains, brakes, electrical systems. Program length: 2 years. Credit total: 73.5 credits. "
            "Over 1,000 hours of lab-based training and a 360-hour summer internship. Transfer up to 66 credits to "
            "Wayne State College. Courses include Ag Electrical Systems, Hydraulics, Truck Engines and Fuel Systems, and more."
        ),
    },
    "agriculture-mechanized-aas": {
        "url": "https://northeast.edu/_documents/programs/mechanized-agriculture-aas.pdf",
        "title": "Mechanized Agriculture, AAS",
        "content": (
            "Mechanized Agriculture, Associate of Applied Science (AAS). Program length: 2 years. Credit total: 67-68 "
            "credits. In person. The program includes an internship component and participation in NACTA competition. "
            "Courses include Farm Welding, Farm Electricity and Wiring, Irrigation and Equipment, and more."
        ),
    },
    "diesel-tool-list": {
        "url": "https://northeast.edu/_documents/degrees-and-programs/tools/diesel-tool-list.pdf",
        "title": "Diesel Tool List",
        "content": (
            "Diesel Technology Tool List. Estimated Cost: $8,000 - $11,500. Tools Required First Day of Classes. "
            "Request tool vendor to deliver tools to Northeast Community College by August 17, 2026, first day of "
            "classes. Authorized vendors: CORNWELL TOOLS, MAC TOOLS, NAPA AUTO & TRUCK PARTS, SNAP-ON TOOLS."
        ),
    },
    "automotive-aas-tool-list": {
        "url": "https://northeast.edu/_documents/degrees-and-programs/tools/automotive-aas-tool-list.pdf",
        "title": "Automotive AAS Tool List",
        "content": (
            "Automotive Technology AAS Tool List. Estimated Cost: $4,000 - $10,000. Tools Required First Day of "
            "Classes. Request tool vendor to deliver tools to Northeast Community College by August 17, 2026, first "
            "day of classes. Authorized vendors: CORNWELL TOOLS, MAC TOOLS, NAPA AUTO & TRUCK PARTS, SNAP-ON TOOLS."
        ),
    },
    "financial-aid-checklist": {
        "url": "https://studentaid.gov/articles/things-you-need-for-fafsa/",
        "title": "FAFSA® Checklist: What Students Need",
        "content": (
            "FAFSA Checklist: What Students Need. You will need your StudentAid.gov account, your contributor "
            "information, your federal income tax return (accessible online), records of your child support received, "
            "records of your assets, and a list of schools you are interested in attending. If you or your contributors "
            "do not provide consent and approval to have federal tax information transferred into the FAFSA form, you "
            "will not be eligible for federal student aid. You can list up to 20 schools on the online FAFSA form."
        ),
    },
}

DOCUMENT_URL_TO_ID = {doc["url"]: doc_id for doc_id, doc in DOCUMENTS.items()}


# ---------------------------------------------------------------------------
# Seed data builders
# ---------------------------------------------------------------------------
def _doc(text: str) -> str:
    """Dedent a triple-quoted content block and strip surrounding newlines."""
    return textwrap.dedent(text).strip("\n")


def _link(label: str, url: str) -> dict:
    return {"label": label, "url": url}


def _page(url: str, title: str, kind: str, content: str, links: List[dict]) -> dict:
    return {"url": url, "title": title, "kind": kind, "content": content, "links": links}


def _build_pages() -> Dict[str, dict]:
    pages = {}

    pages["https://northeast.edu/degrees-and-programs/diesel-technology"] = _page(
        "https://northeast.edu/degrees-and-programs/diesel-technology",
        "Diesel Technology",
        "program",
        _doc("""
            # Diesel Technology

            Northeast Community College's Diesel Technology Associate of Applied Science Degree program offers students two in-demand concentration options—Agriculture and Truck—both designed to provide the hands-on training and technical knowledge needed to succeed in today's diesel service industry.

            Whether you choose to focus on agricultural equipment or diesel-powered trucks, you'll receive over 1,000 hours of lab-based training, working directly with the engines, systems, and tools used in the field. The program blends classroom instruction with practical experience, covering diesel engines, fuel systems, electrical components, power trains, hydraulics, air conditioning systems, and more.

            Each concentration includes a 360-hour summer internship, giving students the opportunity to apply what they've learned in real-world settings. Courses in finance, safety, welding, communication, and computers ensure you graduate with a well-rounded skill set.

            ## Program Details
            2 years (Ag Concentration: 71.5 credits, Truck Concentration: 73.5 credits)
            Classes Monday-Thursday, In person
            Enrollment in this program is limited and based on the date of completed requirements for acceptance into this program. Complete your application for admission.

            ## Courses
            Ag Electrical Systems
            Hydraulics
            Truck Engines and Fuel Systems

            ## Program Guides
            [Diesel Technology: Agriculture, Associate of Applied Science (AAS)](https://northeast.edu/_documents/programs/diesel-agriculture-aas.pdf)
            [Diesel Technology: Truck, Associate of Applied Science (AAS)](https://northeast.edu/_documents/programs/diesel-truck-aas.pdf)

            ## Transfer
            Transfer up to 66 credits to Wayne State College for a bachelor's degree in Technology.

            ## Diesel Technology Advisory Committee
            Nick Weber, Cornhusker International Trucks
            Gary Donnar, Cummins Central Power, LLC
            Chad Dorcey, Titan Machinery
            Bill Fehringer, Green Line Inc.
            Bryce Dennis, Manzer Equipment Inc.
            Jason Cook, Dinkel Implement Co.
            Dale Kavan, Norfolk Truck Center
            Dennis Zimmerer, Peterbilt
            Jim Eskens, Ziegler Cat
            Eddie Myrick, RDO
            Bill McKay, RDO
            Nick Folkers, Folkers Brothers Garage
            James Wordekemper, Affiliated Carriers, Inc.

            ## Related Programs
            [Automotive Technology, AAS, Diploma](https://northeast.edu/degrees-and-programs/automotive-technology)
            [Welding Diploma, Certificate](https://northeast.edu/degrees-and-programs/welding)
            [Truck Driver Training](https://northeast.edu/degrees-and-programs/truck-driver-training)

            ## More Information
            [Costs & Aid](https://northeast.edu/costs-aid/tuition/)
            [Program Faculty](https://northeast.edu/degrees-and-programs/diesel-technology/faculty)
            [Schedule a Campus Visit](https://northeast.edu/admissions/visit)
            [Start Your Application](https://northeast.elluciancrmrecruit.com/Apply/Account/Create)
        """),
        [
            _link("Diesel Technology: Agriculture, Associate of Applied Science (AAS)", "https://northeast.edu/_documents/programs/diesel-agriculture-aas.pdf"),
            _link("Diesel Technology: Truck, Associate of Applied Science (AAS)", "https://northeast.edu/_documents/programs/diesel-truck-aas.pdf"),
            _link("Automotive Technology, AAS, Diploma", "https://northeast.edu/degrees-and-programs/automotive-technology"),
            _link("Welding Diploma, Certificate", "https://northeast.edu/degrees-and-programs/welding"),
            _link("Truck Driver Training", "https://northeast.edu/degrees-and-programs/truck-driver-training"),
            _link("Costs & Aid", "https://northeast.edu/costs-aid/tuition/"),
            _link("Program Faculty", "https://northeast.edu/degrees-and-programs/diesel-technology/faculty"),
            _link("Schedule a Campus Visit", "https://northeast.edu/admissions/visit"),
            _link("Start Your Application", "https://northeast.elluciancrmrecruit.com/Apply/Account/Create"),
        ],
    )

    pages["https://northeast.edu/degrees-and-programs/mechanized-agriculture"] = _page(
        "https://northeast.edu/degrees-and-programs/mechanized-agriculture",
        "Mechanized Agriculture",
        "program",
        _doc("""
            # Mechanized Agriculture

            Northeast Community College's Mechanized Agriculture Associate of Applied Science Degree program prepares students for careers in agricultural equipment, precision agriculture, and farm operations. Students complete 67-68 credit hours over two years of in-person study.

            The program blends classroom instruction with hands-on lab work and includes an internship component. Students may also participate in NACTA competition.

            ## Program Details
            2 years (67-68 credits)
            In person
            The application for admission at Northeast is free.

            ## Courses
            Farm Welding
            Farm Electricity and Wiring
            Irrigation and Equipment

            ## Program Guide
            [Mechanized Agriculture, Associate of Applied Science (AAS)](https://northeast.edu/_documents/programs/mechanized-agriculture-aas.pdf)

            ## Mechanized Agriculture Advisory Committee
            Brandon Christiansen, BC Farms
            Ron Coufal, Beef Feedlot Owner/Farm Operator
            Brian Coufal, Beef Feedlot Owner/Farm Operator
            Ivan Lentsch, Precision Planting
            Aaron Sauser, Lindsay Corporation
            Jim Miller, Jim Miller Farm
            Dennis Smydra, AKRS
            Kathy Neidig, Neidig Farms Cattle Company
            Van Neidig, Neidig Farms Cattle Company
            David Brunsing, Midwest Bank
            Kyle Schmit, Manzer Equipment
            Dakota Buss, Hefty Seed
            Conner Buss, Farming
            Jason Kvols, Farm Bureau
            Logan McKeon, Wolken Seed
            Philip Swantek, Hoegemeyer Seed
            Cassie Heithold, Helena
            Chance Lambrecht, CVA
            Rob Thomas, Farmer's Pride

            ## Related Programs
            [Diesel Technology: Agriculture, AAS](https://northeast.edu/degrees-and-programs/diesel-technology)
            [Diesel Technology: Truck, AAS](https://northeast.edu/degrees-and-programs/diesel-technology)
            [Ag Diesel Apprenticeship](https://northeast.edu/degrees-and-programs/ag-diesel-apprenticeship)

            [Start Your Application](https://northeast.elluciancrmrecruit.com/Apply/Account/Create)
        """),
        [
            _link("Mechanized Agriculture, Associate of Applied Science (AAS)", "https://northeast.edu/_documents/programs/mechanized-agriculture-aas.pdf"),
            _link("Diesel Technology: Agriculture, AAS", "https://northeast.edu/degrees-and-programs/diesel-technology"),
            _link("Diesel Technology: Truck, AAS", "https://northeast.edu/degrees-and-programs/diesel-technology"),
            _link("Ag Diesel Apprenticeship", "https://northeast.edu/degrees-and-programs/ag-diesel-apprenticeship"),
            _link("Start Your Application", "https://northeast.elluciancrmrecruit.com/Apply/Account/Create"),
        ],
    )

    pages["https://northeast.edu/degrees-and-programs/ag-diesel-apprenticeship"] = _page(
        "https://northeast.edu/degrees-and-programs/ag-diesel-apprenticeship",
        "Ag Diesel Apprenticeship",
        "program",
        _doc("""
            # Ag Diesel Apprenticeship

            Earn as you learn with Northeast Community College's Agricultural Diesel Apprenticeship. The program combines 403 hours of classroom instruction with about 2.5 years of on-the-job learning at an employer site. Apprentices earn $17.00-$20.00 per hour plus bonuses while they train.

            Coursework is completed in the first year. Classes begin 3 days per week during June and July, and subsequent courses are held 4-5 sequential days in December and March. All classes are in-person at the Norfolk campus; on-the-job training takes place at an employer site.

            ## Program Details
            403 classroom hours
            About 2.5 years on-the-job learning
            In-person on Norfolk campus; on-the-job training at an employer site
            $17.00-$20.00 per hour plus bonuses

            ## Workforce Training Courses
            Safety & Introduction to Diesel Technology Shop Procedures
            Basic Preventative Maintenance
            Contextualized Writing & Communication
            Basic Electrical
            Introduction to Mechanical Systems
            Basic Hydraulics
            Introduction to Electronics
            Basic Air Conditioning
            Dealer Specific Training

            ## Credentials on Completion
            National Apprenticeship Credential
            EPA Section 609 MVAC Certification
            NSC Forklift/Lift Truck Operator Training
            Dealership training

            ## Contact
            Apprenticeship Department: (402) 844-7299, (402) 844-7121
            Email: apprenticeship@northeast.edu

            [Start Your Application](https://northeast.elluciancrmrecruit.com/Apply/Account/Create)
        """),
        [
            _link("Start Your Application", "https://northeast.elluciancrmrecruit.com/Apply/Account/Create"),
        ],
    )

    pages["https://northeast.edu/admissions/enrollment-steps"] = _page(
        "https://northeast.edu/admissions/enrollment-steps",
        "Enrollment Steps",
        "admissions",
        _doc("""
            # Enrollment Steps

            ## Step 1: Complete the Application for Admission
            The application for admission at Northeast is free. Complete your application online.

            ## Step 2: Submit Your Transcript
            Send your high school transcript to the Admissions Office at P.O. Box 469, Norfolk, NE 68702-0469.

            ## Step 3: Submit Placement Test Scores
            Submit your ACT, SAT, MAP, or ACCUPLACER scores to the Admissions Office. If you do not have current scores, contact the Testing Center to schedule a MAP test. Test scores are required before registering for classes and are used to place you into the correct math and English levels. Scores are good for up to five years.

            ## Step 4: Register for Classes
            Your specific registration information will be sent out in April for the following fall semester and October for the following spring semester.

            ## Deadlines
            Application Opens: October 1st each year
            Priority Deadline: February 1st
            Final Deadline: September 15th
            Starting on October 1 of each year, students can complete the FAFSA for the following academic year.

            ## Contact
            Call or text: (402) 844-7575
            Email: enroll@northeast.edu

            [Start Your Application](https://northeast.elluciancrmrecruit.com/Apply/Account/Create)
            [Testing Center](https://northeast.edu/support-services/academic-support/testing-center/accuplacer)
            [Tuition & Fees](https://northeast.edu/costs-aid/tuition/)
            [Financial Aid](https://northeast.edu/costs-aid/financial-aid/)
            [FAFSA](https://northeast.edu/costs-aid/financial-aid/fafsa)
        """),
        [
            _link("Start Your Application", "https://northeast.elluciancrmrecruit.com/Apply/Account/Create"),
            _link("Testing Center", "https://northeast.edu/support-services/academic-support/testing-center/accuplacer"),
            _link("Tuition & Fees", "https://northeast.edu/costs-aid/tuition/"),
            _link("Financial Aid", "https://northeast.edu/costs-aid/financial-aid/"),
            _link("FAFSA", "https://northeast.edu/costs-aid/financial-aid/fafsa"),
        ],
    )

    pages["https://northeast.edu/support-services/academic-support/testing-center/accuplacer"] = _page(
        "https://northeast.edu/support-services/academic-support/testing-center/accuplacer",
        "ACCUPLACER",
        "admissions",
        _doc("""
            # ACCUPLACER

            ## Remote ACCUPLACER Testing
            An application must be on file before testing. Northeast staff create an ACCUPLACER testing voucher. To test you need a current photo ID, your testing voucher, and the institution's testing fee.

            Is the ACCUPLACER timed? The ACCUPLACER is a comprehensive computer-adaptive test. The time required to complete the test varies according to each individual's needs and abilities.

            Is it possible to fail the assessment? The ACCUPLACER is not a pass/fail test. The scores will identify students' strengths and needs, and will be used for initial placement in English and math courses. Students are permitted to take the ACCUPLACER test twice a semester, and their scores will be good for three years.

            ## Contact
            Testing Center: (402) 844-7281, (402) 844-7708
            Email: testing@northeast.edu

            [Enrollment Steps](https://northeast.edu/admissions/enrollment-steps)
        """),
        [
            _link("Enrollment Steps", "https://northeast.edu/admissions/enrollment-steps"),
        ],
    )

    pages["https://northeast.edu/costs-aid/tuition/"] = _page(
        "https://northeast.edu/costs-aid/tuition/",
        "Tuition & Fees",
        "costs_aid",
        _doc("""
            # Tuition & Fees

            ## 2026-2027 Tuition and Fees
            Resident Tuition: $112.00/credit hour
            Border State (IA, SD, WY, CO, KS, MO) Resident Tuition: $112.00/credit hour
            Non-Resident Tuition: $155.00/credit hour
            Fees: $21.00/credit hour

            ## 2025-2026 Tuition and Fees
            Resident Tuition: $110.00/credit hour
            Border State (IA, SD, WY, CO, KS, MO) Resident Tuition: $110.00/credit hour
            Non-Resident Tuition: $153.00/credit hour
            Fees: $21.00/credit hour

            We also don't charge more for online classes.

            ## Financial Aid Cost of Attendance Budget
            (dollar amounts based on 2026-2027 academic year) *Totals based on 30 credit hours*

            Nebraska Resident | Border State Resident | Non-Resident
            Tuition $3,360 | $3,360 | $4,650
            Fees $630 | $630 | $630
            Loan Fees (if applicable) $53 | $53 | $53
            Books (est.) $1,145 | $1,142 | $1,142
            Living Expenses - On Campus Housing and Food* $10,546 | $10,546 | $10,546
            Travel $832 | $832 | $832
            Miscellaneous $1,125 | $1,125 | $1,125
            Total $17,688 | $17,688 | $18,978

            [Financial Aid](https://northeast.edu/costs-aid/financial-aid/)
            [FAFSA](https://northeast.edu/costs-aid/financial-aid/fafsa)
            [Tools & Supplies](https://northeast.edu/degrees-and-programs/tools-supplies-requirements.html)
        """),
        [
            _link("Financial Aid", "https://northeast.edu/costs-aid/financial-aid/"),
            _link("FAFSA", "https://northeast.edu/costs-aid/financial-aid/fafsa"),
            _link("Tools & Supplies", "https://northeast.edu/degrees-and-programs/tools-supplies-requirements.html"),
        ],
    )

    pages["https://northeast.edu/costs-aid/financial-aid/"] = _page(
        "https://northeast.edu/costs-aid/financial-aid/",
        "Financial Aid",
        "costs_aid",
        _doc("""
            # Financial Aid

            Northeast Community College is committed to helping students find the financial resources they need. Financial aid is available through federal, state, and institutional programs, including the FAFSA, scholarships, grants, and work-study.

            ## Resources
            [FAFSA Application](https://northeast.edu/costs-aid/financial-aid/fafsa)
            [Scholarships](https://northeast.edu/costs-aid/scholarships/nebraska-career-scholarship)
            [Student Forms](https://northeast.edu/costs-aid/financial-aid/forms)
            [Financial Aid FAQs](https://northeast.edu/costs-aid/financial-aid/faqs)
            [Helpful Resources](https://northeast.edu/costs-aid/financial-aid/resources)
            [Request for Special Circumstance](https://northeast.edu/costs-aid/financial-aid/special-circumstance)
            [Cost of Attendance](https://northeast.edu/costs-aid/tuition/)
            [Award Notification](https://northeast.edu/costs-aid/financial-aid/award-notification)
            [College Financing Plan](https://northeast.edu/costs-aid/financial-aid/college-financing-plan)
            [Personal Finance Basics](https://northeast.edu/costs-aid/financial-aid/personal-finance-basics)
            [Consumer Information and Guidelines](https://northeast.edu/costs-aid/financial-aid/consumer-information)

            ## Contact
            Email: finaid@northeast.edu
            Phone: (402) 844-7285
            Schedule an appointment: calendly.com/neccfinaid

            [Nebraska Career Scholarship](https://northeast.edu/costs-aid/scholarships/nebraska-career-scholarship)
        """),
        [
            _link("FAFSA Application", "https://northeast.edu/costs-aid/financial-aid/fafsa"),
            _link("Scholarships", "https://northeast.edu/costs-aid/scholarships/nebraska-career-scholarship"),
            _link("Student Forms", "https://northeast.edu/costs-aid/financial-aid/forms"),
            _link("Financial Aid FAQs", "https://northeast.edu/costs-aid/financial-aid/faqs"),
            _link("Helpful Resources", "https://northeast.edu/costs-aid/financial-aid/resources"),
            _link("Request for Special Circumstance", "https://northeast.edu/costs-aid/financial-aid/special-circumstance"),
            _link("Cost of Attendance", "https://northeast.edu/costs-aid/tuition/"),
            _link("Award Notification", "https://northeast.edu/costs-aid/financial-aid/award-notification"),
            _link("College Financing Plan", "https://northeast.edu/costs-aid/financial-aid/college-financing-plan"),
            _link("Personal Finance Basics", "https://northeast.edu/costs-aid/financial-aid/personal-finance-basics"),
            _link("Consumer Information and Guidelines", "https://northeast.edu/costs-aid/financial-aid/consumer-information"),
            _link("Nebraska Career Scholarship", "https://northeast.edu/costs-aid/scholarships/nebraska-career-scholarship"),
        ],
    )

    pages["https://northeast.edu/costs-aid/financial-aid/fafsa"] = _page(
        "https://northeast.edu/costs-aid/financial-aid/fafsa",
        "FAFSA",
        "costs_aid",
        _doc("""
            # FAFSA

            The Free Application for Federal Student Aid (FAFSA) is your annual application for federal financial aid. Starting October 1 of each year, you can complete the FAFSA for the following academic year at studentaid.gov.

            Northeast's federal school code is 002556.

            ## What You Need
            - FSA username and password (student and contributor)
            - Federal Tax Returns and W-2s
            - Current net worth of all businesses and/or farms
            - Child support received from the last complete calendar year

            ## FAFSA Facts
            The FAFSA uses prior-prior year tax information (two years prior). IRS tax data is used to calculate your Student Aid Index (SAI), which ranges from -1500 to 999999. A negative SAI indicates higher financial need.

            The FAFSA is completed in 2 parts: the student section, then contributor section(s). Without completed signatures the FAFSA rejects. Consent to transfer federal tax information into the FAFSA is required for federal aid eligibility — without consent you are not eligible for federal student aid even if tax information is manually entered.

            Your FAFSA Submission Summary (FSS) is available within 1-3 days of filing and shows your SAI in the upper-right corner. It is not a financial aid offer.

            ## Enrollment Status
            Full-time: 12+ credits per semester
            Three-quarter: 9-11 credits
            Half-time: 6-8 credits
            Less-than-half-time: 5 or fewer credits

            Aid is prorated by enrollment status and split equally between fall and spring. Pell Grant is awarded first, scholarships next, then supplemental grants and Federal Work-Study, and Federal Direct Loans are added last. First-time borrowers must complete a Master Promissory Note (MPN) and Loan Entrance Counseling. Outside scholarships over $300 are split between the two semesters; total aid cannot exceed your Cost of Attendance.

            ## Contact
            Email: finaid@northeast.edu
            Phone: (402) 844-7285

            [Financial Aid](https://northeast.edu/costs-aid/financial-aid/)
            [FAFSA Checklist](https://studentaid.gov/articles/things-you-need-for-fafsa/)
        """),
        [
            _link("Financial Aid", "https://northeast.edu/costs-aid/financial-aid/"),
            _link("FAFSA Checklist", "https://studentaid.gov/articles/things-you-need-for-fafsa/"),
        ],
    )

    pages["https://northeast.edu/costs-aid/scholarships/nebraska-career-scholarship"] = _page(
        "https://northeast.edu/costs-aid/scholarships/nebraska-career-scholarship",
        "Nebraska Career Scholarship",
        "costs_aid",
        _doc("""
            # Nebraska Career Scholarship

            Northeast Community College, in a collaborative effort with the Nebraska Department of Economic Development, is offering scholarships to first-time and transfer students pursuing degrees in programs of study leading to high wage, high skill, and high demand careers. Awards up to $5,000 per school year are available. The scholarship is renewable for up to three years for students who remain eligible.

            ## Application and Eligibility
            To be eligible for funding for the 2026-2027 academic year, you must complete the Northeast Community College Scholarship application and have a current application on file with the admission office. The Northeast Community College scholarship application is located in My Northeast. Students can begin submitting applications October 1, 2025. Application priority date is February 1, 2026. Final application deadline is September 15, 2026.

            ## Eligibility Requirements
            - Apply for Admission
            - First-time student or transfer student
            - Nebraska resident
            - Enrolling in an approved program in the following areas of study: Accounting, Automotive Technology, Business Administration, Business, Business Diploma, Diesel Technology, Electrical Construction and Control, Electromechanical Technology, Health Information Management Systems, Heating, Ventilation, and Air Conditioning, Information Technology, Paramedic, Plumbing, Welding

            ## Award Amount
            Up to $5,000 per school year. Renewable for up to three years. Funding length by credential: certificate = 2 semesters, diploma = 3 semesters, degree = 6 semesters.

            ## Qualifying Expenses
            Tuition, fees, required tools and equipment, books, room/board.

            ## Renewal Requirements
            - Maintain a cumulative GPA of at least 2.000
            - Maintain an enrollment pace of 67% or higher
            - Remain enrolled in an approved program
            - Meet with your advisor to create a progress plan
            - Complete a career-related work experience prior to your final semester
            - Submit the NE Career Scholarship Work Experience Summary and NE Career Timesheet Tracker before the start of your final semester or no final award will be disbursed

            ## Contact
            Email: finaid@northeast.edu
            Phone: (402) 844-7285

            [Start Your Application](https://northeast.elluciancrmrecruit.com/Apply/Account/Create)
            [Northeast Community College scholarship application](https://my.northeast.edu/)
            [Financial Aid](https://northeast.edu/costs-aid/financial-aid/)
            [FAFSA](https://northeast.edu/costs-aid/financial-aid/fafsa)
        """),
        [
            _link("Start Your Application", "https://northeast.elluciancrmrecruit.com/Apply/Account/Create"),
            _link("Northeast Community College scholarship application", "https://my.northeast.edu/"),
            _link("Financial Aid", "https://northeast.edu/costs-aid/financial-aid/"),
            _link("FAFSA", "https://northeast.edu/costs-aid/financial-aid/fafsa"),
        ],
    )

    pages["https://northeast.edu/degrees-and-programs/tools-supplies-requirements.html"] = _page(
        "https://northeast.edu/degrees-and-programs/tools-supplies-requirements.html",
        "Tools & Supplies",
        "costs_aid",
        _doc("""
            # Tools & Supplies

            ## Diesel Technology (AAS)
            Estimated Cost: $8,000 - $11,500
            Tools Required First Day of Classes
            Request tool vendor to deliver tools to Northeast Community College by August 17, 2026, first day of classes.

            ### Authorized Tool Vendors
            CORNWELL TOOLS — Brent Wilson, 55316 Jo-Ann Dr, Norfolk, NE 68701, 402.750.9095 cell, wilsontool@telebeep.com — Automotive, Auto Body, Diesel
            MAC TOOLS — Cameron Meyer, 719 East Nebraska St., Pierce, NE 68767, 402.750.4754 cell — Automotive, Auto Body, Diesel
            NAPA AUTO & TRUCK PARTS — Nicholas Murdock, 400 East Omaha, Norfolk, NE 68701, 402.379.4888 — Automotive, Auto Body, Diesel
            SNAP-ON TOOLS — Danny Roth, 216 N F St., Milford, NE 68405, 402.499.0087 cell — Automotive, Auto Body, Diesel

            ## Automotive Technology (AAS)
            Estimated Cost: $4,000 - $10,000
            Tools Required First Day of Classes
            Request tool vendor to deliver tools to Northeast Community College by August 17, 2026, first day of classes.

            [Diesel Technology](https://northeast.edu/degrees-and-programs/diesel-technology)
            [Tuition & Fees](https://northeast.edu/costs-aid/tuition/)
        """),
        [
            _link("Diesel Technology", "https://northeast.edu/degrees-and-programs/diesel-technology"),
            _link("Tuition & Fees", "https://northeast.edu/costs-aid/tuition/"),
        ],
    )

    pages["https://northeast.edu/academics/catalog"] = _page(
        "https://northeast.edu/academics/catalog",
        "Academic Catalog",
        "catalog",
        _doc("""
            # Academic Catalog

            Browse the Northeast Community College academic catalog for degree requirements, program guides, and course descriptions. Program guides are available as PDF documents on each program page.

            [Diesel Technology](https://northeast.edu/degrees-and-programs/diesel-technology)
            [Mechanized Agriculture](https://northeast.edu/degrees-and-programs/mechanized-agriculture)
            [Ag Diesel Apprenticeship](https://northeast.edu/degrees-and-programs/ag-diesel-apprenticeship)
            [Tuition & Fees](https://northeast.edu/costs-aid/tuition/)
        """),
        [
            _link("Diesel Technology", "https://northeast.edu/degrees-and-programs/diesel-technology"),
            _link("Mechanized Agriculture", "https://northeast.edu/degrees-and-programs/mechanized-agriculture"),
            _link("Ag Diesel Apprenticeship", "https://northeast.edu/degrees-and-programs/ag-diesel-apprenticeship"),
            _link("Tuition & Fees", "https://northeast.edu/costs-aid/tuition/"),
        ],
    )

    pages["https://studentaid.gov/articles/things-you-need-for-fafsa/"] = _page(
        "https://studentaid.gov/articles/things-you-need-for-fafsa/",
        "FAFSA® Checklist: What Students Need",
        "federal_aid",
        _doc("""
            # FAFSA® Checklist: What Students Need

            Get ready now to complete the FAFSA form at fafsa.gov. Here's what you'll need to access and complete your form:
            - Your StudentAid.gov account
            - Your contributor information
            - Your federal income tax return (accessible online)
            - Records of your child support received
            - Records of your assets
            - List of schools you're interested in attending

            Note: If you have any contributors participating on your FAFSA form, they'll also need items 1, 3, 4, and 5 in the list above.

            If you or your contributors don't provide consent and approval to have federal tax information transferred into the FAFSA® form, you won't be eligible for federal student aid.

            You can list up to 20 schools on the online FAFSA form.
        """),
        [],
    )

    pages["https://northeast.elluciancrmrecruit.com/Apply/Account/Create"] = _page(
        "https://northeast.elluciancrmrecruit.com/Apply/Account/Create",
        "Northeast Community College Application",
        "forms",
        _doc("""
            # Northeast Community College Application

            Complete the free application for admission to Northeast Community College. The application for admission at Northeast is free.

            [Start Your Application](https://northeast.elluciancrmrecruit.com/Apply/Account/Create)
        """),
        [
            _link("Start Your Application", "https://northeast.elluciancrmrecruit.com/Apply/Account/Create"),
        ],
    )

    pages["https://my.northeast.edu/"] = _page(
        "https://my.northeast.edu/",
        "My Northeast",
        "forms",
        _doc("""
            # My Northeast

            My Northeast is the student portal for Northeast Community College. The Northeast Community College scholarship application is located in My Northeast. Students can begin submitting applications October 1, 2025. Application priority date is February 1, 2026. Final application deadline is September 15, 2026.

            ## Contact
            Northeast Service Center: (402) 844-4357
            Email: help@northeast.edu

            [Northeast Community College scholarship application](https://my.northeast.edu/)
        """),
        [
            _link("Northeast Community College scholarship application", "https://my.northeast.edu/"),
        ],
    )

    return pages


def _build_programs() -> Dict[str, dict]:
    diesel_partners = [
        ("Nick Weber", "Cornhusker International Trucks"),
        ("Gary Donnar", "Cummins Central Power, LLC"),
        ("Chad Dorcey", "Titan Machinery"),
        ("Bill Fehringer", "Green Line Inc."),
        ("Bryce Dennis", "Manzer Equipment Inc."),
        ("Jason Cook", "Dinkel Implement Co."),
        ("Dale Kavan", "Norfolk Truck Center"),
        ("Dennis Zimmerer", "Peterbilt"),
        ("Jim Eskens", "Ziegler Cat"),
        ("Eddie Myrick", "RDO"),
        ("Bill McKay", "RDO"),
        ("Nick Folkers", "Folkers Brothers Garage"),
        ("James Wordekemper", "Affiliated Carriers, Inc."),
    ]
    mech_partners = [
        ("Brandon Christiansen", "BC Farms"),
        ("Ron Coufal", "Beef Feedlot Owner/Farm Operator"),
        ("Brian Coufal", "Beef Feedlot Owner/Farm Operator"),
        ("Ivan Lentsch", "Precision Planting"),
        ("Aaron Sauser", "Lindsay Corporation"),
        ("Jim Miller", "Jim Miller Farm"),
        ("Dennis Smydra", "AKRS"),
        ("Kathy Neidig", "Neidig Farms Cattle Company"),
        ("Van Neidig", "Neidig Farms Cattle Company"),
        ("David Brunsing", "Midwest Bank"),
        ("Kyle Schmit", "Manzer Equipment"),
        ("Dakota Buss", "Hefty Seed"),
        ("Conner Buss", "Farming"),
        ("Jason Kvols", "Farm Bureau"),
        ("Logan McKeon", "Wolken Seed"),
        ("Philip Swantek", "Hoegemeyer Seed"),
        ("Cassie Heithold", "Helena"),
        ("Chance Lambrecht", "CVA"),
        ("Rob Thomas", "Farmer's Pride"),
    ]
    apprenticeship_courses = [
        "Safety & Introduction to Diesel Technology Shop Procedures",
        "Basic Preventative Maintenance",
        "Contextualized Writing & Communication",
        "Basic Electrical",
        "Introduction to Mechanical Systems",
        "Basic Hydraulics",
        "Introduction to Electronics",
        "Basic Air Conditioning",
        "Dealer Specific Training",
    ]

    def partner_dict(name: str, org: str, pid: str) -> dict:
        return {"name": name, "organization": org, "program_id": pid}

    return {
        "diesel-technology-agriculture": {
            "id": "diesel-technology-agriculture",
            "name": "Diesel Technology: Agriculture, AAS",
            "degree_type": "AAS",
            "concentration": "Agriculture",
            "duration_years": 2.0,
            "credit_hours": "71.5",
            "classroom_hours": None,
            "delivery_mode": "In person; classes Monday-Thursday",
            "lab_hours": "over 1,000 hours",
            "internship_hours": "360-hour summer internship",
            "description": (
                "Northeast Community College's Diesel Technology Associate of Applied Science Degree program offers two "
                "in-demand concentration options—Agriculture and Truck—both designed to provide the hands-on training and "
                "technical knowledge needed to succeed in today's diesel service industry."
            ),
            "courses": [
                {"title": "Ag Electrical Systems", "program_id": "diesel-technology-agriculture", "notes": "example course listed on program page"},
                {"title": "Hydraulics", "program_id": "diesel-technology-agriculture", "notes": "example course listed on program page"},
                {"title": "Truck Engines and Fuel Systems", "program_id": "diesel-technology-agriculture", "notes": "example course listed on program page"},
            ],
            "dealer_partners": [partner_dict(n, o, "diesel-technology-agriculture") for n, o in diesel_partners],
            "program_guide_url": "https://northeast.edu/_documents/programs/diesel-agriculture-aas.pdf",
            "related_programs": ["Automotive Technology, AAS, Diploma", "Welding Diploma, Certificate", "Truck Driver Training"],
            "transfer_notes": "up to 66 credits to Wayne State College",
            "admission_notes": (
                "Enrollment in this program is limited and based on the date of completed requirements for acceptance "
                "into this program. Complete your application for admission."
            ),
            "tools_cost_estimate": "$8,000 - $11,500",
        },
        "diesel-technology-truck": {
            "id": "diesel-technology-truck",
            "name": "Diesel Technology: Truck, AAS",
            "degree_type": "AAS",
            "concentration": "Truck",
            "duration_years": 2.0,
            "credit_hours": "73.5",
            "classroom_hours": None,
            "delivery_mode": "In person; classes Monday-Thursday",
            "lab_hours": "over 1,000 hours",
            "internship_hours": "360-hour summer internship",
            "description": (
                "Northeast Community College's Diesel Technology Associate of Applied Science Degree program offers two "
                "in-demand concentration options—Agriculture and Truck—both designed to provide the hands-on training and "
                "technical knowledge needed to succeed in today's diesel service industry."
            ),
            "courses": [
                {"title": "Ag Electrical Systems", "program_id": "diesel-technology-truck", "notes": "example course listed on program page"},
                {"title": "Hydraulics", "program_id": "diesel-technology-truck", "notes": "example course listed on program page"},
                {"title": "Truck Engines and Fuel Systems", "program_id": "diesel-technology-truck", "notes": "example course listed on program page"},
            ],
            "dealer_partners": [partner_dict(n, o, "diesel-technology-truck") for n, o in diesel_partners],
            "program_guide_url": "https://northeast.edu/_documents/programs/diesel-truck-aas.pdf",
            "related_programs": ["Automotive Technology, AAS, Diploma", "Welding Diploma, Certificate", "Truck Driver Training"],
            "transfer_notes": "up to 66 credits to Wayne State College",
            "admission_notes": (
                "Enrollment in this program is limited and based on the date of completed requirements for acceptance "
                "into this program. Complete your application for admission."
            ),
            "tools_cost_estimate": "$8,000 - $11,500",
        },
        "mechanized-agriculture": {
            "id": "mechanized-agriculture",
            "name": "Mechanized Agriculture, AAS",
            "degree_type": "AAS",
            "concentration": None,
            "duration_years": 2.0,
            "credit_hours": "67-68",
            "classroom_hours": None,
            "delivery_mode": "In person",
            "lab_hours": None,
            "internship_hours": "internship component",
            "description": (
                "Northeast Community College's Mechanized Agriculture Associate of Applied Science Degree program prepares "
                "students for careers in agricultural equipment, precision agriculture, and farm operations."
            ),
            "courses": [
                {"title": "Farm Welding", "program_id": "mechanized-agriculture", "notes": "example course listed on program page"},
                {"title": "Farm Electricity and Wiring", "program_id": "mechanized-agriculture", "notes": "example course listed on program page"},
                {"title": "Irrigation and Equipment", "program_id": "mechanized-agriculture", "notes": "example course listed on program page"},
            ],
            "dealer_partners": [partner_dict(n, o, "mechanized-agriculture") for n, o in mech_partners],
            "program_guide_url": "https://northeast.edu/_documents/programs/mechanized-agriculture-aas.pdf",
            "related_programs": ["Diesel Technology: Agriculture, AAS", "Diesel Technology: Truck, AAS", "Ag Diesel Apprenticeship"],
            "transfer_notes": None,
            "admission_notes": "The application for admission at Northeast is free.",
            "tools_cost_estimate": None,
        },
        "ag-diesel-apprenticeship": {
            "id": "ag-diesel-apprenticeship",
            "name": "Ag Diesel Apprenticeship",
            "degree_type": "Apprenticeship",
            "concentration": None,
            "duration_years": 2.5,
            "credit_hours": None,
            "classroom_hours": 403,
            "delivery_mode": "In-person on Norfolk campus; on-the-job training at an employer site",
            "lab_hours": None,
            "internship_hours": "paid OJT; $17.00-$20.00 per hour plus bonuses",
            "description": (
                "Earn as you learn with Northeast Community College's Agricultural Diesel Apprenticeship. The program "
                "combines 403 hours of classroom instruction with about 2.5 years of on-the-job learning at an employer site."
            ),
            "courses": [
                {"title": title, "program_id": "ag-diesel-apprenticeship", "notes": "workforce training course in apprenticeship curriculum"}
                for title in apprenticeship_courses
            ],
            "dealer_partners": [],
            "program_guide_url": None,
            "related_programs": ["Diesel Technology: Agriculture, AAS", "Diesel Technology: Truck, AAS", "Mechanized Agriculture, AAS"],
            "transfer_notes": "National Apprenticeship Credential, EPA 609 MVAC Cert, NSC Forklift Training",
            "admission_notes": None,
            "tools_cost_estimate": None,
        },
    }


def _build_cost_of_attendance() -> List[dict]:
    return [
        {
            "academic_year": "2026-2027",
            "residency": "Nebraska Resident",
            "tuition_per_credit_hour": 112.00,
            "fees_per_credit_hour": 21.00,
            "annual_tuition": 3360.00,
            "annual_fees": 630.00,
            "books": 1145.00,
            "housing_and_food": 10546.00,
            "travel": 832.00,
            "miscellaneous": 1125.00,
            "loan_fees": 53.00,
            "total": 17688.00,
        },
        {
            "academic_year": "2026-2027",
            "residency": "Border State Resident",
            "tuition_per_credit_hour": 112.00,
            "fees_per_credit_hour": 21.00,
            "annual_tuition": 3360.00,
            "annual_fees": 630.00,
            "books": 1142.00,
            "housing_and_food": 10546.00,
            "travel": 832.00,
            "miscellaneous": 1125.00,
            "loan_fees": 53.00,
            "total": 17688.00,
        },
        {
            "academic_year": "2026-2027",
            "residency": "Non-Resident",
            "tuition_per_credit_hour": 155.00,
            "fees_per_credit_hour": 21.00,
            "annual_tuition": 4650.00,
            "annual_fees": 630.00,
            "books": 1142.00,
            "housing_and_food": 10546.00,
            "travel": 832.00,
            "miscellaneous": 1125.00,
            "loan_fees": 53.00,
            "total": 18978.00,
        },
        {
            "academic_year": "2025-2026",
            "residency": "Nebraska Resident",
            "tuition_per_credit_hour": 110.00,
            "fees_per_credit_hour": 21.00,
            "annual_tuition": 3300.00,
            "annual_fees": 630.00,
            "books": 1356.00,
            "housing_and_food": 10211.00,
            "travel": 562.00,
            "miscellaneous": 1125.00,
            "loan_fees": 17.00,
            "total": 17201.00,
        },
        {
            "academic_year": "2025-2026",
            "residency": "Border State Resident",
            "tuition_per_credit_hour": 110.00,
            "fees_per_credit_hour": 21.00,
            "annual_tuition": 3300.00,
            "annual_fees": 630.00,
            "books": 1356.00,
            "housing_and_food": 10211.00,
            "travel": 562.00,
            "miscellaneous": 1125.00,
            "loan_fees": 17.00,
            "total": 17201.00,
        },
        {
            "academic_year": "2025-2026",
            "residency": "Non-Resident",
            "tuition_per_credit_hour": 153.00,
            "fees_per_credit_hour": 21.00,
            "annual_tuition": 4590.00,
            "annual_fees": 630.00,
            "books": 1356.00,
            "housing_and_food": 10211.00,
            "travel": 562.00,
            "miscellaneous": 1125.00,
            "loan_fees": 17.00,
            "total": 18491.00,
        },
    ]


def _build_tool_requirements() -> Dict[str, dict]:
    vendors = [
        {
            "name": "CORNWELL TOOLS",
            "contact": "Brent Wilson, 55316 Jo-Ann Dr, Norfolk, NE 68701, 402.750.9095 cell, wilsontool@telebeep.com",
            "programs": ["Automotive", "Auto Body", "Diesel"],
        },
        {
            "name": "MAC TOOLS",
            "contact": "Cameron Meyer, 719 East Nebraska St., Pierce, NE 68767, 402.750.4754 cell",
            "programs": ["Automotive", "Auto Body", "Diesel"],
        },
        {
            "name": "NAPA AUTO & TRUCK PARTS",
            "contact": "Nicholas Murdock, 400 East Omaha, Norfolk, NE 68701, 402.379.4888",
            "programs": ["Automotive", "Auto Body", "Diesel"],
        },
        {
            "name": "SNAP-ON TOOLS",
            "contact": "Danny Roth, 216 N F St., Milford, NE 68405, 402.499.0087 cell",
            "programs": ["Automotive", "Auto Body", "Diesel"],
        },
    ]
    delivery = "Request tool vendor to deliver tools to Northeast Community College by August 17, 2026, first day of classes."
    return {
        "diesel-technology": {
            "program_id": "diesel-technology",
            "estimated_cost": "$8,000 - $11,500",
            "required_first_day": True,
            "delivery_instruction": delivery,
            "vendors": vendors,
        },
        "automotive-aas": {
            "program_id": "automotive-aas",
            "estimated_cost": "$4,000 - $10,000",
            "required_first_day": True,
            "delivery_instruction": delivery,
            "vendors": vendors,
        },
    }


def _build_scholarship() -> dict:
    return {
        "name": "Nebraska Career Scholarship",
        "award_amount": "up to $5,000 per school year",
        "renewable": "renewable for up to three years; certificate = 2 semesters, diploma = 3 semesters, degree = 6 semesters of funding",
        "academic_year": "2026-2027",
        "application_open": "2025-10-01",
        "priority_date": "2026-02-01",
        "final_deadline": "2026-09-15",
        "eligibility": [
            "Apply for Admission",
            "First-time student or transfer student",
            "Nebraska resident",
            "Enrolling in an approved program",
        ],
        "approved_programs": [
            "Accounting",
            "Automotive Technology",
            "Business Administration",
            "Business",
            "Business Diploma",
            "Diesel Technology",
            "Drafting",
            "Electrical Construction and Control",
            "Electromechanical Technology",
            "Health Information Management Systems",
            "Heating, Ventilation, and Air Conditioning",
            "Information Technology",
            "Machining and Manufacturing Automation",
            "Paramedic",
            "Plumbing",
            "Welding",
        ],
        "covered_expenses": ["Tuition", "Fees", "Required tools and equipment", "Books", "Room/board"],
        "maintenance_rules": [
            "Maintain a cumulative GPA of at least 2.000",
            "Maintain an enrollment pace of 67% or higher",
            "Remain enrolled in an approved program",
            "Meet with your advisor to create a progress plan",
            "Complete a career-related work experience prior to your final semester",
            "Submit the NE Career Scholarship Work Experience Summary and NE Career Timesheet Tracker before the start of your final semester or no final award will be disbursed",
        ],
        "contact": {
            "department": "Financial Aid Office",
            "phone": "(402) 844-7285",
            "text_supported": False,
            "email": "finaid@northeast.edu",
            "purpose": "FAFSA, scholarships, award notifications; calendly.com/neccfinaid",
        },
    }


def _build_deadlines() -> List[dict]:
    return [
        {"label": "NECC Scholarship Application opens (2026-27)", "date": "2025-10-01", "scope": "scholarship", "notes": None},
        {"label": "NECC Scholarship Application priority date", "date": "2026-02-01", "scope": "scholarship", "notes": None},
        {"label": "NECC Scholarship Application final deadline", "date": "2026-09-15", "scope": "scholarship", "notes": None},
        {"label": "General scholarship application opens (each year)", "date": "Oct 1", "scope": "scholarship", "notes": None},
        {"label": "General scholarship priority deadline (each year)", "date": "Feb 1", "scope": "scholarship", "notes": None},
        {"label": "General scholarship final deadline (current year)", "date": "Sep 15", "scope": "scholarship", "notes": None},
        {"label": "FAFSA opens for following academic year", "date": "2025-10-01", "scope": "fafsa", "notes": None},
        {"label": "Registration info sent (fall semester)", "date": "April", "scope": "registration", "notes": None},
        {"label": "Registration info sent (spring semester)", "date": "October", "scope": "registration", "notes": None},
        {
            "label": "Tool delivery by first day of classes",
            "date": "2026-08-17",
            "scope": "admissions",
            "notes": "Request tool vendor to deliver tools to Northeast Community College by August 17, 2026, first day of classes.",
        },
    ]


def _build_contacts() -> List[dict]:
    return [
        {
            "department": "Admissions/Enrollment",
            "phone": "(402) 844-7575",
            "text_supported": True,
            "email": "enroll@northeast.edu",
            "purpose": "Enrollment steps, transcripts, placement scores",
        },
        {
            "department": "Financial Aid Office",
            "phone": "(402) 844-7285",
            "text_supported": False,
            "email": "finaid@northeast.edu",
            "purpose": "FAFSA, scholarships, award notifications; calendly.com/neccfinaid",
        },
        {
            "department": "Testing Center",
            "phone": "(402) 844-7281",
            "text_supported": False,
            "email": "testing@northeast.edu",
            "purpose": "Remote ACCUPLACER vouchers and scheduling",
        },
        {
            "department": "Testing Center",
            "phone": "(402) 844-7708",
            "text_supported": False,
            "email": "testing@northeast.edu",
            "purpose": "Remote ACCUPLACER vouchers and scheduling",
        },
        {
            "department": "Apprenticeship Department",
            "phone": "(402) 844-7299",
            "text_supported": False,
            "email": "apprenticeship@northeast.edu",
            "purpose": "Ag Diesel Apprenticeship start info",
        },
        {
            "department": "Apprenticeship Department",
            "phone": "(402) 844-7121",
            "text_supported": False,
            "email": "apprenticeship@northeast.edu",
            "purpose": "Ag Diesel Apprenticeship start info",
        },
        {
            "department": "Northeast Service Center",
            "phone": "(402) 844-4357",
            "text_supported": False,
            "email": "help@northeast.edu",
            "purpose": "My Northeast Claim Code / Collegewide ID help",
        },
    ]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------
class NECCAdmissionsAidResearch:
    """Closed reproduction of NECC/studentaid.gov research and application flow."""

    def __init__(self, config: dict):
        cfg = dict(config)
        if not cfg.get("pages"):
            cfg["pages"] = _build_pages()
        if not cfg.get("programs"):
            cfg["programs"] = _build_programs()
        if not cfg.get("cost_of_attendance"):
            cfg["cost_of_attendance"] = _build_cost_of_attendance()
        if not cfg.get("tool_requirements"):
            cfg["tool_requirements"] = _build_tool_requirements()
        if not cfg.get("scholarship"):
            cfg["scholarship"] = _build_scholarship()
        if not cfg.get("deadlines"):
            cfg["deadlines"] = _build_deadlines()
        if not cfg.get("contacts"):
            cfg["contacts"] = _build_contacts()
        self.config = MainModel(**cfg)

    # -- private helpers ----------------------------------------------------

    def _set_current_page(self, url: str) -> None:
        if self.config.current_page_url is not None:
            self.config.history.append(self.config.current_page_url)
        self.config.current_page_url = url

    def _page_dict(self, page: Page) -> dict:
        return {"url": page.url, "title": page.title, "content": page.content}

    def _make_snippet(self, page: Page, tokens: List[str]) -> str:
        sentences = re.split(r"(?<=[.!?])\s+", page.content.strip())
        for i, sent in enumerate(sentences):
            if any(t in sent.lower() for t in tokens):
                snippet = " ".join(p.strip() for p in sentences[i:i + 3])
                if len(snippet) > 200:
                    snippet = snippet[:197].rstrip() + "..."
                return snippet
        flat = re.sub(r"\s+", " ", page.content).strip()
        return flat[:180]

    def _form_field_names(self, app_type: str) -> List[str]:
        if app_type == "admission":
            return ADMISSION_FIELDS
        return SCHOLARSHIP_FIELDS

    def _validate_field_value(self, app_type: str, field: str, value: str) -> None:
        if not value.strip():
            raise InvalidValueError(f"Invalid value for {field}.")
        if field == "Social Security number":
            digits = "".join(ch for ch in value if ch.isdigit())
            if len(digits) != 9:
                raise InvalidValueError("Invalid value for Social Security number.")
        elif field == "Email":
            if "@" not in value:
                raise InvalidValueError("Invalid value for Email.")
        elif field == "Program of study":
            if value not in PROGRAM_NAME_TO_ID:
                raise InvalidValueError("Invalid value for Program of study.")
        elif field == "Approved program of study":
            approved = self.config.scholarship.approved_programs if self.config.scholarship else []
            if value not in approved:
                raise InvalidValueError("Invalid value for Approved program of study.")
        elif field == "Nebraska residency confirmation":
            if value.strip().lower() not in ("yes", "nebraska"):
                raise InvalidValueError("Invalid value for Nebraska residency confirmation.")
        elif field == "First-time/Transfer status":
            if value.strip() not in ("First-time", "Transfer"):
                raise InvalidValueError("Invalid value for First-time/Transfer status.")
        elif field == "Date of birth":
            digits = "".join(ch for ch in value if ch.isdigit())
            if len(digits) < 6:
                raise InvalidValueError("Invalid value for Date of birth.")
        elif field == "Phone":
            digits = "".join(ch for ch in value if ch.isdigit())
            if len(digits) < 7:
                raise InvalidValueError("Invalid value for Phone.")
        elif field == "NECC student ID":
            if not any(ch.isdigit() for ch in value):
                raise InvalidValueError("Invalid value for NECC student ID.")

    def _check_scholarship_window(self) -> None:
        current_date = self.config.current_time[:10]
        if current_date < "2025-10-01" or current_date > "2026-09-15":
            raise WindowClosedError("Students can begin submitting applications October 1, 2025.")

    def _check_scholarship_eligibility(self, application: Application) -> None:
        residency = application.fields.get("Nebraska residency confirmation", "").strip().lower()
        status_val = application.fields.get("First-time/Transfer status", "").strip()
        program_val = application.fields.get("Approved program of study", "")
        approved = self.config.scholarship.approved_programs if self.config.scholarship else []
        if residency not in ("yes", "nebraska"):
            raise EligibilityError("Eligibility requirements not met.")
        if status_val not in ("First-time", "Transfer"):
            raise EligibilityError("Eligibility requirements not met.")
        if program_val not in approved:
            raise EligibilityError("Eligibility requirements not met.")
        admission_submitted = any(
            a.type == "admission" and a.status == "submitted"
            for a in self.config.applications.values()
        )
        if not admission_submitted:
            raise EligibilityError("Eligibility requirements not met.")

    def _phone_transcript(self, department: str) -> str:
        if department == "Admissions/Enrollment":
            return (
                "Admissions/Enrollment. How can I help you?\n"
                "The application for admission at Northeast is free. To complete enrollment, send your high school transcript "
                "to the Admissions Office at P.O. Box 469, Norfolk, NE 68702-0469, and submit your ACT, SAT, MAP, or ACCUPLACER "
                "scores to the Admissions Office. Test scores are required before registering for classes and are used to place "
                "you into the correct math and English levels. The Northeast Community College scholarship application opens "
                "October 1 and is located in My Northeast. You can also text this line or email enroll@northeast.edu."
            )
        if department == "Financial Aid Office":
            return (
                "Financial Aid Office. How can I help you?\n"
                "The FAFSA is your annual application for financial aid. Starting October 1 of each year, you can complete the "
                "FAFSA for the following academic year at studentaid.gov. Northeast's federal school code is 002556. For the "
                "Nebraska Career Scholarship, awards are up to $5,000 per school year and the application opens October 1, 2025, "
                "with a priority date of February 1, 2026, and a final deadline of September 15, 2026. You can email "
                "finaid@northeast.edu or schedule an appointment at calendly.com/neccfinaid."
            )
        if department == "Testing Center":
            return (
                "Testing Center. How can I help you?\n"
                "An application must be on file before testing. Northeast staff create an ACCUPLACER testing voucher. To test "
                "you need a current photo ID, your testing voucher, and the institution's testing fee. The ACCUPLACER is not "
                "timed and is not a pass/fail test; scores identify strengths and needs and are used for initial placement in "
                "English and math. Students may take the ACCUPLACER twice per semester, and scores are good for three years. "
                "Email testing@northeast.edu for remote ACCUPLACER scheduling."
            )
        if department == "Apprenticeship Department":
            return (
                "Apprenticeship Department. How can I help you?\n"
                "The Ag Diesel Apprenticeship lets you earn as you learn. Apprentices earn $17.00-$20.00 per hour plus bonuses. "
                "The program includes 403 hours of classroom instruction and about 2.5 years of on-the-job learning. Coursework "
                "is completed in the first year, with classes 3 days per week during June and July and 4-5 sequential days in "
                "December and March, all at the Norfolk campus. On completion you earn the National Apprenticeship Credential, "
                "EPA Section 609 MVAC Certification, and NSC Forklift/Lift Truck Operator Training. Email "
                "apprenticeship@northeast.edu."
            )
        if department == "Northeast Service Center":
            return (
                "Northeast Service Center. How can I help you?\n"
                "If you need help locating your Collegewide ID or Claim Code for My Northeast, we can assist. "
                "Email help@northeast.edu."
            )
        return f"{department}. How can I help you?"

    def _comparison_row(self, pid: str) -> dict:
        program = self.config.programs[pid]
        if program.degree_type == "Apprenticeship":
            duration = "~2.5 years"
            credits = "403 classroom hrs"
            delivery = "In-person Norfolk + employer site"
            lab = "paid OJT"
            dealer_count = None
        else:
            duration = f"{int(program.duration_years)} years"
            credits = program.credit_hours
            if program.concentration:
                delivery = "In person, Mon-Thu"
                lab = "1,000+ hrs; 360-hr summer internship"
            else:
                delivery = "In person"
                lab = "internship component"
            dealer_count = len(program.dealer_partners) if program.dealer_partners else None
        return {
            "program": program.name,
            "degree": program.degree_type,
            "duration": duration,
            "credits": credits,
            "delivery": delivery,
            "lab": lab,
            "tools_cost": program.tools_cost_estimate,
            "dealer_partners": dealer_count,
            "transfer": program.transfer_notes,
        }

    # -- browser tools ------------------------------------------------------

    @tool
    def navigate(self, url: str) -> dict:
        """Open a known page in the closed site map.

        Args:
            url: Canonical URL to open.

        Returns:
            Rendered markdown {url, title, content} of the opened page.
        """
        if url not in self.config.pages:
            raise UnknownPageError("The requested URL was not found on this server.")
        self._set_current_page(url)
        page = self.config.pages[url]
        return self._page_dict(page)

    @tool
    def web_search(self, query: str) -> dict:
        """Search the simulated web for indexed NECC and studentaid.gov pages.

        Args:
            query: Search text.

        Returns:
            Dictionary with up to 10 results {title, url, snippet}.
        """
        if not query.strip():
            raise InvalidValueError("Search query cannot be empty.")
        tokens = [w for w in re.findall(r"[a-z0-9]+", query.lower())]
        if not tokens:
            return {"results": []}
        scored = []
        for page in self.config.pages.values():
            haystack = (page.title + "\n" + page.content).lower()
            score = sum(1 for t in tokens if t in haystack)
            if score > 0:
                scored.append((score, page.url, page.title, self._make_snippet(page, tokens)))
        scored.sort(key=lambda row: (-row[0], row[1]))
        results = [{"title": row[2], "url": row[1], "snippet": row[3]} for row in scored[:10]]
        return {"results": results}

    @tool
    def read_page(self) -> dict:
        """Re-read the current page's markdown content.

        Returns:
            Dictionary with url, title, and content of the current page.
        """
        if self.config.current_page_url is None:
            raise NoPageOpenError("No page is currently open.")
        page = self.config.pages[self.config.current_page_url]
        return self._page_dict(page)

    @tool
    def list_links(self) -> dict:
        """List navigable anchors on the current page.

        Returns:
            Dictionary with the page's anchor {label, url} pairs.
        """
        if self.config.current_page_url is None:
            raise NoPageOpenError("No page is currently open.")
        page = self.config.pages[self.config.current_page_url]
        return {"links": [{"label": link.label, "url": link.url} for link in page.links]}

    @tool
    def follow_link(self, label: str) -> dict:
        """Click an anchor by its visible text from the current page.

        Args:
            label: Substring of the anchor text to click.

        Returns:
            The opened page, reproduced document, or application form.
        """
        if self.config.current_page_url is None:
            raise NoPageOpenError("No page is currently open.")
        if not label.strip():
            raise LinkNotFoundError("No link labeled '' on the current page.")
        page = self.config.pages[self.config.current_page_url]
        link = next((l for l in page.links if label in l.label), None)
        if link is None:
            raise LinkNotFoundError(f"No link labeled '{label}' on the current page.")
        url = link.url
        if url == ADMISSION_APP_URL:
            return self.open_application("admission")
        if url == MY_NORTHEAST_URL:
            return self.open_application("scholarship")
        if url in DOCUMENT_URL_TO_ID:
            return self.open_document(DOCUMENT_URL_TO_ID[url])
        if url in self.config.pages:
            self._set_current_page(url)
            target = self.config.pages[url]
            return self._page_dict(target)
        raise UnknownPageError("The requested URL was not found on this server.")

    @tool
    def go_back(self) -> dict:
        """Go back one step in the browser history.

        Returns:
            The previous page's rendered markdown.
        """
        if not self.config.history:
            raise HistoryEmptyError("No previous page in history.")
        url = self.config.history.pop()
        self.config.current_page_url = url
        page = self.config.pages[url]
        return self._page_dict(page)

    @tool
    def open_document(self, doc_id: str) -> dict:
        """Open a reproduced program-guide or tool-list PDF as text.

        Args:
            doc_id: Document identifier, e.g., diesel-ag-aas.

        Returns:
            Dictionary with doc_id, url, title, and content.
        """
        if doc_id not in DOCUMENTS:
            raise UnknownDocumentError(f"Unknown document: {doc_id}")
        doc = DOCUMENTS[doc_id]
        return {"doc_id": doc_id, "url": doc["url"], "title": doc["title"], "content": doc["content"]}

    @tool
    def get_deadlines(self, scope: str = "all") -> dict:
        """List dated application and enrollment milestones.

        Args:
            scope: Deadline bucket: all, scholarship, admissions, fafsa, or registration.

        Returns:
            Dictionary with the filtered deadlines table.
        """
        allowed = {"all", "scholarship", "admissions", "fafsa", "registration"}
        if scope not in allowed:
            raise UnknownScopeError("Unknown scope")
        selected = [d for d in self.config.deadlines if scope == "all" or d.scope == scope]
        return {
            "deadlines": [
                {"label": d.label, "date": d.date, "scope": d.scope, "notes": d.notes}
                for d in selected
            ]
        }

    @tool
    def compare_programs(self, program_ids: List[str]) -> dict:
        """Compare two to four NECC programs side by side.

        Args:
            program_ids: Program slugs to compare, 2 to 4 items.

        Returns:
            Dictionary with a comparison table for the requested programs.
        """
        if len(program_ids) > 4:
            raise TooManyProgramsError("Compare at most 4 programs.")
        if len(program_ids) < 2:
            raise TooManyProgramsError("Compare at least 2 programs.")
        for pid in program_ids:
            if pid not in self.config.programs:
                raise UnknownProgramError(f"Unknown program: {pid}")
        return {"comparison": [self._comparison_row(pid) for pid in program_ids]}

    @tool
    def list_programs(self) -> dict:
        """List all programs of study with their stable program identifiers.

        Returns:
            Dictionary with a programs array of {id, name, degree_type, concentration}.
        """
        programs = []
        for pid in sorted(self.config.programs.keys()):
            program = self.config.programs[pid]
            programs.append({
                "id": program.id,
                "name": program.name,
                "degree_type": program.degree_type,
                "concentration": program.concentration,
            })
        return {"programs": programs}

    # -- phone tools --------------------------------------------------------

    @tool
    def call_phone(self, phone_number: str) -> dict:
        """Call a listed campus phone line and receive the department's scripted information.

        Args:
            phone_number: A phone number from the contact directory.

        Returns:
            Dictionary with the phone number and call transcript.
        """
        contact = next((c for c in self.config.contacts if c.phone == phone_number), None)
        if contact is None:
            raise UnknownNumberError(f"Unknown phone number: {phone_number}")
        return {"phone": phone_number, "transcript": self._phone_transcript(contact.department)}

    @tool
    def send_text(self, phone_number: Optional[str] = None, message: Optional[str] = None) -> dict:
        """Text the Admissions/Enrollment line, the only campus line that supports text.

        Args:
            phone_number: Text-supported line; defaults to (402) 844-7575.
            message: Text message content to send (required).

        Returns:
            Dictionary with the confirmation transcript.
        """
        if phone_number is None and message is None:
            raise InvalidValueError("A message is required to send a text.")
        if phone_number is None:
            phone_number = "(402) 844-7575"
        if message is None:
            digits = "".join(ch for ch in phone_number if ch.isdigit())
            phone_like = phone_number and not any(ch.isalpha() for ch in phone_number) and len(digits) >= 7
            if phone_like:
                if phone_number != "(402) 844-7575":
                    raise TextNotSupportedError("Only (402) 844-7575 supports text.")
                raise InvalidValueError("A message is required to send a text.")
            message = phone_number
            phone_number = "(402) 844-7575"
        if phone_number != "(402) 844-7575":
            raise TextNotSupportedError("Only (402) 844-7575 supports text.")
        if not message.strip():
            raise InvalidValueError("A message is required to send a text.")
        return {
            "phone": phone_number,
            "message": message,
            "transcript": f"Admissions/Enrollment received your text: {message} An enrollment specialist will reply.",
        }

    # -- application tools --------------------------------------------------

    @tool
    def open_application(self, app_type: str) -> dict:
        """Open an admission or scholarship application form and create a draft Application.

        Args:
            app_type: admission or scholarship.

        Returns:
            Dictionary with application id, type, status, and form fields.
        """
        if app_type not in ("admission", "scholarship"):
            raise InvalidValueError("app_type must be admission or scholarship.")
        counter = self.config.application_counter + 1
        self.config.application_counter = counter
        app_id = f"APP-2026-{counter:04d}"
        application = Application(id=app_id, type=app_type, status="draft")
        self.config.applications[app_id] = application
        self.config.current_application_id = app_id
        if app_type == "admission":
            fields = [
                {"name": "First name", "required": True},
                {"name": "Last name", "required": True},
                {"name": "Email", "required": True},
                {"name": "Phone", "required": True},
                {"name": "Date of birth", "required": True},
                {"name": "Social Security number", "required": True},
                {"name": "High school / GED", "required": True},
                {"name": "Program of study", "required": True, "options": list(PROGRAM_NAME_TO_ID.keys())},
            ]
        else:
            options = list(self.config.scholarship.approved_programs) if self.config.scholarship else []
            fields = [
                {"name": "Name", "required": True},
                {"name": "NECC student ID", "required": True},
                {"name": "Nebraska residency confirmation", "required": True},
                {"name": "First-time/Transfer status", "required": True},
                {"name": "Approved program of study", "required": True, "options": options},
                {"name": "Email", "required": True},
            ]
        return {"application_id": app_id, "type": app_type, "status": "draft", "fields": fields}

    @tool
    def fill_form_field(self, field: str, value: str) -> dict:
        """Populate a field on the currently open application form.

        Args:
            field: Field name from the open application form.
            value: Value to store for the field.

        Returns:
            Dictionary confirming the stored field.
        """
        if self.config.current_application_id is None:
            raise NoFormOpenError("No application form is open.")
        application = self.config.applications[self.config.current_application_id]
        if field not in self._form_field_names(application.type):
            raise UnknownFieldError(f"Unknown field: {field}")
        self._validate_field_value(application.type, field, value)
        application.fields[field] = value
        if application.type == "admission" and field == "Program of study":
            application.program_id = PROGRAM_NAME_TO_ID.get(value)
        elif application.type == "scholarship" and field == "Approved program of study":
            application.program_id = value
        return {"application_id": application.id, "field": field, "value": value, "stored": True}

    @tool
    def submit_application(self) -> dict:
        """Submit the currently open application after all validation has passed.

        Returns:
            Dictionary with the submitted application and next steps.
        """
        if self.config.current_application_id is None:
            raise NoFormOpenError("No application form is open.")
        application = self.config.applications[self.config.current_application_id]
        missing = [f for f in self._form_field_names(application.type) if f not in application.fields]
        if missing:
            raise MissingFieldsError(f"Missing required fields: {', '.join(missing)}")
        if application.type == "scholarship":
            self._check_scholarship_window()
            self._check_scholarship_eligibility(application)
        application.status = "submitted"
        application.submitted_at = self.config.current_time
        if application.type == "admission":
            message = (
                "Your application for admission to Northeast Community College has been submitted. "
                "The application for admission at Northeast is free. Next steps: send your high school transcript to the "
                "Admissions Office at P.O. Box 469, Norfolk, NE 68702-0469 and submit your ACT, SAT, MAP, or ACCUPLACER "
                "scores to the Admissions Office."
            )
        else:
            message = (
                "Your Nebraska Career Scholarship application has been submitted. Scholarship recipients will be notified by "
                "the Northeast Financial Aid Office via email. To maintain eligibility you must maintain a cumulative GPA of "
                "at least 2.000, maintain an enrollment pace of 67% or higher, continue enrollment in an approved program, "
                "and complete a career-related work experience prior to your final semester. Recipients must submit the NE "
                "Career Scholarship Work Experience Summary and NE Career Timesheet Tracker before the start of the final "
                "semester or no final award will be disbursed."
            )
        return {
            "application_id": application.id,
            "type": application.type,
            "status": application.status,
            "submitted_at": application.submitted_at,
            "message": message,
        }


DATABASE_SCHEMA = [
    Link,
    Page,
    Course,
    DealerPartner,
    Program,
    CostOfAttendance,
    Vendor,
    ToolRequirement,
    Contact,
    Scholarship,
    Deadline,
    Application,
    MainModel,
]

TOOL_CLASS = NECCAdmissionsAidResearch
