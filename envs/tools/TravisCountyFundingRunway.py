"""TravisCountyFundingRunway: a bounded read-only web-research environment for
Travis County capital-planning and grant-research workflows.

Agents search and fetch official pages from a 16-page static corpus, read
normalized budget contacts, the CIP calendar, grant programs, and the FEMA FP&S
outline, compare grant programs, build a deadline-sequenced funding runway, and
persist source-cited research notes. No external application is ever submitted.
"""

from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field

from src.utils.decorator import tool

_BASE_UTC = datetime(2026, 2, 20, 9, 0, 0, tzinfo=timezone.utc)

_VALID_CALENDAR_PHASES = {
    "release", "training", "submission", "review", "commissioners_court",
    "public_comment", "adoption", "budget_guidance",
}
_VALID_GRANT_FUNDING_SOURCES = {"federal", "state_administered_federal", "state"}
_VALID_TOPICS = {"budget_contacts", "capital_calendar", "fpns_outline", "grant_programs", "funding_runway"}
_VALID_DIMENSIONS = {"deadline", "funding", "cost_share", "eligibility", "application_system", "priorities", "status"}
_DEFAULT_DIMENSIONS = ["deadline", "funding", "cost_share", "eligibility", "application_system", "priorities", "status"]
_CIP_CUTOFF = "2026-10-30"

_PROGRAM_SHORT_NAMES = {
    "gp-fema-fps-fy2026": "FP&S",
    "gp-tdem-bric-fy2026": "TDEM BRIC",
    "gp-tdem-fma-fy2026": "TDEM FMA",
    "gp-twdb-fif-2026": "FIF",
    "gp-glo-cdbg-mit": "CDBG-MIT",
    "gp-tamfs-rvfd-2026": "RVFD",
}

# Estimated decision points for programs whose dates are labelled as estimated in
# the corpus. Used only by the funding-runway risk analysis; never returned as a
# published date.
_ESTIMATED_DECISION_DATES = {
    "gp-tdem-bric-fy2026": "2027-03-01",
    "gp-tdem-fma-fy2026": "2027-03-15",
    "gp-glo-cdbg-mit": "2027-06-01",
}


def _is_iso_date(value):
    if not isinstance(value, str):
        return False
    try:
        datetime.strptime(value, "%Y-%m-%d")
        return True
    except ValueError:
        return False


# ---------------------------------------------------------------------------
# Static 16-page corpus (raw reconstructed markdown bodies)
# ---------------------------------------------------------------------------
_CORPUS_INDEX = {
    "https://www.traviscountytx.gov/planning-budget": {
        "site": "traviscountytx.gov",
        "title": "Planning and Budget Office – Travis County",
        "last_updated": "2026-01-10",
        "content": (
            "# Planning and Budget Office\n\n"
            "The Travis County Planning and Budget Office (PBO) prepares the county's annual "
            "operating budget, administers the Capital Improvement Program (CIP), and leads "
            "long-range financial planning. The Budget Division supports county departments "
            "through budget analysts assigned to functional portfolios.\n\n"
            "## Functions\n"
            "- Annual budget preparation and adoption\n"
            "- Capital Improvement Program (CIP) for FY2028-FY2032\n"
            "- Grant tracking and special funds\n"
            "- Long-range financial forecasting\n\n"
            "## Contact the Budget Office\n"
            "- Email: budgetoffice@traviscountytx.gov\n"
            "- Phone: 512-854-4xxx\n\n"
            "## Capital planning\n"
            "The fall CIP cycle opens each September with the release of instructions and the "
            "current-year request template. Department capital project requests are due "
            "October 30 at 5:00 p.m. CT through the CIP online portal."
        ),
    },
    "https://www.traviscountytx.gov/planning-budget/directory": {
        "site": "traviscountytx.gov",
        "title": "Planning and Budget Office Directory – Budget Division",
        "last_updated": "2026-01-10",
        "content": (
            "# Planning and Budget Office Directory - Budget Division\n\n"
            "Contact the Budget Division at budgetoffice@traviscountytx.gov or 512-854-4xxx. "
            "Role-based contacts are listed below with their coverage areas.\n\n"
            "| Contact | Coverage |\n"
            "| --- | --- |\n"
            "| Budget Director | Annual budget, CIP, long-range planning |\n"
            "| Deputy Budget Director | Budget calendar, department liaison |\n"
            "| Sr. Budget Analyst - Public Works & TNR | Roads, parks, facilities capital projects |\n"
            "| Sr. Budget Analyst - Emergency Services | EMS, ESDs, fire/EMS grant coordination |\n"
            "| Sr. Budget Analyst - Health & Human Services | HHS department budgets |\n"
            "| Sr. Budget Analyst - Justice & Public Safety | Sheriff, courts, corrections |\n"
            "| CIP Coordinator | CIP request intake, templates, portal |\n"
            "| Budget Analyst - Grants & Special Funds | Grant tracking, fund balance |\n"
            "| Financial Analyst - Long-Range Financial Planning | 10-year financial forecast |\n"
            "| Administrative Coordinator | Front office, calendar, public records |\n\n"
            "## Contact IDs\n"
            "- bc-director - Budget Director\n"
            "- bc-deputy - Deputy Budget Director\n"
            "- bc-sr-pw - Senior Budget Analyst, Public Works & Transportation-Natural Resources\n"
            "- bc-sr-ems - Senior Budget Analyst, Emergency Services\n"
            "- bc-sr-hhs - Senior Budget Analyst, Health & Human Services\n"
            "- bc-sr-jps - Senior Budget Analyst, Justice & Public Safety\n"
            "- bc-cip - CIP Coordinator\n"
            "- bc-grants - Budget Analyst, Grants & Special Funds\n"
            "- bc-lrfp - Financial Analyst, Long-Range Financial Planning\n"
            "- bc-admin - Administrative Coordinator"
        ),
    },
    "https://www.traviscountytx.gov/planning-budget/capital-improvement-program": {
        "site": "traviscountytx.gov",
        "title": "Capital Improvement Program – Travis County Planning and Budget Office",
        "last_updated": "2026-01-12",
        "content": (
            "# Capital Improvement Program\n\n"
            "Travis County's Capital Improvement Program (CIP) plans capital projects across the "
            "FY2028-FY2032 cycle. Departments submit capital project requests through the CIP "
            "online portal using the current-year template.\n\n"
            "## How it works\n"
            "1. CIP instructions and templates are released in September.\n"
            "2. Departments submit requests through the portal by the cutoff.\n"
            "3. The Budget Office completes completeness and cost/benefit reviews.\n"
            "4. A draft CIP is presented to the Commissioners Court.\n"
            "5. A public comment period follows, then adoption.\n\n"
            "## Contact\n"
            "- CIP Coordinator (bc-cip)\n"
            "- budgetoffice@traviscountytx.gov"
        ),
    },
    "https://www.traviscountytx.gov/planning-budget/capital-improvement-program/calendar": {
        "site": "traviscountytx.gov",
        "title": "Capital Improvement Program Calendar – Travis County Planning and Budget Office",
        "last_updated": "2026-01-12",
        "content": (
            "# Capital Improvement Program\n"
            "## FY2028-FY2032 Submission Calendar\n\n"
            "| Date | Event | Phase |\n"
            "| --- | --- | --- |\n"
            "| 2026-09-08 | CIP instructions & templates released | release |\n"
            "| 2026-09-22 | Capital request training workshop (virtual) | training |\n"
            "| 2026-10-01 | CIP request portal opens | submission |\n"
            "| 2026-10-30 | Department capital project requests due (CUTOFF) | submission |\n"
            "| 2026-11-06 | Completeness review; incomplete requests returned | review |\n"
            "| 2026-11-20 | Analyst cost/benefit review and scoring complete | review |\n"
            "| 2026-12-11 | Draft CIP to Commissioners Court work session | commissioners_court |\n"
            "| 2026-12-18 | Public comment period opens (30 days) | public_comment |\n"
            "| 2027-01-22 | Commissioners Court CIP adoption workshop | adoption |\n"
            "| 2027-02-26 | FY2028 budget guidance to departments (CIP incorporated) | budget_guidance |\n\n"
            "Department capital project requests are due **October 30, 2026 at 5:00 p.m. CT**. "
            "Requests are submitted through the CIP online portal using the current-year "
            "template. Late submissions will not be accepted this cycle."
        ),
    },
    "https://www.traviscountytx.gov/planning-budget/capital-improvement-program/submission-guide": {
        "site": "traviscountytx.gov",
        "title": "Capital Improvement Program Submission Guide – Travis County Planning and Budget Office",
        "last_updated": "2026-01-12",
        "content": (
            "# Capital Improvement Program Submission Guide\n\n"
            "## Submission requirements\n"
            "- Portal: CIP online portal\n"
            "- Template: current-year CIP request template\n"
            "- Deadline: October 30, 2026 at 5:00 p.m. CT\n"
            "- Late submission policy: Late submissions are not accepted this cycle; requests "
            "must be resubmitted next cycle.\n\n"
            "## Review steps\n"
            "1. Departments submit via portal\n"
            "2. Completeness review\n"
            "3. Analyst cost/benefit review and scoring\n"
            "4. Draft to Commissioners Court\n"
            "5. Public comment\n"
            "6. Adoption\n\n"
            "Questions should be directed to the CIP Coordinator (bc-cip) or the assigned budget "
            "analyst for the department's portfolio."
        ),
    },
    "https://www.fema.gov/grants/preparedness/fire-grants": {
        "site": "fema.gov",
        "title": "Fire Grants | FEMA",
        "last_updated": "2026-01-15",
        "content": (
            "# Fire Grants\n\n"
            "FEMA's Fire Grants program area provides financial assistance to fire departments "
            "and organizations. The two main grant programs are:\n\n"
            "- **Assistance to Firefighters Grant (AFG)** - supports fire apparatus, equipment, "
            "and training. (The full AFG program is out of scope for the county funding-runway "
            "research; only FP&S is covered in detail.)\n"
            "- **Fire Prevention and Safety (FP&S)** - supports community risk reduction and "
            "firefighter safety research and development.\n\n"
            "Both programs use the FEMA GO system. For help, contact the FEMA Fire Grants help "
            "desk at firegrants@fema.dhs.gov or 1-866-274-0960."
        ),
    },
    "https://www.fema.gov/grants/preparedness/fire-prevention-safety": {
        "site": "fema.gov",
        "title": "Fire Prevention & Safety (FP&S) Grants | FEMA",
        "last_updated": "2026-01-15",
        "content": (
            "# Fire Prevention & Safety (FP&S) Grants\n\n"
            "Fire Prevention and Safety (FP&S) grants support projects that improve fire "
            "prevention and safety. The FY2026 application period is **March 9 - April 8, 2026** "
            "(5:00 p.m. ET) in FEMA GO (go.fema.gov).\n\n"
            "## Activity areas\n"
            "- **fpns - Fire Prevention and Safety Activity**: Community risk reduction projects "
            "such as smoke-alarm installation, fire-safety education, and juvenile-firesetter "
            "intervention. Eligible: fire departments; national, regional, state, local, and "
            "tribal organizations; nonprofit organizations with a documented role in fire "
            "prevention and safety.\n"
            "- **rd - Firefighter Safety Research and Development Activity**: R&D targeting "
            "firefighter health and safety. Eligible: national, regional, state, local, and "
            "tribal organizations; institutions of higher education.\n\n"
            "## Key facts\n"
            "- Total funding: approximately $33,000,000\n"
            "- Award ceilings: $1,000,000 (FP&S) / $1,500,000 (R&D)\n"
            "- Cost share: 0% (no non-federal match required)\n"
            "- Period of performance: up to 24 months\n"
            "- Contact: firegrants@fema.dhs.gov, 1-866-274-0960"
        ),
    },
    "https://www.fema.gov/grants/preparedness/fire-prevention-safety/fy2026-nofo": {
        "site": "fema.gov",
        "title": "FP&S FY2026 Notice of Funding Opportunity | FEMA",
        "last_updated": "2026-01-20",
        "content": (
            "# FP&S FY2026 Notice of Funding Opportunity\n\n"
            "The FY2026 FP&S NOFO opens March 9, 2026 and closes April 8, 2026 at 5:00 p.m. ET. "
            "Applications are submitted through FEMA GO.\n\n"
            "## Application steps\n"
            "1. Register organization in FEMA GO and complete SAM.gov registration\n"
            "2. Draft project narrative and budget against NOFO priorities\n"
            "3. Submit application in FEMA GO by April 8, 2026 at 5:00 p.m. ET\n\n"
            "## Evaluation criteria\n"
            "Relevance, feasibility, impact, budget reasonableness, and scientific merit (for R&D).\n\n"
            "## Priorities\n"
            "High-risk populations; fire death/injury reduction; underserved communities; "
            "wildfire risk education; firefighter health and safety research.\n\n"
            "## Contact\n"
            "FEMA Fire Grants help desk: firegrants@fema.dhs.gov, 1-866-274-0960"
        ),
    },
    "https://www.tdem.texas.gov/preparedness/hazard-mitigation/grants": {
        "site": "tdem.texas.gov",
        "title": "Hazard Mitigation Assistance Grants – TDEM",
        "last_updated": "2026-01-18",
        "content": (
            "# Hazard Mitigation Assistance Grants\n\n"
            "The Texas Division of Emergency Management (TDEM) administers FEMA Hazard Mitigation "
            "Assistance programs for Texas, including Building Resilient Infrastructure and "
            "Communities (BRIC) and Flood Mitigation Assistance (FMA). State subapplication "
            "processes are managed through TDEM; FY2026 NOFOs are expected late 2026, with Texas "
            "subapplication details to be announced. Subapplications are submitted through FEMA GO."
        ),
    },
    "https://www.tdem.texas.gov/preparedness/hazard-mitigation/grants/bric": {
        "site": "tdem.texas.gov",
        "title": "Building Resilient Infrastructure and Communities – TDEM",
        "last_updated": "2026-01-18",
        "content": (
            "# Building Resilient Infrastructure and Communities (BRIC)\n\n"
            "BRIC supports states, local communities, tribes, and territories as they undertake "
            "hazard mitigation projects, reducing the risks they face from disasters and natural "
            "hazards. In Texas, TDEM administers the subapplication process.\n\n"
            "- Status: FY2026 NOFO expected late 2026; Texas subapplication process TBD\n"
            "- Funding source: state-administered federal (FEMA)\n"
            "- Cost share: varies; up to 75% federal cost share under BRIC\n"
            "- Award ceiling: varies by project type (state guidance TBD)\n"
            "- Application system: FEMA GO via TDEM subapplication process\n"
            "- Priorities: mitigation of natural hazard risk; community lifelines; disaster "
            "resilience for disadvantaged communities\n"
            "- Eligible applicants: state and local governments; federally recognized tribes; "
            "certain nonprofit organizations as defined by FEMA"
        ),
    },
    "https://www.tdem.texas.gov/preparedness/hazard-mitigation/grants/fma": {
        "site": "tdem.texas.gov",
        "title": "Flood Mitigation Assistance – TDEM",
        "last_updated": "2026-01-18",
        "content": (
            "# Flood Mitigation Assistance (FMA)\n\n"
            "Flood Mitigation Assistance (FMA) provides funding to reduce or eliminate the "
            "long-term risk of flood damage to structures insured under the National Flood "
            "Insurance Program. TDEM administers the Texas subapplication process.\n\n"
            "- Status: FY2026 NOFO expected late 2026; Texas subapplication process TBD\n"
            "- Funding source: state-administered federal (FEMA)\n"
            "- Cost share: up to 75% federal cost share; 25% non-federal match\n"
            "- Award ceiling: up to $1,000,000 per structure (state guidance TBD)\n"
            "- Application system: FEMA GO via TDEM subapplication process\n"
            "- Priorities: repetitive loss properties; flood risk reduction; community flood "
            "resilience\n"
            "- Eligible applicants: state and local governments; federally recognized tribes"
        ),
    },
    "https://www.twdb.texas.gov/flood/flood-infrastructure-fund/index.asp": {
        "site": "twdb.texas.gov",
        "title": "Flood Infrastructure Fund – Texas Water Development Board",
        "last_updated": "2026-01-22",
        "content": (
            "# Flood Infrastructure Fund (FIF)\n\n"
            "The Texas Water Development Board (TWDB) administers the Flood Infrastructure Fund "
            "(FIF), which provides grants and low- or no-interest loans for flood control, flood "
            "mitigation, and drainage projects.\n\n"
            "## 2026 round\n"
            "- Application window: March 2 - June 30, 2026 (5:00 p.m. local time)\n"
            "- Cost share: Grant up to 75% / 0% loans for disadvantaged communities\n"
            "- Award ceiling: $75,000,000\n"
            "- Application system: TWDB online portal\n"
            "- Priorities: flood risk reduction for disadvantaged communities; regional flood "
            "planning; mitigation of repetitive flood damage\n"
            "- Eligible applicants: political subdivisions, counties, municipalities, water "
            "districts, regional flood planning groups"
        ),
    },
    "https://www.twdb.texas.gov/financial-assistance/index.asp": {
        "site": "twdb.texas.gov",
        "title": "Financial Assistance Programs – Texas Water Development Board",
        "last_updated": "2026-01-22",
        "content": (
            "# Financial Assistance Programs\n\n"
            "The Texas Water Development Board (TWDB) offers financial assistance for water "
            "supply, wastewater, flood control, and flood mitigation projects. Programs include "
            "the Flood Infrastructure Fund (FIF), the State Water Implementation Revenue Fund for "
            "Texas (SWIFT), and the Clean Water State Revolving Fund. Program applications are "
            "submitted through the TWDB online portal. Contact TWDB staff for current funding "
            "rounds and deadlines."
        ),
    },
    "https://www.glo.texas.gov/recovery/grants/cdbg-mit/index.html": {
        "site": "glo.texas.gov",
        "title": "CDBG-Mitigation (CDBG-MIT) – Texas General Land Office",
        "last_updated": "2026-01-25",
        "content": (
            "# CDBG-Mitigation (CDBG-MIT)\n\n"
            "The Texas General Land Office (GLO) administers Community Development Block Grant - "
            "Mitigation (CDBG-MIT) funds allocated by the U.S. Department of Housing and Urban "
            "Development to help communities reduce future disaster risks.\n\n"
            "- Status: No open NOFO (periodic); next allocation not yet announced\n"
            "- Funding source: state-administered federal (HUD)\n"
            "- Cost share: none for planning; project-specific requirements apply\n"
            "- Application system: GLO online system\n"
            "- Priorities: mitigation of disaster impacts; housing and infrastructure resilience; "
            "low- and moderate-income communities\n"
            "- Eligible applicants: counties, municipalities, nonprofit organizations, and "
            "certain regional entities"
        ),
    },
    "https://www.glo.texas.gov/recovery/grants/cdbg-mit/eligibility.html": {
        "site": "glo.texas.gov",
        "title": "CDBG-MIT Eligibility – Texas General Land Office",
        "last_updated": "2026-01-25",
        "content": (
            "# CDBG-MIT Eligibility\n\n"
            "CDBG-Mitigation (CDBG-MIT) funds are available in Texas to counties, municipalities, "
            "nonprofit organizations, and certain regional entities located in areas affected by "
            "major disasters and qualifying for mitigation funds. Eligible activities must "
            "demonstrate a direct benefit to low- and moderate-income communities or address a "
            "critical disaster mitigation need. Applications are submitted through the GLO online "
            "system when a Notice of Funding Opportunity is open."
        ),
    },
    "https://tfsweb.tamu.edu/RuralVFD/": {
        "site": "tfsweb.tamu.edu",
        "title": "Rural Volunteer Fire Department Assistance Program – Texas A&M Forest Service",
        "last_updated": "2026-01-28",
        "content": (
            "# Rural Volunteer Fire Department Assistance Program\n\n"
            "The Texas A&M Forest Service (TAMFS) administers the Rural Volunteer Fire Department "
            "(RVFD) Assistance Program, which provides matching grants to rural volunteer fire "
            "departments for apparatus, equipment, and training.\n\n"
            "## 2026 window\n"
            "- Application window: April 1 - May 15, 2026\n"
            "- Close time: 5:00 p.m. local time\n"
            "- Cost share: cost-share reimbursement (25% match typical)\n"
            "- Application system: TAMFS online application portal\n"
            "- Priorities: fire apparatus and equipment; firefighter training; personal protective "
            "equipment\n"
            "- Eligible applicants: rural volunteer fire departments and rural fire departments "
            "in counties with fewer than 250,000 residents"
        ),
    },
}

_INDEXED_SITES = {meta["site"] for meta in _CORPUS_INDEX.values()}


# ---------------------------------------------------------------------------
# Reference data (static; normalized facts derived from the corpus)
# ---------------------------------------------------------------------------
_BUDGET_CONTACTS_DATA = {
    "bc-director": {
        "contact_id": "bc-director",
        "name": "Budget Director",
        "division": "Planning and Budget Office – Budget Division",
        "coverage": "Annual budget, CIP, long-range planning",
        "email": "budgetoffice@traviscountytx.gov",
        "phone": "512-854-4xxx",
        "responsibilities": "Leads the Budget Division, overseeing the annual county budget, the Capital Improvement Program, and long-range financial planning. Provides policy direction for capital project funding.",
        "source_url": "https://www.traviscountytx.gov/planning-budget/directory",
    },
    "bc-deputy": {
        "contact_id": "bc-deputy",
        "name": "Deputy Budget Director",
        "division": "Planning and Budget Office – Budget Division",
        "coverage": "Budget calendar, department liaison",
        "email": "budgetoffice@traviscountytx.gov",
        "phone": "512-854-4xxx",
        "responsibilities": "Supports the Budget Director and manages the budget calendar and department liaison program. Coordinates submission deadlines across county departments.",
        "source_url": "https://www.traviscountytx.gov/planning-budget/directory",
    },
    "bc-sr-pw": {
        "contact_id": "bc-sr-pw",
        "name": "Senior Budget Analyst, Public Works & Transportation-Natural Resources",
        "division": "Planning and Budget Office – Budget Division",
        "coverage": "Roads, parks, facilities capital projects",
        "email": "budgetoffice@traviscountytx.gov",
        "phone": "512-854-4xxx",
        "responsibilities": "Serves as the budget liaison for road, park, and facility capital projects in the annual CIP process. Reviews cost estimates and funding plans for public works and natural resources portfolios.",
        "source_url": "https://www.traviscountytx.gov/planning-budget/directory",
    },
    "bc-sr-ems": {
        "contact_id": "bc-sr-ems",
        "name": "Senior Budget Analyst, Emergency Services",
        "division": "Planning and Budget Office – Budget Division",
        "coverage": "EMS, ESDs, fire/EMS grant coordination",
        "email": "budgetoffice@traviscountytx.gov",
        "phone": "512-854-4xxx",
        "responsibilities": "Supports emergency services departments and special districts, coordinating fire and EMS grant applications with the county's grant tracking function.",
        "source_url": "https://www.traviscountytx.gov/planning-budget/directory",
    },
    "bc-sr-hhs": {
        "contact_id": "bc-sr-hhs",
        "name": "Senior Budget Analyst, Health & Human Services",
        "division": "Planning and Budget Office – Budget Division",
        "coverage": "HHS department budgets",
        "email": "budgetoffice@traviscountytx.gov",
        "phone": "512-854-4xxx",
        "responsibilities": "Prepares and monitors budgets for health and human services departments, including capital requests for facilities.",
        "source_url": "https://www.traviscountytx.gov/planning-budget/directory",
    },
    "bc-sr-jps": {
        "contact_id": "bc-sr-jps",
        "name": "Senior Budget Analyst, Justice & Public Safety",
        "division": "Planning and Budget Office – Budget Division",
        "coverage": "Sheriff, courts, corrections",
        "email": "budgetoffice@traviscountytx.gov",
        "phone": "512-854-4xxx",
        "responsibilities": "Manages budgets for the Sheriff, courts, and corrections departments, including justice-related capital projects.",
        "source_url": "https://www.traviscountytx.gov/planning-budget/directory",
    },
    "bc-cip": {
        "contact_id": "bc-cip",
        "name": "CIP Coordinator",
        "division": "Planning and Budget Office – Budget Division",
        "coverage": "CIP request intake, templates, portal",
        "email": "budgetoffice@traviscountytx.gov",
        "phone": "512-854-4xxx",
        "responsibilities": "Owns CIP request intake, templates, and the online portal. Runs the fall capital-planning calendar and validates department submissions.",
        "source_url": "https://www.traviscountytx.gov/planning-budget/directory",
    },
    "bc-grants": {
        "contact_id": "bc-grants",
        "name": "Budget Analyst, Grants & Special Funds",
        "division": "Planning and Budget Office – Budget Division",
        "coverage": "Grant tracking, fund balance",
        "email": "budgetoffice@traviscountytx.gov",
        "phone": "512-854-4xxx",
        "responsibilities": "Tracks grant awards, special funds, and fund balance. Advises departments on grant funding that can support capital projects.",
        "source_url": "https://www.traviscountytx.gov/planning-budget/directory",
    },
    "bc-lrfp": {
        "contact_id": "bc-lrfp",
        "name": "Financial Analyst, Long-Range Financial Planning",
        "division": "Planning and Budget Office – Budget Division",
        "coverage": "10-year financial forecast",
        "email": "budgetoffice@traviscountytx.gov",
        "phone": "512-854-4xxx",
        "responsibilities": "Maintains the county's 10-year financial forecast and long-range financial planning models used to set CIP affordability.",
        "source_url": "https://www.traviscountytx.gov/planning-budget/directory",
    },
    "bc-admin": {
        "contact_id": "bc-admin",
        "name": "Administrative Coordinator",
        "division": "Planning and Budget Office – Budget Division",
        "coverage": "Front office, calendar, public records",
        "email": "budgetoffice@traviscountytx.gov",
        "phone": "512-854-4xxx",
        "responsibilities": "Runs the front office, manages the PBO calendar and public records, and schedules CIP training workshops and hearings.",
        "source_url": "https://www.traviscountytx.gov/planning-budget/directory",
    },
}

_CALENDAR_DATA = {
    "cip-2026-release": {
        "entry_id": "cip-2026-release",
        "date": "2026-09-08",
        "time": None,
        "timezone": None,
        "title": "CIP instructions & templates released",
        "phase": "release",
        "is_cutoff": False,
        "description": "CIP instructions and the current-year request template are published for all county departments.",
        "status": "upcoming",
        "source_url": "https://www.traviscountytx.gov/planning-budget/capital-improvement-program/calendar",
    },
    "cip-2026-training": {
        "entry_id": "cip-2026-training",
        "date": "2026-09-22",
        "time": None,
        "timezone": None,
        "title": "Capital request training workshop (virtual)",
        "phase": "training",
        "is_cutoff": False,
        "description": "Virtual training workshop covering the CIP request template, portal workflow, and submission requirements.",
        "status": "upcoming",
        "source_url": "https://www.traviscountytx.gov/planning-budget/capital-improvement-program/calendar",
    },
    "cip-2026-open": {
        "entry_id": "cip-2026-open",
        "date": "2026-10-01",
        "time": None,
        "timezone": None,
        "title": "CIP request portal opens",
        "phase": "submission",
        "is_cutoff": False,
        "description": "The CIP online portal opens for department capital project requests.",
        "status": "upcoming",
        "source_url": "https://www.traviscountytx.gov/planning-budget/capital-improvement-program/calendar",
    },
    "cip-2026-cutoff": {
        "entry_id": "cip-2026-cutoff",
        "date": "2026-10-30",
        "time": "17:00:00",
        "timezone": "CT",
        "title": "Department capital project requests due (CUTOFF)",
        "phase": "submission",
        "is_cutoff": True,
        "description": "Final deadline for department CIP requests via the online portal. Late submissions are not accepted this cycle.",
        "status": "upcoming",
        "source_url": "https://www.traviscountytx.gov/planning-budget/capital-improvement-program/calendar",
    },
    "cip-2026-review1": {
        "entry_id": "cip-2026-review1",
        "date": "2026-11-06",
        "time": None,
        "timezone": None,
        "title": "Completeness review; incomplete requests returned",
        "phase": "review",
        "is_cutoff": False,
        "description": "Budget Office completes a completeness review; incomplete requests are returned to departments for correction.",
        "status": "upcoming",
        "source_url": "https://www.traviscountytx.gov/planning-budget/capital-improvement-program/calendar",
    },
    "cip-2026-review2": {
        "entry_id": "cip-2026-review2",
        "date": "2026-11-20",
        "time": None,
        "timezone": None,
        "title": "Analyst cost/benefit review and scoring complete",
        "phase": "review",
        "is_cutoff": False,
        "description": "Budget analysts complete cost/benefit review and scoring of all submitted capital requests.",
        "status": "upcoming",
        "source_url": "https://www.traviscountytx.gov/planning-budget/capital-improvement-program/calendar",
    },
    "cip-2026-worksession": {
        "entry_id": "cip-2026-worksession",
        "date": "2026-12-11",
        "time": None,
        "timezone": None,
        "title": "Draft CIP to Commissioners Court work session",
        "phase": "commissioners_court",
        "is_cutoff": False,
        "description": "Draft CIP is presented to the Commissioners Court at a work session.",
        "status": "upcoming",
        "source_url": "https://www.traviscountytx.gov/planning-budget/capital-improvement-program/calendar",
    },
    "cip-2026-comment": {
        "entry_id": "cip-2026-comment",
        "date": "2026-12-18",
        "time": None,
        "timezone": None,
        "title": "Public comment period opens (30 days)",
        "phase": "public_comment",
        "is_cutoff": False,
        "description": "Public comment period on the draft CIP opens for 30 days.",
        "status": "upcoming",
        "source_url": "https://www.traviscountytx.gov/planning-budget/capital-improvement-program/calendar",
    },
    "cip-2027-adoption": {
        "entry_id": "cip-2027-adoption",
        "date": "2027-01-22",
        "time": None,
        "timezone": None,
        "title": "Commissioners Court CIP adoption workshop",
        "phase": "adoption",
        "is_cutoff": False,
        "description": "Commissioners Court holds a CIP adoption workshop.",
        "status": "upcoming",
        "source_url": "https://www.traviscountytx.gov/planning-budget/capital-improvement-program/calendar",
    },
    "cip-2027-guidance": {
        "entry_id": "cip-2027-guidance",
        "date": "2027-02-26",
        "time": None,
        "timezone": None,
        "title": "FY2028 budget guidance to departments (CIP incorporated)",
        "phase": "budget_guidance",
        "is_cutoff": False,
        "description": "FY2028 budget guidance incorporating the adopted CIP is issued to departments.",
        "status": "upcoming",
        "source_url": "https://www.traviscountytx.gov/planning-budget/capital-improvement-program/calendar",
    },
}

_GRANT_PROGRAMS_DATA = {
    "gp-fema-fps-fy2026": {
        "program_id": "gp-fema-fps-fy2026",
        "name": "Fire Prevention & Safety (FP&S), FY2026",
        "agency": "FEMA",
        "funding_source": "federal",
        "application_opens": "2026-03-09",
        "application_deadline": "2026-04-08",
        "deadline_note": "5:00 p.m. ET",
        "cost_share": "0% (no non-federal match required)",
        "award_ceiling": "$1,000,000 (FP&S) / $1,500,000 (R&D)",
        "total_funding": "$33,000,000 (patterned on recent FP&S appropriations)",
        "eligibility": [
            "Fire departments",
            "National, regional, state, local, and tribal organizations",
            "Nonprofit organizations with a documented role in fire prevention and safety",
        ],
        "priorities": [
            "High-risk populations",
            "Fire death/injury reduction",
            "Underserved communities",
            "Wildfire risk education",
            "Firefighter health and safety research",
        ],
        "application_system": "FEMA GO (go.fema.gov)",
        "status": "upcoming",
        "canonical_url": "https://www.fema.gov/grants/preparedness/fire-prevention-safety",
        "source_url": "https://www.fema.gov/grants/preparedness/fire-prevention-safety",
    },
    "gp-tdem-bric-fy2026": {
        "program_id": "gp-tdem-bric-fy2026",
        "name": "Building Resilient Infrastructure & Communities, FY2026",
        "agency": "TDEM",
        "funding_source": "state_administered_federal",
        "application_opens": None,
        "application_deadline": None,
        "deadline_note": "NOFO expected late 2026; Texas subapplication process TBD",
        "cost_share": "Varies; up to 75% federal cost share under BRIC",
        "award_ceiling": "Varies by project type (state guidance TBD)",
        "total_funding": "National program varies by annual appropriation",
        "eligibility": [
            "State and local governments",
            "Federally recognized tribes",
            "Certain nonprofit organizations (as defined by FEMA)",
        ],
        "priorities": [
            "Mitigation of natural hazard risk",
            "Community lifelines",
            "Disaster resilience for disadvantaged communities",
        ],
        "application_system": "FEMA GO via TDEM subapplication process",
        "status": "estimated",
        "canonical_url": "https://www.tdem.texas.gov/preparedness/hazard-mitigation/grants/bric",
        "source_url": "https://www.tdem.texas.gov/preparedness/hazard-mitigation/grants/bric",
    },
    "gp-tdem-fma-fy2026": {
        "program_id": "gp-tdem-fma-fy2026",
        "name": "Flood Mitigation Assistance, FY2026",
        "agency": "TDEM",
        "funding_source": "state_administered_federal",
        "application_opens": None,
        "application_deadline": None,
        "deadline_note": "NOFO expected late 2026; Texas subapplication process TBD",
        "cost_share": "Up to 75% federal cost share; 25% non-federal match",
        "award_ceiling": "Up to $1,000,000 per structure (state guidance TBD)",
        "total_funding": "National program varies by annual appropriation",
        "eligibility": [
            "State and local governments",
            "Federally recognized tribes",
        ],
        "priorities": [
            "Repetitive loss properties",
            "Flood risk reduction",
            "Community flood resilience",
        ],
        "application_system": "FEMA GO via TDEM subapplication process",
        "status": "estimated",
        "canonical_url": "https://www.tdem.texas.gov/preparedness/hazard-mitigation/grants/fma",
        "source_url": "https://www.tdem.texas.gov/preparedness/hazard-mitigation/grants/fma",
    },
    "gp-twdb-fif-2026": {
        "program_id": "gp-twdb-fif-2026",
        "name": "Flood Infrastructure Fund, 2026 round",
        "agency": "Texas Water Development Board",
        "funding_source": "state",
        "application_opens": "2026-03-02",
        "application_deadline": "2026-06-30",
        "deadline_note": "5:00 p.m. local time",
        "cost_share": "Grant up to 75% / 0% loans for disadvantaged communities",
        "award_ceiling": "$75,000,000",
        "total_funding": "Approximately $2.0 billion authorized (2026 round funding TBD)",
        "eligibility": [
            "Political subdivisions",
            "Counties",
            "Municipalities",
            "Water districts",
            "Regional flood planning groups",
        ],
        "priorities": [
            "Flood risk reduction for disadvantaged communities",
            "Regional flood planning",
            "Mitigation of repetitive flood damage",
        ],
        "application_system": "TWDB online portal",
        "status": "upcoming",
        "canonical_url": "https://www.twdb.texas.gov/flood/flood-infrastructure-fund/index.asp",
        "source_url": "https://www.twdb.texas.gov/flood/flood-infrastructure-fund/index.asp",
    },
    "gp-glo-cdbg-mit": {
        "program_id": "gp-glo-cdbg-mit",
        "name": "CDBG-Mitigation (CDBG-MIT)",
        "agency": "Texas GLO",
        "funding_source": "state_administered_federal",
        "application_opens": None,
        "application_deadline": None,
        "deadline_note": "No open NOFO (periodic); next allocation not yet announced",
        "cost_share": "None for planning; project-specific requirements apply",
        "award_ceiling": "Varies by allocation",
        "total_funding": "Varies by HUD allocation",
        "eligibility": [
            "Counties",
            "Municipalities",
            "Nonprofit organizations",
            "Certain regional entities",
        ],
        "priorities": [
            "Mitigation of disaster impacts",
            "Housing and infrastructure resilience",
            "Low- and moderate-income communities",
        ],
        "application_system": "GLO online system",
        "status": "estimated",
        "canonical_url": "https://www.glo.texas.gov/recovery/grants/cdbg-mit/index.html",
        "source_url": "https://www.glo.texas.gov/recovery/grants/cdbg-mit/index.html",
    },
    "gp-tamfs-rvfd-2026": {
        "program_id": "gp-tamfs-rvfd-2026",
        "name": "Rural Volunteer Fire Department Assistance Program",
        "agency": "Texas A&M Forest Service",
        "funding_source": "state",
        "application_opens": "2026-04-01",
        "application_deadline": "2026-05-15",
        "deadline_note": "5:00 p.m. local time",
        "cost_share": "Cost-share reimbursement (25% match typical)",
        "award_ceiling": "Varies by equipment and training need",
        "total_funding": "Annual appropriation, e.g. $10,000,000 (varies)",
        "eligibility": [
            "Rural volunteer fire departments",
            "Rural fire departments in counties with fewer than 250,000 residents",
        ],
        "priorities": [
            "Fire apparatus and equipment",
            "Firefighter training",
            "Personal protective equipment",
        ],
        "application_system": "TAMFS online application portal",
        "status": "upcoming",
        "canonical_url": "https://tfsweb.tamu.edu/RuralVFD/",
        "source_url": "https://tfsweb.tamu.edu/RuralVFD/",
    },
}

_FPNS_OUTLINE_DATA = {
    "program_id": "gp-fema-fps-fy2026",
    "activity_areas": [
        {
            "area_id": "fpns",
            "name": "Fire Prevention and Safety Activity",
            "description": "Community risk reduction projects such as smoke-alarm installation, fire-safety education, and juvenile-firesetter intervention.",
            "eligible_applicants": [
                "Fire departments",
                "National, regional, state, local, and tribal organizations",
                "Nonprofit organizations with a documented role in fire prevention and safety",
            ],
        },
        {
            "area_id": "rd",
            "name": "Firefighter Safety Research and Development Activity",
            "description": "Research and development targeting firefighter health and safety.",
            "eligible_applicants": [
                "National, regional, state, local, and tribal organizations",
                "Institutions of higher education",
            ],
        },
    ],
    "application_period": {"opens": "2026-03-09", "closes": "2026-04-08", "close_time": "5:00 p.m. ET"},
    "submission_system": "FEMA GO (go.fema.gov)",
    "total_funding": "$33,000,000 (patterned on recent FP&S appropriations)",
    "award_ceiling": {"fpns": "$1,000,000", "rd": "$1,500,000"},
    "cost_share": "0% (no non-federal match required)",
    "period_of_performance": "Up to 24 months",
    "evaluation_criteria": [
        "Relevance",
        "Feasibility",
        "Impact",
        "Budget reasonableness",
        "Scientific merit (R&D)",
    ],
    "priorities": [
        "High-risk populations",
        "Fire death/injury reduction",
        "Underserved communities",
        "Wildfire risk education",
        "Firefighter health and safety research",
    ],
    "steps": [
        {"step": "1", "detail": "Register organization in FEMA GO and complete SAM.gov registration"},
        {"step": "2", "detail": "Draft project narrative and budget against NOFO priorities"},
        {"step": "3", "detail": "Submit application in FEMA GO by April 8, 2026 at 5:00 p.m. ET"},
    ],
    "contact": {"email": "firegrants@fema.dhs.gov", "phone": "1-866-274-0960"},
    "source_url": "https://www.fema.gov/grants/preparedness/fire-prevention-safety",
}


# ---------------------------------------------------------------------------
# Pydantic database schema
# ---------------------------------------------------------------------------
class BudgetContact(BaseModel):
    """Directory entry for the Travis County Planning & Budget Office (Budget Division)."""
    contact_id: str = Field(..., description="Stable primary key, e.g. bc-sr-pw.")
    name: str = Field(..., description="Role-based title, e.g. Senior Budget Analyst, Public Works & Transportation-Natural Resources.")
    division: str = Field(default="Planning and Budget Office – Budget Division", description="Organizational home.")
    coverage: str = Field(..., description="Department or function portfolio the contact covers.")
    email: str = Field(..., description="Role inbox, e.g. budgetoffice@traviscountytx.gov.")
    phone: str = Field(..., description="Office line in the 512-854-4xxx PBO pattern.")
    responsibilities: str = Field(..., description="One-to-two sentence role summary.")
    source_url: str = Field(..., description="Directory page URL the record was derived from.")


class CalendarEntry(BaseModel):
    """One row of the fall capital-planning calendar for the FY2028-FY2032 CIP cycle."""
    entry_id: str = Field(..., description="Stable primary key, e.g. cip-2026-cutoff.")
    date: str = Field(..., description="Event date in ISO format, e.g. 2026-10-30.")
    time: Optional[str] = Field(default=None, description="Event time when published, e.g. 17:00:00; null otherwise.")
    timezone: Optional[str] = Field(default=None, description="Timezone for the event time, e.g. CT; null when no time is published.")
    title: str = Field(..., description="Event title.")
    phase: str = Field(..., description="One of release, training, submission, review, commissioners_court, public_comment, adoption, budget_guidance.")
    is_cutoff: bool = Field(default=False, description="True for the department submission cutoff row, otherwise false.")
    description: str = Field(..., description="Published event description.")
    status: str = Field(default="upcoming", description="Computed from the fixed clock: upcoming or passed.")
    source_url: str = Field(..., description="CIP calendar page URL.")


class GrantProgram(BaseModel):
    """A Texas-state or federal grant opportunity relevant to the funding runway."""
    program_id: str = Field(..., description="Stable primary key, e.g. gp-fema-fps-fy2026.")
    name: str = Field(..., description="Official program name.")
    agency: str = Field(..., description="Administering agency.")
    funding_source: str = Field(..., description="One of federal, state_administered_federal, state.")
    application_opens: Optional[str] = Field(default=None, description="Published open date in ISO format, or null when estimated or TBD.")
    application_deadline: Optional[str] = Field(default=None, description="Published deadline in ISO format, or null when estimated or TBD.")
    deadline_note: str = Field(..., description="Close-time rule, e.g. 5:00 p.m. ET, or NOFO expected late 2026; Texas subapplication process TBD.")
    cost_share: str = Field(..., description="Published match rule.")
    award_ceiling: Optional[str] = Field(default=None, description="Published max award amount, or null.")
    total_funding: Optional[str] = Field(default=None, description="Published program funding amount, or null.")
    eligibility: List[str] = Field(default_factory=list, description="Published eligible applicant types.")
    priorities: List[str] = Field(default_factory=list, description="Published funding priorities.")
    application_system: str = Field(..., description="Application portal, e.g. FEMA GO, TWDB portal, GLO online system.")
    status: str = Field(default="estimated", description="Computed from the fixed clock: application_open, upcoming, estimated, or closed.")
    canonical_url: str = Field(..., description="Program home page used as the fetch target.")
    source_url: str = Field(..., description="Source page URL the record was derived from.")


class FPnSActivityArea(BaseModel):
    """One FP&S activity area with its eligible applicant types."""
    area_id: str = Field(..., description="Activity area identifier, e.g. fpns or rd.")
    name: str = Field(..., description="Activity area name.")
    description: str = Field(..., description="Description of the activity area.")
    eligible_applicants: List[str] = Field(default_factory=list, description="Eligible applicant types for the activity.")


class FPnSApplicationPeriod(BaseModel):
    """The FP&S FY2026 application window."""
    opens: str = Field(..., description="Application open date (ISO).")
    closes: str = Field(..., description="Application close date (ISO).")
    close_time: str = Field(..., description="Close-time rule, e.g. 5:00 p.m. ET.")


class FPnSAwardCeiling(BaseModel):
    """Per-activity FP&S award ceilings."""
    fpns: str = Field(..., description="Award ceiling for the Fire Prevention and Safety activity.")
    rd: str = Field(..., description="Award ceiling for the Firefighter Safety R&D activity.")


class FPnSStep(BaseModel):
    """One ordered application step."""
    step: str = Field(..., description="Step number as a string.")
    detail: str = Field(..., description="Step detail.")


class FPnSContact(BaseModel):
    """FEMA Fire Grants help desk contact."""
    email: str = Field(..., description="Help desk email.")
    phone: str = Field(..., description="Help desk phone.")


class FPnSOutline(BaseModel):
    """Structured FY2026 FEMA Fire Prevention & Safety application outline."""
    program_id: str = Field(..., description="Always gp-fema-fps-fy2026.")
    activity_areas: List[FPnSActivityArea] = Field(default_factory=list, description="Activity areas with eligible applicants.")
    application_period: FPnSApplicationPeriod = Field(..., description="Application window with close time.")
    submission_system: str = Field(..., description="Application system, e.g. FEMA GO (go.fema.gov).")
    total_funding: str = Field(..., description="Approximate total program funding.")
    award_ceiling: FPnSAwardCeiling = Field(..., description="Per-activity award ceilings.")
    cost_share: str = Field(..., description="Cost-share rule.")
    period_of_performance: str = Field(..., description="Period of performance.")
    evaluation_criteria: List[str] = Field(default_factory=list, description="Evaluation criteria.")
    priorities: List[str] = Field(default_factory=list, description="Published FP&S priorities.")
    steps: List[FPnSStep] = Field(default_factory=list, description="Ordered application steps.")
    contact: FPnSContact = Field(..., description="FEMA Fire Grants help desk.")
    source_url: str = Field(..., description="FEMA FP&S program page URL.")


class Page(BaseModel):
    """A fetched corpus page with markdown content and fetch provenance."""
    url: str = Field(..., description="Indexed page URL, primary key.")
    site: str = Field(..., description="Site domain, e.g. traviscountytx.gov.")
    title: str = Field(..., description="Page title.")
    retrieved_at: str = Field(..., description="Fetch time in ISO UTC, e.g. 2026-02-20T09:01:04Z.")
    content: str = Field(..., description="Reconstructed markdown body of the page.")


class SearchResult(BaseModel):
    """A transient discovery row from web_search."""
    title: str = Field(..., description="Page title.")
    url: str = Field(..., description="Indexed page URL.")
    site: str = Field(..., description="Site domain.")
    snippet: str = Field(..., description="Approximately 200 characters around the best match.")
    last_updated: Optional[str] = Field(default=None, description="Published page update date when available.")


class ResearchNote(BaseModel):
    """A mutable, source-cited research finding persisted for later review."""
    note_id: str = Field(..., description="Generated primary key, e.g. note-9f21.")
    topic: str = Field(..., description="One of budget_contacts, capital_calendar, fpns_outline, grant_programs, funding_runway.")
    grant_program_id: Optional[str] = Field(default=None, description="Required when topic is grant_programs or fpns_outline; null otherwise.")
    finding: str = Field(..., description="The recorded research finding text.")
    source_url: str = Field(..., description="Must have been fetched successfully earlier in the same session.")
    created_at: str = Field(..., description="Creation time in ISO UTC.")


class FundingRunwayEntry(BaseModel):
    """One date-sorted runway entry."""
    date: str = Field(..., description="Event date in ISO format.")
    type: str = Field(..., description="Event type: grant_application or county_calendar.")
    title: str = Field(..., description="Event title.")
    agency: str = Field(..., description="Administering agency.")
    status: str = Field(..., description="Clock-computed status.")
    note: str = Field(..., description="Short note about the event.")


class FundingRunwayGap(BaseModel):
    """A gap, conflict, or funding-timing-risk item in the runway analysis."""
    model_config = ConfigDict(populate_by_name=True)
    from_: str = Field(alias="from", description="Start date of the gap, conflict, or risk window.")
    to: str = Field(..., description="End date of the gap, conflict, or risk window.")
    note: str = Field(..., description="Description of the gap, conflict, or risk.")


class FundingRunway(BaseModel):
    """The derived final deliverable: a deadline-sequenced funding runway."""
    runway_id: str = Field(..., description="Generated runway identifier, e.g. runway-a14c.")
    generated_at: str = Field(..., description="Generation time in ISO UTC.")
    as_of: str = Field(..., description="Fixed environment clock, 2026-02-20T09:00:00-06:00.")
    entries: List[FundingRunwayEntry] = Field(default_factory=list, description="Date-sorted runway entries.")
    gaps: List[FundingRunwayGap] = Field(default_factory=list, description="Gap, conflict, and funding-timing-risk analysis.")
    summary: str = Field(..., description="Written summary of the runway.")


class MainModel(BaseModel):
    """Top-level scenario model holding the complete TravisCountyFundingRunway state."""
    current_time: str = Field(default="2026-02-20T09:00:00-06:00", description="Fixed environment clock (CT); no time-mutation tool exists.")
    fetch_counter: int = Field(default=0, ge=0, description="Monotonic counter used to derive deterministic fetch timestamps.")
    note_counter: int = Field(default=0, ge=0, description="Monotonic counter used to derive deterministic note IDs and timestamps.")
    runway_counter: int = Field(default=0, ge=0, description="Monotonic counter used to derive deterministic runway IDs.")
    fetched_pages: Dict[str, Page] = Field(default_factory=dict, description="Pages fetched successfully this session, keyed by URL.")
    research_notes: Dict[str, ResearchNote] = Field(default_factory=dict, description="Persisted research notes, keyed by note_id.")
    budget_contacts: Dict[str, BudgetContact] = Field(
        default_factory=lambda: {k: BudgetContact(**v) for k, v in _BUDGET_CONTACTS_DATA.items()},
        description="Static PBO directory reference data, keyed by contact_id.",
    )
    calendar_entries: Dict[str, CalendarEntry] = Field(
        default_factory=lambda: {k: CalendarEntry(**v) for k, v in _CALENDAR_DATA.items()},
        description="Static CIP calendar reference data, keyed by entry_id.",
    )
    grant_programs: Dict[str, GrantProgram] = Field(
        default_factory=lambda: {k: GrantProgram(**v) for k, v in _GRANT_PROGRAMS_DATA.items()},
        description="Static grant program reference data, keyed by program_id.",
    )
    fpns_outline: FPnSOutline = Field(
        default_factory=lambda: FPnSOutline(**_FPNS_OUTLINE_DATA),
        description="Static FY2026 FEMA FP&S application outline.",
    )


DATABASE_SCHEMA = [
    BudgetContact,
    CalendarEntry,
    GrantProgram,
    FPnSActivityArea,
    FPnSApplicationPeriod,
    FPnSAwardCeiling,
    FPnSStep,
    FPnSContact,
    FPnSOutline,
    Page,
    SearchResult,
    ResearchNote,
    FundingRunwayEntry,
    FundingRunwayGap,
    FundingRunway,
    MainModel,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------
class TravisCountyFundingRunway:
    """A bounded read-only web-research environment for Travis County capital-planning
    and grant-research. All state lives in self.config."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- deterministic helpers -------------------------------------------------
    @staticmethod
    def _utc(offset_seconds: int) -> str:
        return (_BASE_UTC + timedelta(seconds=offset_seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")

    @staticmethod
    def _generate_id(prefix: str, counter: int) -> str:
        # Deterministic pseudo-hex identifier; unique for the first 65536 counters
        # because multiplying by an odd constant is a permutation mod 2^16.
        n = ((counter + 1) * 0x9E3779B1) & 0xFFFF
        return f"{prefix}-{n:04x}"

    @staticmethod
    def _normalized_site(url: str) -> str:
        try:
            netloc = urlparse(url).netloc.lower()
        except Exception:
            return ""
        return netloc[4:] if netloc.startswith("www.") else netloc

    def _calendar_status(self, entry: CalendarEntry) -> str:
        return "passed" if entry.date < self.config.current_time[:10] else "upcoming"

    def _grant_status(self, program: GrantProgram) -> str:
        clock = self.config.current_time[:10]
        if program.application_deadline is not None and clock >= program.application_deadline:
            return "closed"
        if program.application_opens is not None and program.application_opens > clock:
            return "upcoming"
        if program.application_opens is not None and program.application_deadline is not None:
            return "application_open"
        return "estimated"

    def _grant_program_dict(self, program: GrantProgram) -> dict:
        d = program.model_dump()
        d["status"] = self._grant_status(program)
        return d

    @staticmethod
    def _make_snippet(content: str, tokens: List[str]) -> str:
        content_l = content.lower()
        best = None
        for token in tokens:
            idx = content_l.find(token)
            if idx != -1 and (best is None or idx < best):
                best = idx
        if best is None:
            start = 0
        else:
            start = max(0, best - 60)
        end = min(len(content), start + 200)
        snippet = content[start:end]
        if start > 0:
            snippet = "..." + snippet
        if end < len(content):
            snippet = snippet + "..."
        return snippet

    def _site_suggestions(self, site: str) -> List[dict]:
        pages = [(url, meta) for url, meta in _CORPUS_INDEX.items() if meta["site"] == site]
        pages.sort(key=lambda item: item[0])
        return [{"title": meta["title"], "url": url} for url, meta in pages[:3]]

    def _grant_entry_note(self, program: GrantProgram) -> str:
        parts = []
        if program.cost_share:
            parts.append(program.cost_share)
        if program.application_deadline:
            parts.append(f"closes {program.application_deadline}")
            if program.deadline_note:
                parts.append(program.deadline_note)
        return "; ".join(parts)

    @staticmethod
    def _calendar_entry_note(entry: CalendarEntry) -> str:
        if entry.is_cutoff:
            return "17:00 CT cutoff"
        if entry.time and entry.timezone:
            return f"{entry.time} {entry.timezone}"
        return entry.description

    def _dimension_value(self, program: GrantProgram, dimension: str):
        if dimension == "deadline":
            return program.application_deadline if program.application_deadline else "Estimated/TBD"
        if dimension == "funding":
            return program.total_funding if program.total_funding else "Not published"
        if dimension == "cost_share":
            return program.cost_share
        if dimension == "eligibility":
            return list(program.eligibility)
        if dimension == "application_system":
            return program.application_system
        if dimension == "priorities":
            return list(program.priorities)
        if dimension == "status":
            return self._grant_status(program)
        return None

    def _runway_gaps(self, selected: List[str], include_county_calendar: bool,
                     include_estimated: bool, horizon_end: str) -> List[dict]:
        gaps = []

        # Funding timing risk: close or estimated decision after the CIP cutoff.
        for pid in selected:
            program = self.config.grant_programs[pid]
            if program.application_deadline is not None and program.application_deadline > _CIP_CUTOFF:
                gaps.append({
                    "from": _CIP_CUTOFF,
                    "to": program.application_deadline,
                    "note": f"Funding timing risk: {program.name} closes after the county CIP cutoff ({_CIP_CUTOFF}); the award cannot be known before the CIP ask is locked.",
                })
            elif (program.application_deadline is None
                  and self._grant_status(program) == "estimated"
                  and include_estimated):
                decision = _ESTIMATED_DECISION_DATES.get(pid)
                if decision:
                    gaps.append({
                        "from": _CIP_CUTOFF,
                        "to": decision,
                        "note": f"Funding timing risk: {program.name} is estimated for late 2026; the decision falls after the county CIP cutoff ({_CIP_CUTOFF}), so award timing cannot be confirmed before the CIP ask is locked.",
                    })

        # Overlapping grant application windows (conflicts).
        dated = [
            pid for pid in selected
            if self.config.grant_programs[pid].application_opens and self.config.grant_programs[pid].application_deadline
        ]
        dated.sort()
        for i in range(len(dated)):
            for j in range(i + 1, len(dated)):
                a = self.config.grant_programs[dated[i]]
                b = self.config.grant_programs[dated[j]]
                if a.application_opens <= b.application_deadline and b.application_opens <= a.application_deadline:
                    gaps.append({
                        "from": min(a.application_opens, b.application_opens),
                        "to": max(a.application_deadline, b.application_deadline),
                        "note": f"{a.name} and {b.name} application windows overlap (conflict).",
                    })

        # Deadline gaps greater than 60 days between consecutive included deadlines.
        deadlines = []
        for pid in selected:
            program = self.config.grant_programs[pid]
            if program.application_deadline and program.application_deadline <= horizon_end:
                deadlines.append((program.application_deadline, program.name))
        if include_county_calendar and _CIP_CUTOFF <= horizon_end:
            deadlines.append((_CIP_CUTOFF, "Travis County CIP cutoff"))
        deadlines.sort()
        unique = []
        seen = set()
        for date, name in deadlines:
            if date not in seen:
                seen.add(date)
                unique.append((date, name))
        for i in range(len(unique) - 1):
            date1, name1 = unique[i]
            date2, name2 = unique[i + 1]
            delta = (datetime.strptime(date2, "%Y-%m-%d") - datetime.strptime(date1, "%Y-%m-%d")).days
            if delta > 60:
                gaps.append({
                    "from": date1,
                    "to": date2,
                    "note": f"No grant application window is open between {name1} and {name2} ({delta} days) — award timing for fall 2026 CIP asks should be confirmed with the Budget Office (bc-grants).",
                })

        gaps.sort(key=lambda item: (item["from"], item["to"], item["note"]))
        return gaps

    def _runway_summary(self, selected: List[str], include_county_calendar: bool,
                        include_estimated: bool) -> str:
        windows = []
        estimated = []
        for pid in selected:
            program = self.config.grant_programs[pid]
            if program.application_opens:
                windows.append(program)
            elif include_estimated:
                estimated.append(program)
        windows.sort(key=lambda p: (p.application_opens or "", p.program_id))
        estimated.sort(key=lambda p: p.program_id)

        if windows:
            names = ", ".join(_PROGRAM_SHORT_NAMES.get(p.program_id, p.name) for p in windows)
            lead = f"As of Feb 20, 2026, {len(windows)} grant window{'s' if len(windows) != 1 else ''} open in spring 2026 ({names})"
        else:
            lead = "As of Feb 20, 2026, no grant application windows are open in spring 2026"

        pieces = [lead]
        if estimated:
            est_names = ", ".join(_PROGRAM_SHORT_NAMES.get(p.program_id, p.name) for p in estimated)
            pieces.append(f"followed by {est_names} cycles estimated for late 2026")
        if include_county_calendar:
            pieces.append("county CIP requests are due Oct 30, 2026")
        return "; ".join(pieces) + "."

    # -- tools -----------------------------------------------------------------
    @tool
    def web_search(self, query: str, max_results: int = 10) -> dict:
        """Search the indexed corpus pages by title and content keywords.

        Args:
            query: Search keywords used against page titles and content.
            max_results: Maximum number of SearchResult rows to return.

        Returns:
            Dictionary with the query and result rows, or a refusal.
        """
        if not isinstance(query, str):
            return {"error": "invalid_query_or_no_results", "message": "The query was invalid or no indexed page matched."}
        q = (query or "").strip().lower()
        tokens = [t for t in q.split() if t]
        if not q or not tokens:
            return {"error": "invalid_query_or_no_results", "message": "The query was invalid or no indexed page matched."}

        scored = []
        for url, meta in _CORPUS_INDEX.items():
            title_l = meta["title"].lower()
            content_l = meta["content"].lower()
            title_hits = sum(1 for t in tokens if t in title_l)
            content_hits = sum(1 for t in tokens if t in content_l)
            if title_hits == 0 and content_hits == 0:
                continue
            snippet = self._make_snippet(meta["content"], tokens)
            scored.append((-(title_hits * 10 + content_hits), url, snippet))

        if not scored:
            return {"error": "invalid_query_or_no_results", "message": "The query was invalid or no indexed page matched."}

        scored.sort(key=lambda item: (item[0], item[1]))
        limit = max(0, int(max_results)) if max_results is not None else 10
        results = []
        for _, url, snippet in scored[:limit]:
            meta = _CORPUS_INDEX[url]
            results.append(SearchResult(
                title=meta["title"],
                url=url,
                site=meta["site"],
                snippet=snippet,
                last_updated=meta.get("last_updated"),
            ).model_dump())
        return {"query": query, "results": results}

    @tool
    def fetch_page(self, url: str) -> dict:
        """Fetch an indexed corpus page as markdown and record it as citable.

        Args:
            url: URL of the page to fetch; must be one of the indexed corpus pages.

        Returns:
            Dictionary with the Page fields, or a refusal.
        """
        if not isinstance(url, str):
            return {"error": "url_not_allowed", "message": "The URL is not in the indexed page set."}
        if url in _CORPUS_INDEX:
            if url in self.config.fetched_pages:
                return self.config.fetched_pages[url].model_dump()
            meta = _CORPUS_INDEX[url]
            self.config.fetch_counter += 1
            page = Page(
                url=url,
                site=meta["site"],
                title=meta["title"],
                retrieved_at=self._utc(60 + self.config.fetch_counter),
                content=meta["content"],
            )
            self.config.fetched_pages[url] = page
            return page.model_dump()

        site = self._normalized_site(url)
        if site in _INDEXED_SITES:
            return {
                "error": "page_not_found",
                "message": "The URL is not a known page on the indexed site.",
                "suggestions": self._site_suggestions(site),
            }
        return {"error": "url_not_allowed", "message": "The URL is not in the indexed page set."}

    @tool
    def list_budget_contacts(self, coverage: Optional[str] = None) -> dict:
        """List BudgetContact summaries, optionally filtered by coverage substring.

        Args:
            coverage: Optional substring filter on the coverage field.

        Returns:
            Dictionary with the contacts list.
        """
        contacts = []
        for contact_id in sorted(self.config.budget_contacts.keys()):
            contact = self.config.budget_contacts[contact_id]
            if coverage is not None and coverage.strip().lower() not in contact.coverage.lower():
                continue
            contacts.append({
                "contact_id": contact.contact_id,
                "name": contact.name,
                "coverage": contact.coverage,
            })
        return {"contacts": contacts}

    @tool
    def get_budget_contact(self, contact_id: str) -> dict:
        """Read the full BudgetContact detail for a contact_id.

        Args:
            contact_id: BudgetContact primary key from list_budget_contacts.

        Returns:
            Dictionary with the full contact, or a refusal.
        """
        if not isinstance(contact_id, str):
            return {"error": "unknown_contact", "message": "Unknown contact_id."}
        contact = self.config.budget_contacts.get(contact_id)
        if contact is None:
            return {"error": "unknown_contact", "message": "Unknown contact_id."}
        return contact.model_dump()

    @tool
    def get_capital_planning_calendar(self, phase: Optional[str] = None) -> dict:
        """Read the fall CIP calendar with clock-computed statuses.

        Args:
            phase: Optional filter on the phase enum.

        Returns:
            Dictionary with the cycle, as_of, and entries, or a refusal.
        """
        if phase is not None and (not isinstance(phase, str) or phase not in _VALID_CALENDAR_PHASES):
            return {"error": "unknown_phase", "message": "Unknown phase filter."}

        entries = []
        for entry_id in sorted(self.config.calendar_entries.keys()):
            entry = self.config.calendar_entries[entry_id]
            if phase is not None and entry.phase != phase:
                continue
            entries.append({
                "entry_id": entry.entry_id,
                "date": entry.date,
                "time": entry.time,
                "timezone": entry.timezone,
                "title": entry.title,
                "phase": entry.phase,
                "is_cutoff": entry.is_cutoff,
                "status": self._calendar_status(entry),
                "description": entry.description,
                "source_url": entry.source_url,
            })
        entries.sort(key=lambda item: (item["date"], item["entry_id"]))
        return {
            "cycle": "FY2028–FY2032 Capital Improvement Program",
            "as_of": self.config.current_time,
            "entries": entries,
        }

    @tool
    def get_capital_planning_guide(self) -> dict:
        """Read the department submission requirements narrative.

        Returns:
            Dictionary with the submission guide fields.
        """
        return {
            "cycle": "FY2028–FY2032 Capital Improvement Program",
            "submission_portal": "CIP online portal",
            "template": "Current-year CIP request template",
            "deadline": "2026-10-30 17:00 CT",
            "late_submission_policy": "Late submissions are not accepted this cycle; requests must be resubmitted next cycle.",
            "review_steps": [
                "Departments submit via portal",
                "Completeness review",
                "Analyst cost/benefit review and scoring",
                "Draft to Commissioners Court",
                "Public comment",
                "Adoption",
            ],
            "source_url": "https://www.traviscountytx.gov/planning-budget/capital-improvement-program/submission-guide",
        }

    @tool
    def list_grant_programs(self, funding_source: Optional[str] = None) -> dict:
        """List GrantProgram summaries with clock-computed statuses.

        Args:
            funding_source: Optional filter on the funding_source enum.

        Returns:
            Dictionary with the programs list, or a refusal.
        """
        if funding_source is not None and (not isinstance(funding_source, str) or funding_source not in _VALID_GRANT_FUNDING_SOURCES):
            return {"error": "unknown_funding_source", "message": "Unknown funding_source filter."}

        programs = []
        for program_id in sorted(self.config.grant_programs.keys()):
            program = self.config.grant_programs[program_id]
            if funding_source is not None and program.funding_source != funding_source:
                continue
            programs.append({
                "program_id": program.program_id,
                "name": program.name,
                "agency": program.agency,
                "application_deadline": program.application_deadline,
                "status": self._grant_status(program),
            })
        return {"programs": programs}

    @tool
    def get_grant_program(self, program_id: str) -> dict:
        """Read the full GrantProgram detail for a program_id.

        Args:
            program_id: GrantProgram primary key from list_grant_programs.

        Returns:
            Dictionary with the full program, or a refusal.
        """
        if not isinstance(program_id, str):
            return {"error": "unknown_program", "message": "Unknown program_id."}
        program = self.config.grant_programs.get(program_id)
        if program is None:
            return {"error": "unknown_program", "message": "Unknown program_id."}
        return self._grant_program_dict(program)

    @tool
    def get_fpns_outline(self) -> dict:
        """Read the structured FY2026 FEMA FP&S application outline.

        Returns:
            Dictionary with the FPnSOutline fields.
        """
        return self.config.fpns_outline.model_dump()

    @tool
    def compare_grant_programs(self, program_ids: list, dimensions: Optional[list] = None) -> dict:
        """Build side-by-side rows comparing two or more grant programs.

        Args:
            program_ids: Program IDs to compare; must contain at least two distinct valid values.
            dimensions: Dimension names to include in the comparison rows.

        Returns:
            Dictionary with the comparison rows, or a refusal.
        """
        if (not isinstance(program_ids, list) or len(program_ids) < 2
                or not all(isinstance(pid, str) for pid in program_ids)
                or len(set(program_ids)) < 2):
            return {
                "error": "too_few_programs_or_unknown_program_or_invalid_dimension",
                "message": "Provide at least two valid program_ids and valid dimensions.",
            }
        for program_id in program_ids:
            if program_id not in self.config.grant_programs:
                return {
                    "error": "too_few_programs_or_unknown_program_or_invalid_dimension",
                    "message": "Unknown program_id.",
                }

        dims = list(dimensions) if dimensions is not None else list(_DEFAULT_DIMENSIONS)
        for dimension in dims:
            if dimension not in _VALID_DIMENSIONS:
                return {
                    "error": "too_few_programs_or_unknown_program_or_invalid_dimension",
                    "message": "Invalid dimension.",
                }

        rows = []
        for program_id in program_ids:
            program = self.config.grant_programs[program_id]
            row = {"program_id": program.program_id, "name": program.name}
            for dimension in dims:
                row[dimension] = self._dimension_value(program, dimension)
            rows.append(row)
        return {"program_ids": list(program_ids), "dimensions": dims, "rows": rows}

    @tool
    def build_funding_runway(self, program_ids: Optional[list] = None,
                             include_county_calendar: bool = True,
                             horizon_end: str = "2026-12-31",
                             include_estimated: bool = True) -> dict:
        """Assemble the deadline-sequenced funding runway with statuses, gaps, and a summary.

        Args:
            program_ids: Optional subset of GrantProgram IDs; null means all six.
            include_county_calendar: Whether to include CIP calendar entries in the runway.
            horizon_end: Latest ISO date included in the runway.
            include_estimated: Whether to include estimated-date grant programs.

        Returns:
            Dictionary with the runway entries, gaps, and summary, or a refusal.
        """
        if not _is_iso_date(horizon_end):
            return {
                "error": "unknown_program_or_invalid_horizon",
                "message": "Unknown program_id or an invalid horizon_end was supplied.",
            }

        if program_ids is None:
            selected = sorted(self.config.grant_programs.keys())
        else:
            if not isinstance(program_ids, list) or not all(isinstance(pid, str) for pid in program_ids):
                return {
                    "error": "unknown_program_or_invalid_horizon",
                    "message": "Unknown program_id or an invalid horizon_end was supplied.",
                }
            for program_id in program_ids:
                if program_id not in self.config.grant_programs:
                    return {
                        "error": "unknown_program_or_invalid_horizon",
                        "message": "Unknown program_id or an invalid horizon_end was supplied.",
                    }
            selected = sorted(set(program_ids))

        self.config.runway_counter += 1
        runway_id = self._generate_id("runway", self.config.runway_counter)

        entries = []
        for program_id in selected:
            program = self.config.grant_programs[program_id]
            if program.application_opens and program.application_opens <= horizon_end:
                entries.append(FundingRunwayEntry(
                    date=program.application_opens,
                    type="grant_application",
                    title=f"{program.name} opens",
                    agency=program.agency,
                    status=self._grant_status(program),
                    note=self._grant_entry_note(program),
                ))

        if include_county_calendar:
            for entry_id in sorted(self.config.calendar_entries.keys()):
                entry = self.config.calendar_entries[entry_id]
                if entry.date <= horizon_end:
                    entries.append(FundingRunwayEntry(
                        date=entry.date,
                        type="county_calendar",
                        title=entry.title,
                        agency="Travis County PBO",
                        status=self._calendar_status(entry),
                        note=self._calendar_entry_note(entry),
                    ))

        entries.sort(key=lambda item: (item.date, item.type, item.title))
        gaps = self._runway_gaps(selected, include_county_calendar, include_estimated, horizon_end)
        summary = self._runway_summary(selected, include_county_calendar, include_estimated)

        runway = FundingRunway(
            runway_id=runway_id,
            generated_at=self._utc(240 + self.config.runway_counter),
            as_of=self.config.current_time,
            entries=entries,
            gaps=[FundingRunwayGap(**g) for g in gaps],
            summary=summary,
        )
        return runway.model_dump(by_alias=True)

    @tool
    def save_research_note(self, topic: str, finding: str, source_url: str,
                           grant_program_id: Optional[str] = None) -> dict:
        """Persist a source-cited research finding.

        Args:
            topic: One of budget_contacts, capital_calendar, fpns_outline, grant_programs, funding_runway.
            finding: Text of the research finding.
            source_url: A URL fetched successfully earlier in this session.
            grant_program_id: Required when topic is grant_programs or fpns_outline.

        Returns:
            Dictionary with the saved note, or a refusal.
        """
        if not isinstance(topic, str) or topic not in _VALID_TOPICS:
            return {"error": "invalid_topic", "message": "The topic is not a valid research-note topic."}
        if topic in ("grant_programs", "fpns_outline"):
            if not grant_program_id or grant_program_id not in self.config.grant_programs:
                return {"error": "missing_grant_program", "message": "A valid grant_program_id is required for this topic."}
        if not isinstance(source_url, str) or source_url not in self.config.fetched_pages:
            return {"error": "source_not_fetched", "message": f"Fetch {source_url} before citing it in a note."}

        self.config.note_counter += 1
        note = ResearchNote(
            note_id=self._generate_id("note", self.config.note_counter),
            topic=topic,
            grant_program_id=grant_program_id,
            finding=finding,
            source_url=source_url,
            created_at=self._utc(180 + self.config.note_counter),
        )
        self.config.research_notes[note.note_id] = note
        return note.model_dump()

    @tool
    def list_research_notes(self, topic: Optional[str] = None,
                            grant_program_id: Optional[str] = None) -> dict:
        """List research notes with optional topic and grant_program_id filters.

        Args:
            topic: Optional filter on the topic enum.
            grant_program_id: Optional filter on grant_program_id.

        Returns:
            Dictionary with the notes list, or a refusal.
        """
        if topic is not None and (not isinstance(topic, str) or topic not in _VALID_TOPICS):
            return {"error": "invalid_topic_or_unknown_program", "message": "The topic or grant_program_id filter is invalid."}
        if grant_program_id is not None and (not isinstance(grant_program_id, str) or grant_program_id not in self.config.grant_programs):
            return {"error": "invalid_topic_or_unknown_program", "message": "The topic or grant_program_id filter is invalid."}

        notes = []
        for note_id in sorted(self.config.research_notes.keys()):
            note = self.config.research_notes[note_id]
            if topic is not None and note.topic != topic:
                continue
            if grant_program_id is not None and note.grant_program_id != grant_program_id:
                continue
            notes.append({
                "note_id": note.note_id,
                "topic": note.topic,
                "grant_program_id": note.grant_program_id,
                "source_url": note.source_url,
                "created_at": note.created_at,
            })
        return {"notes": notes}

    @tool
    def get_research_note(self, note_id: str) -> dict:
        """Read one full research note by note_id.

        Args:
            note_id: ResearchNote primary key from save_research_note or list_research_notes.

        Returns:
            Dictionary with the full note, or a refusal.
        """
        if not isinstance(note_id, str):
            return {"error": "unknown_note", "message": "Unknown note_id."}
        note = self.config.research_notes.get(note_id)
        if note is None:
            return {"error": "unknown_note", "message": "Unknown note_id."}
        return note.model_dump()

    @tool
    def delete_research_note(self, note_id: str) -> dict:
        """Remove one research note.

        Args:
            note_id: ResearchNote primary key to remove.

        Returns:
            Dictionary with deletion confirmation, or a refusal.
        """
        if not isinstance(note_id, str) or note_id not in self.config.research_notes:
            return {"error": "unknown_note", "message": "Unknown note_id."}
        del self.config.research_notes[note_id]
        return {"deleted": True, "note_id": note_id}

    @tool
    def clear_research(self) -> dict:
        """Wipe all research notes and return the count removed.

        Returns:
            Dictionary with the number of notes cleared.
        """
        count = len(self.config.research_notes)
        self.config.research_notes = {}
        return {"cleared": count}


TOOL_CLASS = TravisCountyFundingRunway
