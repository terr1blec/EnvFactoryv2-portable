"""CPA Evolution Discipline Research (BAR / ISC / TCP).

A read-only reproduction of the official AICPA/NASBA public data surface for the
Uniform CPA Examination's core-plus-discipline model.  The environment exposes
the six-section registry, the 2026 discipline blueprints (BAR/ISC/TCP), the
quarterly discipline testing windows and rolling core score-release cutoffs,
published pass rates, interest-to-blueprint matching, the Policy on New
Pronouncements, and candidate scoring rules.

All tools are read-only queries.  Every response is derived deterministically
from the state held in ``self.config`` so ``model_dump()`` captures the complete
reference data in full.
"""

import re
from typing import Dict, List, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------


class Testlet(BaseModel):
    """One of the five testlets that make up a CPA Exam section."""

    sequence: int = Field(..., ge=1, le=5, description="Testlet position (1-5)")
    item_type: str = Field(..., description="MCQ or TBS")
    item_count: int = Field(..., ge=0, description="Number of items in the testlet")


class SkillLevel(BaseModel):
    """A skill level tested in a section and its official score-weight range."""

    skill: str = Field(..., description="Skill level name, e.g. Remembering and Understanding")
    weight_min: int = Field(..., ge=0, le=100, description="Minimum score weight percentage")
    weight_max: int = Field(..., ge=0, le=100, description="Maximum score weight percentage")


class PassRate(BaseModel):
    """A published AICPA pass rate for a section and year."""

    section_code: str = Field(..., description="AUD, FAR, REG, BAR, ISC, or TCP")
    year: int = Field(..., ge=2024, le=2027, description="Pass-rate year (2024-2027)")
    rate: float = Field(..., ge=0, description="Published pass-rate percentage, e.g. 43.64")
    note: str = Field(default="", description="Period note, e.g. full year or through Q2")


class Section(BaseModel):
    """One of the six CPA Exam sections and its official structure and scoring."""

    code: str = Field(..., description="AICPA section code: AUD, FAR, REG, BAR, ISC, or TCP")
    name: str = Field(..., description="Full official section name")
    kind: str = Field(..., description="core (AUD/FAR/REG) or discipline (BAR/ISC/TCP)")
    focus: str = Field(..., description="One-line official focus description")
    related_core: Optional[str] = Field(default=None, description="Core section the discipline extends; null for cores")
    duration_minutes: int = Field(default=240, ge=0, description="Exam duration; always 240 for every section")
    mcq_count: int = Field(..., ge=0, description="Official number of scored multiple-choice questions")
    tbs_count: int = Field(..., ge=0, description="Official number of task-based simulations")
    mcq_weight: int = Field(..., ge=0, le=100, description="MCQ score weight; 60 for ISC, 50 otherwise")
    tbs_weight: int = Field(..., ge=0, le=100, description="TBS score weight; 40 for ISC, 50 otherwise")
    testlets: List[Testlet] = Field(default=[], description="Five testlet descriptors")
    skill_levels: List[SkillLevel] = Field(default=[], description="Skill levels tested with score-weight ranges")
    careers: List[str] = Field(default=[], description="Real career roles associated with the section")
    pass_rates: List[PassRate] = Field(default=[], description="Published pass rates for the section")


class TaskStatement(BaseModel):
    """A sample task statement representing what a candidate may be asked to do."""

    id: str = Field(..., description="Stable key, e.g. TCP-I-A-2")
    section_code: str = Field(..., description="Owning discipline code")
    area_code: str = Field(..., description="Blueprint area code")
    group: str = Field(..., description="Full official group name containing the task")
    skill: str = Field(..., description="Skill level tested: R&U, Application, or Analysis for disciplines")
    topic: str = Field(default="", description="Blueprint topic the task supports")
    text: str = Field(..., description="Verbatim sample task statement text")


class ContentGroup(BaseModel):
    """A blueprint group beneath an Area, carrying topics and task statements."""

    section_code: str = Field(..., description="Owning discipline code")
    area_code: str = Field(..., description="Area code the group belongs to")
    name: str = Field(..., description="Official group name")
    topics: List[str] = Field(default=[], description="Blueprint topics under the group; may be empty")
    task_statements: List[TaskStatement] = Field(default=[], description="Sample task statements under the group")


class ContentArea(BaseModel):
    """Top-level blueprint content division (Area) for a discipline."""

    section_code: str = Field(..., description="Owning discipline: BAR, ISC, or TCP")
    area_code: str = Field(..., description="Blueprint area number I, II, III, or IV")
    name: str = Field(..., description="Official area name")
    weight_min: int = Field(..., ge=0, le=100, description="Official minimum score-weight percentage")
    weight_max: int = Field(..., ge=0, le=100, description="Official maximum score-weight percentage")
    groups: List[ContentGroup] = Field(default=[], description="Blueprint groups under the area")


class TestingWindow(BaseModel):
    """An official administration window and its target score release date."""

    year: int = Field(..., ge=2024, le=2027, description="Schedule year")
    section_type: str = Field(..., description="core or discipline")
    window_label: str = Field(..., description="Official human-readable label")
    start_date: str = Field(..., description="ISO date the testing window opens")
    end_date: Optional[str] = Field(default=None, description="ISO date the window closes; null for continuous core testing")
    target_score_release_date: str = Field(..., description="Official target score release date")
    note: Optional[str] = Field(default=None, description="Optional official note")


class ScoreReleaseRow(BaseModel):
    """A core-section rolling score-release cutoff-to-target row."""

    year: int = Field(..., ge=2024, le=2027, description="Schedule year")
    data_file_received_by: str = Field(..., description="ISO cutoff date for AICPA receipt of the exam data file")
    target_score_release_date: str = Field(..., description="ISO target score release date for that cutoff")


class MatchedItem(BaseModel):
    """A blueprint item cited as evidence in an interest match."""

    type: str = Field(..., description="content_area or task")
    area_code: str = Field(..., description="Blueprint area code of the matched item")
    group: str = Field(..., description="Group name (or area name for area-level matches)")
    text: Optional[str] = Field(default=None, description="Verbatim task text when the match is a task")
    terms_matched: List[str] = Field(default=[], description="Synonym-map terms appearing verbatim in the cited phrase")


class InterestMatch(BaseModel):
    """Computed result of matching one interest phrase against one discipline."""

    interest: str = Field(..., description="Input interest phrase")
    discipline_code: str = Field(..., description="BAR, ISC, or TCP")
    match_score: int = Field(..., ge=0, le=100, description="Normalized overlap score from 0 to 100")
    matched_items: List[MatchedItem] = Field(default=[], description="Supporting blueprint items")
    related_note: str = Field(..., description="Interpretation or no-direct-match note")


class PolicyRule(BaseModel):
    """One timing rule from the AICPA Policy on New Pronouncements."""

    subject: str = Field(..., description="Subject of the rule")
    rule: str = Field(..., description="Official timing rule text")


class CandidateRule(BaseModel):
    """One candidate-facing scoring, credit, or score-release rule."""

    rule: str = Field(..., description="Rule identifier, e.g. pass_score")
    value: Union[bool, int, str] = Field(..., description="Rule value")
    note: str = Field(..., description="Explanation of the rule")


# ---------------------------------------------------------------------------
# Static reference-data builders
# ---------------------------------------------------------------------------

_SECTION_ORDER = ["AUD", "FAR", "REG", "BAR", "ISC", "TCP"]

_STOPWORDS = {
    "a", "an", "the", "of", "for", "and", "or", "in", "on", "to", "with",
    "at", "by", "is", "are", "be", "i", "me", "my", "am", "about", "into",
    "it", "vs", "versus", "reporting",
}

_DISCIPLINES = ["BAR", "ISC", "TCP"]

_VALID_SKILLS = ["R&U", "Application", "Analysis"]

_SUPPORTED_YEARS = [2024, 2025, 2026, 2027]

_DOMINANT_SKILL = {
    "BAR": "Application 45-55% / Analysis 30-40%",
    "ISC": "R&U 55-65%",
    "TCP": "Application 55-65%",
}

_AREA_SUMMARY = {
    "BAR": "3 areas (I Business Analysis 40-50%)",
    "ISC": "3 areas (I Info Systems & Data Mgmt 35-45%)",
    "TCP": "4 areas (I Individuals & PFP 30-40%)",
}

_NEXT_DISCIPLINE_WINDOW = "Oct 1-31, 2026 -> Dec 15"


def _tl(sequence: int, item_type: str, item_count: int) -> Testlet:
    return Testlet(sequence=sequence, item_type=item_type, item_count=item_count)


def _pr(section: str, year: int, rate: float, note: str) -> PassRate:
    return PassRate(section_code=section, year=year, rate=rate, note=note)


def _skill(name: str, lo: int, hi: int) -> SkillLevel:
    return SkillLevel(skill=name, weight_min=lo, weight_max=hi)


def build_sections() -> Dict[str, Section]:
    """Return the six-section registry keyed by section code."""
    return {
        "AUD": Section(
            code="AUD",
            name="Auditing and Attestation",
            kind="core",
            focus="Audits, attestation, ethics, professional responsibilities",
            related_core=None,
            duration_minutes=240,
            mcq_count=78,
            tbs_count=7,
            mcq_weight=50,
            tbs_weight=50,
            testlets=[_tl(1, "MCQ", 39), _tl(2, "MCQ", 39), _tl(3, "TBS", 2), _tl(4, "TBS", 3), _tl(5, "TBS", 2)],
            skill_levels=[
                _skill("Remembering and Understanding", 10, 20),
                _skill("Application", 30, 40),
                _skill("Analysis", 35, 45),
                _skill("Evaluation", 5, 15),
            ],
            careers=[],
            pass_rates=[_pr("AUD", 2025, 48.0, "full year")],
        ),
        "FAR": Section(
            code="FAR",
            name="Financial Accounting and Reporting",
            kind="core",
            focus="Financial statements, transactions, and not-for-profit",
            related_core=None,
            duration_minutes=240,
            mcq_count=50,
            tbs_count=7,
            mcq_weight=50,
            tbs_weight=50,
            testlets=[_tl(1, "MCQ", 25), _tl(2, "MCQ", 25), _tl(3, "TBS", 2), _tl(4, "TBS", 3), _tl(5, "TBS", 2)],
            skill_levels=[
                _skill("Remembering and Understanding", 20, 30),
                _skill("Application", 35, 45),
                _skill("Analysis", 25, 35),
            ],
            careers=[],
            pass_rates=[_pr("FAR", 2025, 42.0, "full year")],
        ),
        "REG": Section(
            code="REG",
            name="Taxation and Regulation",
            kind="core",
            focus="Federal tax, business law, professional responsibilities",
            related_core=None,
            duration_minutes=240,
            mcq_count=72,
            tbs_count=8,
            mcq_weight=50,
            tbs_weight=50,
            testlets=[_tl(1, "MCQ", 36), _tl(2, "MCQ", 36), _tl(3, "TBS", 2), _tl(4, "TBS", 3), _tl(5, "TBS", 3)],
            skill_levels=[
                _skill("Remembering and Understanding", 35, 45),
                _skill("Application", 40, 50),
                _skill("Analysis", 10, 20),
            ],
            careers=[],
            pass_rates=[_pr("REG", 2025, 63.0, "full year")],
        ),
        "BAR": Section(
            code="BAR",
            name="Business Analysis and Reporting",
            kind="discipline",
            focus="Financial analysis, technical accounting, accounting for state and local governments, data and reporting",
            related_core="FAR",
            duration_minutes=240,
            mcq_count=50,
            tbs_count=7,
            mcq_weight=50,
            tbs_weight=50,
            testlets=[_tl(1, "MCQ", 25), _tl(2, "MCQ", 25), _tl(3, "TBS", 2), _tl(4, "TBS", 3), _tl(5, "TBS", 2)],
            skill_levels=[
                _skill("Remembering and Understanding", 10, 20),
                _skill("Application", 45, 55),
                _skill("Analysis", 30, 40),
            ],
            careers=[
                "Advisory Services",
                "Financial Analysis & Reporting",
                "Financial Operations",
                "Management (managerial accounting)",
                "Governmental Accounting",
            ],
            pass_rates=[
                _pr("BAR", 2024, 38.08, "full year"),
                _pr("BAR", 2025, 41.94, "full year"),
                _pr("BAR", 2026, 43.64, "through Q2"),
            ],
        ),
        "ISC": Section(
            code="ISC",
            name="Information Systems and Controls",
            kind="discipline",
            focus="IT audit, SOC engagements, data management, security and privacy",
            related_core="AUD",
            duration_minutes=240,
            mcq_count=82,
            tbs_count=6,
            mcq_weight=60,
            tbs_weight=40,
            testlets=[_tl(1, "MCQ", 41), _tl(2, "MCQ", 41), _tl(3, "TBS", 1), _tl(4, "TBS", 3), _tl(5, "TBS", 2)],
            skill_levels=[
                _skill("Remembering and Understanding", 55, 65),
                _skill("Application", 20, 30),
                _skill("Analysis", 10, 20),
            ],
            careers=[
                "System and Organization Controls (SOC)",
                "Advisory Services",
                "Internal Audit",
                "Governance, Risk, and Compliance (GRC)",
                "ERP & Data Management",
            ],
            pass_rates=[
                _pr("ISC", 2024, 58.00, "full year"),
                _pr("ISC", 2025, 67.79, "full year"),
                _pr("ISC", 2026, 67.45, "through Q2"),
            ],
        ),
        "TCP": Section(
            code="TCP",
            name="Tax Compliance and Planning",
            kind="discipline",
            focus="Advanced individual and entity tax compliance and planning",
            related_core="REG",
            duration_minutes=240,
            mcq_count=68,
            tbs_count=7,
            mcq_weight=50,
            tbs_weight=50,
            testlets=[_tl(1, "MCQ", 34), _tl(2, "MCQ", 34), _tl(3, "TBS", 2), _tl(4, "TBS", 3), _tl(5, "TBS", 2)],
            skill_levels=[
                _skill("Remembering and Understanding", 25, 35),
                _skill("Application", 55, 65),
                _skill("Analysis", 5, 15),
            ],
            careers=[
                "Financial Advisor",
                "Tax Consultant",
                "Tax Preparer",
                "Tax Auditor",
                "Wealth Manager",
            ],
            pass_rates=[
                _pr("TCP", 2024, 73.91, "full year"),
                _pr("TCP", 2025, 77.65, "full year"),
                _pr("TCP", 2026, 79.53, "through Q2"),
            ],
        ),
    }


def _task(section: str, area: str, group: str, task_id: str, skill: str, topic: str, text: str) -> TaskStatement:
    return TaskStatement(
        id=task_id,
        section_code=section,
        area_code=area,
        group=group,
        skill=skill,
        topic=topic,
        text=text,
    )


def _group(section: str, area: str, name: str, task_specs: List[tuple]) -> ContentGroup:
    return ContentGroup(
        section_code=section,
        area_code=area,
        name=name,
        topics=[],
        task_statements=[
            _task(section, area, name, task_id, skill, topic, text)
            for (task_id, skill, topic, text) in task_specs
        ],
    )


def _area(section: str, area: str, name: str, lo: int, hi: int, groups: List[ContentGroup]) -> ContentArea:
    return ContentArea(
        section_code=section,
        area_code=area,
        name=name,
        weight_min=lo,
        weight_max=hi,
        groups=groups,
    )


def build_content_areas() -> Dict[str, List[ContentArea]]:
    """Return the CPA Exam Blueprints effective January 1, 2026."""
    bar = [
        _area(
            "BAR", "I", "Business Analysis", 40, 50,
            [
                _group("BAR", "I", "Current period/historical analysis, including the use of data", [
                    ("BAR-I-A-1", "Analysis", "Financial statement analysis",
                     "Interpret financial statement fluctuations and ratios (e.g., profitability, liquidity, solvency, performance)."),
                    ("BAR-I-A-2", "Analysis", "Variance analysis",
                     "Compare current period financial statement accounts to prior periods or the budget and explain variances."),
                    ("BAR-I-A-3", "Application", "Financial statement presentation",
                     "Derive the impact of transactions on the financial statements and notes to the financial statements."),
                ]),
                _group("BAR", "I", "Prospective analysis, including the use of data", [
                    ("BAR-I-B-1", "Analysis", "Forecasting",
                     "Develop forecasts and projections using historical data and assumptions about future conditions."),
                    ("BAR-I-B-2", "Analysis", "Scenario analysis",
                     "Use scenario and sensitivity analysis to evaluate the impact of changes in key assumptions on projected results."),
                ]),
                _group("BAR", "I", "Financial Statement Analysis", [
                    ("BAR-I-C-1", "Application", "Data analytics",
                     "Use outputs (e.g., reports, visualizations) from data analytic techniques to identify patterns, trends, and correlations to explain an entity's results."),
                ]),
                _group("BAR", "I", "Non-financial and Non-GAAP Measures of Performance", [
                    ("BAR-I-D-1", "Application", "Balanced scorecard",
                     "Use a balanced scorecard approach to measure an entity's performance."),
                    ("BAR-I-D-2", "Analysis", "Non-financial and non-GAAP measures",
                     "Interpret non-financial (e.g., customer retention rate, employee turnover, labor productivity rate, ticket response time) and non-GAAP (e.g., EBITDA, free cash flow, core earnings, adjusted net income for non-recurring expenses) measures and analyze specific aspects of an entity's performance and risk profile."),
                ]),
            ],
        ),
        _area(
            "BAR", "II", "Technical Accounting and Reporting", 35, 45,
            [
                _group("BAR", "II", "Indefinite-lived intangible assets, including goodwill", []),
                _group("BAR", "II", "Internally developed software", []),
                _group("BAR", "II", "Revenue recognition", []),
                _group("BAR", "II", "Stock compensation (share-based payments)", []),
                _group("BAR", "II", "Research and development costs", []),
                _group("BAR", "II", "Business combinations", []),
                _group("BAR", "II", "Consolidated financial statements", []),
                _group("BAR", "II", "Derivatives and hedge accounting", []),
                _group("BAR", "II", "Leases", []),
                _group("BAR", "II", "Public company reporting topics", []),
                _group("BAR", "II", "Financial statements of employee benefit plans", []),
            ],
        ),
        _area(
            "BAR", "III", "State and Local Governments", 10, 20,
            [
                _group("BAR", "III", "Format and content of the financial section of the annual comprehensive financial report", []),
                _group("BAR", "III", "Deriving government-wide financial statements and reconciliation requirements", []),
                _group("BAR", "III", "Typical items and specific types of transactions and events: measurement, valuation, calculation and presentation in governmental entity financial statements", []),
            ],
        ),
    ]

    isc = [
        _area(
            "ISC", "I", "Information Systems and Data Management", 35, 45,
            [
                _group("ISC", "I", "Information systems", [
                    ("ISC-I-A-1", "R&U", "Information systems",
                     "Explain the role of information systems in processing transactions and supporting management decisions."),
                    ("ISC-I-A-2", "Analysis", "IT control environment",
                     "Describe the responsibilities of management and the internal control environment for information systems."),
                ]),
                _group("ISC", "I", "Data management", [
                    ("ISC-I-B-1", "R&U", "Data life cycle",
                     "Describe the data life cycle and the processes over data input, processing, and output."),
                    ("ISC-I-B-2", "Application", "Data governance",
                     "Evaluate data management practices, including data quality, data privacy, and data retention."),
                ]),
            ],
        ),
        _area(
            "ISC", "II", "Security, Confidentiality, and Privacy", 35, 45,
            [
                _group("ISC", "II", "Regulations, standards, and frameworks", [
                    ("ISC-II-A-1", "R&U", "Regulations and frameworks",
                     "Identify regulations, standards, and frameworks applicable to security, confidentiality, and privacy."),
                ]),
                _group("ISC", "II", "Security", [
                    ("ISC-II-B-1", "R&U", "Security concepts",
                     "Explain the concepts of information security, including authentication, authorization, and encryption."),
                    ("ISC-II-B-2", "Analysis", "Security risk",
                     "Assess security risks and recommend appropriate safeguards to mitigate identified threats."),
                ]),
                _group("ISC", "II", "Confidentiality and privacy", [
                    ("ISC-II-C-1", "R&U", "Privacy",
                     "Explain the principles of confidentiality and privacy and the protections that apply to personal information."),
                ]),
                _group("ISC", "II", "Incident response", [
                    ("ISC-II-D-1", "Application", "Incident response",
                     "Describe the steps of an incident response plan and the procedures for reporting incidents."),
                ]),
            ],
        ),
        _area(
            "ISC", "III", "Considerations for System and Organization Controls (SOC) Engagements", 15, 25,
            [
                _group("ISC", "III", "Considerations specific to planning and performing a SOC engagement", [
                    ("ISC-III-A-1", "R&U", "Trust Services Criteria",
                     "Explain the purpose of the Trust Services Criteria and its organization (e.g., alignment with the COSO Internal Control \u2013 Integrated Framework, supplemental criteria, common criteria, and additional specific criteria)."),
                    ("ISC-III-A-2", "R&U", "Management assertions",
                     "Identify management assertions specific to the different categories and types (Type 1 and Type 2) of SOC engagements (SOC 1, SOC 2, SOC 3)."),
                    ("ISC-III-A-3", "R&U", "Report users",
                     "Recall the intended users of SOC 1, SOC 2, and SOC 3 reports."),
                    ("ISC-III-A-4", "Application", "Subservice organizations",
                     "Explain the considerations for deciding between, and the use of, the inclusive and carve-out method for subservice organizations and complementary subservice organization controls (CSOCs)."),
                    ("ISC-III-A-5", "Analysis", "Risk assessment",
                     "Perform a risk assessment of the entity's controls to determine the scope and procedures of a SOC engagement."),
                ]),
                _group("ISC", "III", "Considerations specific to reporting on a SOC engagement", [
                    ("ISC-III-B-1", "R&U", "SOC reports",
                     "Identify the elements of SOC 1, SOC 2, and SOC 3 reports and the differences between Type 1 and Type 2 engagements."),
                ]),
            ],
        ),
    ]

    tcp = [
        _area(
            "TCP", "I", "Tax Compliance and Planning for Individuals and Personal Financial Planning", 30, 40,
            [
                _group("TCP", "I", "Individual compliance and tax planning considerations for gross income, adjusted gross income, taxable income, and estimated taxes", [
                    ("TCP-I-A-1", "Application", "Estimated taxes",
                     "Calculate the estimated tax payments required for an individual to avoid underpayment penalties, given a specific planning scenario."),
                    ("TCP-I-A-2", "Application", "Charitable giving",
                     "Calculate the potential tax savings when donating noncash property to a charitable organization, given a specific planning scenario, including identification of the property to be donated to minimize the individual's current-year tax liability."),
                    ("TCP-I-A-3", "R&U", "Equity compensation",
                     "Recall the impact of equity compensation awards on taxable income."),
                    ("TCP-I-A-4", "Analysis", "Year-end planning",
                     "Review an individual's projected income and expenses prior to year-end to determine the tax implications, and provide options to minimize tax liability, given a specific planning scenario."),
                ]),
                _group("TCP", "I", "Compliance for passive activity and at-risk loss limitations (excluding tax credit implications)", []),
                _group("TCP", "I", "Gift taxation compliance and planning", []),
                _group("TCP", "I", "Personal financial planning for individuals", []),
            ],
        ),
        _area(
            "TCP", "II", "Entity Tax Compliance", 30, 40,
            [
                _group("TCP", "II", "C corporations", [
                    ("TCP-II-A-1", "Application", "C corporation tax",
                     "Calculate the taxable income and tax liability of a C corporation, including book-tax differences."),
                ]),
                _group("TCP", "II", "S corporations", [
                    ("TCP-II-B-1", "Application", "S corporation tax",
                     "Determine the tax treatment of an S corporation's income, deductions, and distributions to shareholders."),
                ]),
                _group("TCP", "II", "Partnerships", [
                    ("TCP-II-C-1", "Application", "Partnership tax",
                     "Calculate a partner's distributive share of partnership income and the basis consequences of distributions."),
                ]),
                _group("TCP", "II", "Trusts", [
                    ("TCP-II-D-1", "Application", "Trust taxation",
                     "Compute the taxable income of a trust and the amount of income distributed to beneficiaries."),
                ]),
                _group("TCP", "II", "Tax-exempt organizations", [
                    ("TCP-II-E-1", "R&U", "Tax-exempt organizations",
                     "Identify the requirements for tax-exempt status and the unrelated business income tax (UBIT) consequences."),
                ]),
            ],
        ),
        _area(
            "TCP", "III", "Entity Tax Planning", 10, 20,
            [
                _group("TCP", "III", "Formation and liquidation of business entities", [
                    ("TCP-III-A-1", "Analysis", "Entity formation",
                     "Compare the tax consequences of forming, operating, and liquidating different business entities."),
                ]),
                _group("TCP", "III", "Tax planning for C corporations", [
                    ("TCP-III-B-1", "Analysis", "C corporation planning",
                     "Recommend tax planning strategies for C corporations, including dividend and compensation planning."),
                ]),
                _group("TCP", "III", "Tax planning for S corporations", [
                    ("TCP-III-C-1", "Analysis", "S corporation planning",
                     "Recommend tax planning strategies for S corporation shareholders, including basis and distribution planning."),
                ]),
                _group("TCP", "III", "Tax planning for partnerships", [
                    ("TCP-III-D-1", "Analysis", "Partnership planning",
                     "Recommend tax planning strategies for partners, including guaranteed payments and allocation of income and loss."),
                ]),
            ],
        ),
        _area(
            "TCP", "IV", "Property Transactions (Disposition of Assets)", 10, 20,
            [
                _group("TCP", "IV", "Nontaxable disposition of assets", [
                    ("TCP-IV-A-1", "Application", "Nontaxable exchanges",
                     "Identify the requirements for a nontaxable exchange and calculate the basis of property received."),
                ]),
                _group("TCP", "IV", "Amount and character of gains and losses on asset disposition and the netting process", [
                    ("TCP-IV-B-1", "Application", "Gain and loss characterization",
                     "Calculate the amount and character of gains and losses on the disposition of assets and apply the netting process."),
                ]),
                _group("TCP", "IV", "Related party transactions, including imputed interest", [
                    ("TCP-IV-C-1", "Application", "Related party transactions",
                     "Determine the tax treatment of related party transactions, including the application of imputed interest rules."),
                ]),
            ],
        ),
    ]

    return {"BAR": bar, "ISC": isc, "TCP": tcp}


def _discipline_window(year: int, label: str, start: str, end: str, release: str, note: Optional[str] = None) -> TestingWindow:
    return TestingWindow(
        year=year,
        section_type="discipline",
        window_label=label,
        start_date=start,
        end_date=end,
        target_score_release_date=release,
        note=note,
    )


def build_discipline_windows() -> Dict[int, List[TestingWindow]]:
    """Return the quarterly first-month-of-quarter discipline windows per year."""
    return {
        2024: [
            _discipline_window(2024, "February 6-29, 2024", "2024-02-06", "2024-02-29", "2024-04-09",
                               "At launch, disciplines were offered only Feb 6-29 in Q1."),
            _discipline_window(2024, "April 1-30, 2024", "2024-04-01", "2024-04-30", "2024-06-11"),
            _discipline_window(2024, "July 1-31, 2024", "2024-07-01", "2024-07-31", "2024-09-11"),
            _discipline_window(2024, "October 1-31, 2024", "2024-10-01", "2024-10-31", "2024-12-15"),
        ],
        2025: [
            _discipline_window(2025, "January 1-31, 2025", "2025-01-01", "2025-01-31", "2025-03-16"),
            _discipline_window(2025, "April 1-30, 2025", "2025-04-01", "2025-04-30", "2025-06-09"),
            _discipline_window(2025, "July 1-31, 2025", "2025-07-01", "2025-07-31", "2025-09-11"),
            _discipline_window(2025, "October 1-31, 2025", "2025-10-01", "2025-10-31", "2025-12-15"),
        ],
        2026: [
            _discipline_window(2026, "January 1-31, 2026", "2026-01-01", "2026-01-31", "2026-03-16"),
            _discipline_window(2026, "April 1-30, 2026", "2026-04-01", "2026-04-30", "2026-06-09"),
            _discipline_window(2026, "July 1-31, 2026", "2026-07-01", "2026-07-31", "2026-09-11"),
            _discipline_window(2026, "October 1-31, 2026", "2026-10-01", "2026-10-31", "2026-12-15",
                               "Fall discipline window; the October option to compare against"),
        ],
        2027: [
            _discipline_window(2027, "January 1-31, 2027", "2027-01-01", "2027-01-31", "2027-03-16"),
            _discipline_window(2027, "April 1-30, 2027", "2027-04-01", "2027-04-30", "2027-06-09"),
            _discipline_window(2027, "July 1-31, 2027", "2027-07-01", "2027-07-31", "2027-09-11"),
            _discipline_window(2027, "October 1-31, 2027", "2027-10-01", "2027-10-31", "2027-12-15"),
        ],
    }


def _core_row(year: int, received_by: str, release: str) -> ScoreReleaseRow:
    return ScoreReleaseRow(year=year, data_file_received_by=received_by, target_score_release_date=release)


def build_core_release_rows() -> Dict[int, List[ScoreReleaseRow]]:
    """Return the published rolling core score-release cutoff rows per year."""
    return {
        2024: [],
        2025: [],
        2026: [
            _core_row(2026, "2026-07-23", "2026-08-07"),
            _core_row(2026, "2026-08-15", "2026-08-25"),
            _core_row(2026, "2026-09-07", "2026-09-15"),
            _core_row(2026, "2026-09-30", "2026-10-09"),
            _core_row(2026, "2026-10-23", "2026-11-10"),
            _core_row(2026, "2026-11-15", "2026-11-24"),
            _core_row(2026, "2026-12-08", "2026-12-16"),
            _core_row(2026, "2026-12-31", "2027-01-12"),
        ],
        2027: [
            _core_row(2027, "2027-01-23", "2027-02-09"),
            _core_row(2027, "2027-02-14", "2027-02-23"),
            _core_row(2027, "2027-03-09", "2027-03-17"),
            _core_row(2027, "2027-03-31", "2027-04-09"),
            _core_row(2027, "2027-04-23", "2027-05-11"),
            _core_row(2027, "2027-05-16", "2027-05-25"),
            _core_row(2027, "2027-06-08", "2027-06-16"),
            _core_row(2027, "2027-06-30", "2027-07-13"),
        ],
    }


def build_pass_rates() -> List[PassRate]:
    """Return the full flat pass-rate table, sorted by section then year."""
    rows = [
        _pr("AUD", 2025, 48.0, "full year"),
        _pr("FAR", 2025, 42.0, "full year"),
        _pr("REG", 2025, 63.0, "full year"),
        _pr("BAR", 2024, 38.08, "full year"),
        _pr("BAR", 2025, 41.94, "full year"),
        _pr("BAR", 2026, 43.64, "through Q2"),
        _pr("ISC", 2024, 58.00, "full year"),
        _pr("ISC", 2025, 67.79, "full year"),
        _pr("ISC", 2026, 67.45, "through Q2"),
        _pr("TCP", 2024, 73.91, "full year"),
        _pr("TCP", 2025, 77.65, "full year"),
        _pr("TCP", 2026, 79.53, "through Q2"),
    ]
    rows.sort(key=lambda pr: (pr.section_code, pr.year))
    return rows


def build_policy_rules() -> List[PolicyRule]:
    """Return the AICPA Policy on New Pronouncements timing rules."""
    return [
        PolicyRule(
            subject="Accounting and auditing pronouncements",
            rule="Testable in the later of (1) the first calendar quarter after the earliest mandatory effective date, regardless of entity type, or (2) the first calendar quarter beginning 6 months after issuance.",
        ),
        PolicyRule(
            subject="Internal Revenue Code and federal taxation regulations",
            rule="Testable in the calendar quarter beginning 6 months after the change's effective date or enactment date, whichever is later.",
        ),
        PolicyRule(
            subject="Other federal laws",
            rule="Testable in the calendar quarter beginning 6 months after their effective date.",
        ),
        PolicyRule(
            subject="Uniform acts",
            rule="Testable 1 year after adoption by a simple majority of the jurisdictions.",
        ),
        PolicyRule(
            subject="All other subjects",
            rule="Testable in the later of (1) the first calendar quarter after the earliest mandatory effective date, or (2) 6 months after issuance.",
        ),
        PolicyRule(
            subject="Retirement of old content",
            rule="Once a change becomes eligible for testing, previous content impacted by the change is removed.",
        ),
        PolicyRule(
            subject="Worked example",
            rule="H.R. 1 (One Big Beautiful Bill Act) 2024/2025 provisions are testable in REG and TCP starting July 1, 2026.",
        ),
    ]


def build_candidate_rules() -> List[CandidateRule]:
    """Return candidate-facing scoring, credit, and score-release rules."""
    return [
        CandidateRule(rule="pass_score", value=75, note="Scaled 0-99; 75 does not equal 75% correct."),
        CandidateRule(rule="curved", value=False, note="Performance evaluated against an established standard, not other candidates."),
        CandidateRule(rule="credit_clock", value="30 months", note="Pass all four sections within 30 months of your first section; some states allow up to 3 years."),
        CandidateRule(rule="discipline_credit", value="one", note="Candidates may pass and retain credit for only one Discipline; may switch after a fail or credit expiration."),
        CandidateRule(rule="score_release", value="target dates", note="Based on when the AICPA receives the exam data file from Prometric; test 1-2 days before a cutoff to be safe."),
        CandidateRule(rule="score_notice", value="within ~72 hours", note="Official score notice available after advisory score posts; CPR issued for failed sections."),
    ]


def build_synonym_map() -> Dict[str, List[str]]:
    """Return the documented interest-to-blueprint-phrase synonym map."""
    return {
        "audit analytics": [
            "use of data", "data analytic", "data management", "information systems",
            "SOC", "risk assessment", "controls", "security",
        ],
        "data analytics": [
            "use of data", "data analytic", "data management", "data life cycle",
        ],
        "esg reporting": [
            "non-financial", "public company reporting", "SOC", "Trust Services Criteria", "governance",
        ],
        "sustainability": [
            "non-financial", "public company reporting", "SOC", "Trust Services Criteria", "governance",
        ],
        "it audit": [
            "security", "confidentiality", "privacy", "incident response",
            "regulations, standards, and frameworks",
        ],
        "security": [
            "security", "confidentiality", "privacy", "incident response",
            "regulations, standards, and frameworks",
        ],
        "financial analysis": [
            "financial statement analysis", "ratios", "prospective analysis", "forecasting",
        ],
        "tax planning": [
            "tax planning", "estimated taxes", "formation and liquidation", "gains and losses",
        ],
    }


class CpaEvolutionScenario(BaseModel):
    """Top-level scenario model holding the complete CPA Evolution research state."""

    sections: Dict[str, Section] = Field(default_factory=build_sections, description="Six-section registry keyed by code")
    content_areas: Dict[str, List[ContentArea]] = Field(default_factory=build_content_areas, description="2026 blueprint by discipline")
    discipline_windows: Dict[int, List[TestingWindow]] = Field(default_factory=build_discipline_windows, description="Discipline testing windows by year")
    core_release_rows: Dict[int, List[ScoreReleaseRow]] = Field(default_factory=build_core_release_rows, description="Core score-release cutoff rows by year")
    pass_rates: List[PassRate] = Field(default_factory=build_pass_rates, description="Flat pass-rate table")
    policy_rules: List[PolicyRule] = Field(default_factory=build_policy_rules, description="Policy on New Pronouncements rules")
    candidate_rules: List[CandidateRule] = Field(default_factory=build_candidate_rules, description="Candidate scoring and credit rules")
    synonym_map: Dict[str, List[str]] = Field(default_factory=build_synonym_map, description="Interest-to-blueprint-phrase synonym map")


DATABASE_SCHEMA = [
    Testlet,
    SkillLevel,
    PassRate,
    Section,
    TaskStatement,
    ContentGroup,
    ContentArea,
    TestingWindow,
    ScoreReleaseRow,
    MatchedItem,
    InterestMatch,
    PolicyRule,
    CandidateRule,
    CpaEvolutionScenario,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------


class CpaEvolutionResearch:
    """Read-only research environment over the official AICPA/NASBA data surface."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = CpaEvolutionScenario(**config)

    # -- helpers ------------------------------------------------------------

    @staticmethod
    def _error(code: str, message: str, **extras) -> dict:
        payload = {"code": code, "message": message}
        payload.update(extras)
        return {"error": payload}

    def _valid_areas(self, code: str) -> List[str]:
        return [a.area_code for a in self.config.content_areas.get(code, [])]

    def _discipline_response(self, year: int) -> dict:
        windows = self.config.discipline_windows.get(year, [])
        return {
            "year": year,
            "section_type": "discipline",
            "note": "Discipline sections are administered in the first month of each quarter; scores released about six weeks after each window closes.",
            "windows": [w.model_dump(exclude_none=True) for w in windows],
        }

    def _core_response(self, year: int) -> dict:
        rows = self.config.core_release_rows.get(year, [])
        note = (
            "Continuous testing — Core sections can be scheduled at any time of the year; "
            "target release depends on when the AICPA receives your exam data file from "
            "Prometric. Testing on a cutoff date does not guarantee inclusion in that release."
        )
        if not rows:
            note += " No cutoff rows are published for this year in the environment dataset."
        return {
            "year": year,
            "section_type": "core",
            "note": note,
            "rows": [r.model_dump() for r in rows],
        }

    def _validate_year(self, year: int) -> Optional[dict]:
        if year not in _SUPPORTED_YEARS:
            return self._error("UNSUPPORTED_YEAR", "Year must be between 2024 and 2027.", supported_years=_SUPPORTED_YEARS)
        return None

    @staticmethod
    def _raw_tokens(interest: str) -> List[str]:
        low = interest.lower()
        tokens = re.split(r"[^a-z0-9]+", low)
        return [t for t in tokens if t and t not in _STOPWORDS]

    @staticmethod
    def _key_matches(key: str, low_interest: str) -> bool:
        key_norm = re.sub(r"[^a-z0-9]+", " ", key).strip()
        key_tokens = key_norm.split()
        interest_tokens = re.sub(r"[^a-z0-9]+", " ", low_interest).strip().split()
        if key_norm in low_interest:
            return True
        if low_interest in key_norm:
            return True
        if set(key_tokens) <= set(interest_tokens):
            return True
        if set(interest_tokens) <= set(key_tokens):
            return True
        return False

    def _build_search_terms(self, interest: str) -> List[str]:
        """Deterministic ordered list of raw tokens plus synonym-map expansions."""
        low = interest.lower()
        terms: List[str] = []
        seen = set()
        for token in self._raw_tokens(interest):
            if token not in seen:
                seen.add(token)
                terms.append(token)
        for key, exps in self.config.synonym_map.items():
            if self._key_matches(key, low):
                for exp in exps:
                    e = exp.lower()
                    if e not in seen:
                        seen.add(e)
                        terms.append(e)
        return terms

    def _match_discipline(self, interest: str, code: str, search_terms: List[str]):
        order = {t: i for i, t in enumerate(search_terms)}
        items: List[MatchedItem] = []
        raw = 0
        for area in self.config.content_areas.get(code, []):
            for group in area.groups:
                group_lower = group.name.lower()
                name_terms = [t for t in search_terms if t in group_lower]
                task_terms = set()
                task_items = []
                for task in group.task_statements:
                    text_lower = task.text.lower()
                    t_terms = [t for t in search_terms if t in text_lower]
                    if t_terms:
                        task_terms.update(t_terms)
                        task_items.append((task, t_terms))
                task_only = task_terms - set(name_terms)
                if name_terms or task_terms:
                    raw += 30 * len(name_terms) + 10 * len(task_only)
                    if name_terms:
                        items.append(MatchedItem(
                            type="content_area",
                            area_code=area.area_code,
                            group=group.name,
                            text=None,
                            terms_matched=sorted(name_terms, key=lambda t: order.get(t, 0)),
                        ))
                    for task, t_terms in task_items:
                        items.append(MatchedItem(
                            type="task",
                            area_code=area.area_code,
                            group=group.name,
                            text=task.text,
                            terms_matched=sorted(t_terms, key=lambda t: order.get(t, 0)),
                        ))
        score = 0 if raw == 0 else round(100 * raw / (raw + 35))
        score = max(0, min(100, score))
        return items, score

    def _related_note(self, interest: str, code: str, items: List[MatchedItem]) -> str:
        low = interest.lower()
        is_esg = ("esg" in low) or ("sustainab" in low)
        is_audit_analytics = ("audit" in low) and ("analytics" in low)
        is_data_analytics = ("data analytics" in low) or (("data" in low) and ("analytics" in low))
        is_security = ("security" in low) or ("it audit" in low)
        is_tax = "tax" in low

        if items:
            # Grounded matches exist, so the note always explains the surfaced
            # content and never reports a "no meaningful overlap" outcome.
            if is_esg:
                if code == "ISC":
                    return ("No direct match for 'ESG' or 'sustainability' in blueprint text. Related content: "
                            "the AICPA's SOC for Sustainability applies the Trust Services Criteria to "
                            "sustainability/ESG reporting, tested in ISC Area III.")
                if code == "BAR":
                    return ("BAR Area II 'Public company reporting topics' is where SEC-type disclosure matters, "
                            "including ESG-related reporting, would surface; no explicit ESG topic in the blueprint.")
            if is_audit_analytics:
                if code == "ISC":
                    return "ISC builds on AUD and is the closest fit to audit analytics (IT audit, data management, SOC engagements)."
                if code == "BAR":
                    return "BAR emphasizes data analytics for financial analysis and reporting."
            if is_data_analytics:
                if code == "ISC":
                    return "ISC Area I covers data management and information systems, directly supporting data analytics."
                if code == "BAR":
                    return "BAR Area I emphasizes the use of data and data analytic techniques for financial analysis and reporting."
            if is_security:
                if code == "ISC":
                    return "ISC Area II covers security, confidentiality, privacy, and incident response; ISC is the closest fit to this interest."
                if code == "BAR":
                    return "BAR includes control-adjacent financial analysis content but is not security-focused."
            if is_tax:
                if code == "TCP":
                    return "TCP is built around tax compliance and planning and is the closest fit to this interest."
                if code == "BAR":
                    return "BAR includes financial reporting content that overlaps with tax-related analysis but is not tax-focused."
            return f"Related blueprint content surfaced for '{interest}' in {code}."
        else:
            # No grounded matches: explicitly report the absence of a direct
            # match and, where the synonym map links content, present it only
            # as related (never as a grounded blueprint occurrence).
            if is_esg:
                return "No direct match and no related content."
            if is_audit_analytics:
                if code == "TCP":
                    return ("No direct match for this interest in TCP blueprint text; related audit analytics "
                            "content from the synonym map is tested in ISC.")
                if code == "BAR":
                    return ("No direct match for this interest in BAR blueprint text; related audit analytics "
                            "content from the synonym map is tested in ISC and BAR Area I.")
            if is_data_analytics:
                if code == "TCP":
                    return "No direct match for this interest in TCP blueprint text; no meaningful overlap with data analytics."
            if is_security:
                if code == "BAR":
                    return ("No direct match for this interest in BAR blueprint text. The synonym map links "
                            "security, confidentiality, privacy, and incident response content, which is tested "
                            "in ISC, not BAR.")
                if code == "TCP":
                    return ("No direct match for this interest in TCP blueprint text. The synonym map links "
                            "security, confidentiality, privacy, and incident response content, which is tested "
                            "in ISC, not TCP.")
            if is_tax:
                if code == "ISC":
                    return "No direct match for this interest in ISC blueprint text; no meaningful overlap with tax content."
            return "No direct match and no related content."

    # -- tools --------------------------------------------------------------

    @tool
    def list_sections(self) -> dict:
        """List the six CPA Exam sections with core/discipline kind and item counts.

        Args:
            None.

        Returns:
            Dictionary with a sections array ordered AUD, FAR, REG, BAR, ISC, TCP.
        """
        return {
            "sections": [
                {
                    "code": s.code,
                    "name": s.name,
                    "kind": s.kind,
                    "related_core": s.related_core,
                    "mcq_count": s.mcq_count,
                    "tbs_count": s.tbs_count,
                }
                for s in (self.config.sections[c] for c in _SECTION_ORDER)
            ]
        }

    @tool
    def get_section(self, code: str) -> dict:
        """Return the full profile for one CPA Exam section.

        Args:
            code: AICPA section code (AUD, FAR, REG, BAR, ISC, or TCP).

        Returns:
            Dictionary with the section's structure, scoring, skills, careers,
            and pass rates, or an INVALID_SECTION refusal.
        """
        if code not in self.config.sections:
            return self._error("INVALID_SECTION", "No such CPA Exam section.", valid_codes=_SECTION_ORDER)
        s = self.config.sections[code]
        return {
            "code": s.code,
            "name": s.name,
            "kind": s.kind,
            "related_core": s.related_core,
            "focus": s.focus,
            "duration_minutes": s.duration_minutes,
            "mcq_count": s.mcq_count,
            "tbs_count": s.tbs_count,
            "mcq_weight": s.mcq_weight,
            "tbs_weight": s.tbs_weight,
            "testlets": [t.model_dump() for t in s.testlets],
            "skill_levels": [sl.model_dump() for sl in s.skill_levels],
            "careers": list(s.careers),
            "pass_rates": [pr.model_dump() for pr in s.pass_rates],
        }

    @tool
    def get_content_areas(self, code: str) -> dict:
        """Return the 2026 blueprint Areas and Groups for a discipline.

        Args:
            code: Discipline code (BAR, ISC, or TCP).

        Returns:
            Dictionary with the discipline's content areas and group names, or an
            INVALID_SECTION refusal for core or unknown codes.
        """
        if code not in self.config.content_areas:
            return self._error(
                "INVALID_SECTION",
                "Content areas are defined only for discipline sections BAR, ISC, and TCP.",
                valid_codes=_DISCIPLINES,
            )
        return {
            "section_code": code,
            "content_areas": [
                {
                    "area_code": a.area_code,
                    "name": a.name,
                    "weight_min": a.weight_min,
                    "weight_max": a.weight_max,
                    "groups": [{"name": g.name} for g in a.groups],
                }
                for a in self.config.content_areas[code]
            ],
        }

    @tool
    def get_task_statements(
        self,
        code: str,
        area: Optional[str] = None,
        group: Optional[str] = None,
        skill: Optional[str] = None,
        keyword: Optional[str] = None,
    ) -> dict:
        """Filter the discipline blueprint's sample task statements.

        Args:
            code: Discipline code (BAR, ISC, or TCP).
            area: Optional area code filter, e.g. I.
            group: Optional exact official group name filter.
            skill: Optional skill filter: R&U, Application, or Analysis.
            keyword: Optional case-insensitive filter over task text and topic.

        Returns:
            Dictionary with the matching tasks and a count; an empty result is a
            normal success.  Refuses INVALID_SECTION, INVALID_AREA, or
            INVALID_SKILL for invalid inputs.
        """
        if code not in self.config.content_areas:
            return self._error(
                "INVALID_SECTION",
                "Content areas are defined only for discipline sections BAR, ISC, and TCP.",
                valid_codes=_DISCIPLINES,
            )
        valid_areas = self._valid_areas(code)
        if area is not None and area not in valid_areas:
            return self._error("INVALID_AREA", "Area code is not valid for this discipline.", valid_areas=valid_areas)
        if skill is not None and skill not in _VALID_SKILLS:
            return self._error(
                "INVALID_SKILL",
                "Disciplines test only R&U, Application, and Analysis.",
                valid_skills=_VALID_SKILLS,
            )

        tasks = []
        for a in self.config.content_areas[code]:
            if area is not None and a.area_code != area:
                continue
            for g in a.groups:
                if group is not None and g.name.lower() != group.lower():
                    continue
                for t in g.task_statements:
                    if skill is not None and t.skill != skill:
                        continue
                    if keyword:
                        kw = keyword.lower()
                        if kw not in t.text.lower() and kw not in t.topic.lower():
                            continue
                    tasks.append(t)
        return {
            "section_code": code,
            "area_code": area,
            "count": len(tasks),
            "tasks": [
                {"id": t.id, "group": t.group, "skill": t.skill, "topic": t.topic, "text": t.text}
                for t in tasks
            ],
        }

    @tool
    def search_blueprint(self, query: str, code: Optional[str] = None, area: Optional[str] = None) -> dict:
        """Full-text search over the discipline blueprint content.

        Args:
            query: Search phrase to match against blueprint text.
            code: Optional discipline code to restrict the search.
            area: Optional area code to restrict the search.

        Returns:
            Dictionary with ranked hits carrying type, location, text, and
            matched terms, or a NO_MATCH refusal when nothing matches.
        """
        if not query or not query.strip():
            return self._error("NO_MATCH", "No blueprint content matched the request.")
        if code is not None and code not in self.config.content_areas:
            return self._error(
                "INVALID_SECTION",
                "Content areas are defined only for discipline sections BAR, ISC, and TCP.",
                valid_codes=_DISCIPLINES,
            )
        if code is not None and area is not None and area not in self._valid_areas(code):
            return self._error("INVALID_AREA", "Area code is not valid for this discipline.", valid_areas=self._valid_areas(code))
        if code is None and area is not None and area not in ["I", "II", "III", "IV"]:
            return self._error("INVALID_AREA", "Area code must be I, II, III, or IV.", valid_areas=["I", "II", "III", "IV"])

        terms = []
        seen = set()
        for t in re.split(r"[^a-z0-9]+", query.lower()):
            if t and t not in seen:
                seen.add(t)
                terms.append(t)
        if not terms:
            return self._error("NO_MATCH", "No blueprint content matched the request.")

        hits = []
        type_rank = {"task": 0, "group": 1, "area": 2}
        for sec_code, areas in self.config.content_areas.items():
            if code is not None and sec_code != code:
                continue
            for a in areas:
                if area is not None and a.area_code != area:
                    continue
                area_terms = [t for t in terms if t in a.name.lower()]
                if area_terms:
                    hits.append({
                        "type": "area",
                        "section_code": sec_code,
                        "area_code": a.area_code,
                        "group": a.name,
                        "text": a.name,
                        "terms_matched": area_terms,
                    })
                for g in a.groups:
                    group_terms = [t for t in terms if t in g.name.lower()]
                    if group_terms:
                        hits.append({
                            "type": "group",
                            "section_code": sec_code,
                            "area_code": a.area_code,
                            "group": g.name,
                            "text": g.name,
                            "terms_matched": group_terms,
                        })
                    for task in g.task_statements:
                        task_terms = [t for t in terms if t in task.text.lower()]
                        if task_terms:
                            hits.append({
                                "type": "task",
                                "section_code": sec_code,
                                "area_code": a.area_code,
                                "group": g.name,
                                "text": task.text,
                                "terms_matched": task_terms,
                            })

        if not hits:
            return self._error("NO_MATCH", "No blueprint content matched the request.")

        hits.sort(key=lambda h: (
            -len(h["terms_matched"]),
            type_rank.get(h["type"], 9),
            h["section_code"],
            h["area_code"],
            h["text"],
        ))
        return {"query": query, "total": len(hits), "hits": hits}

    @tool
    def compare_sections(self, codes: list, include_score_release: bool = False) -> dict:
        """Compare 2-3 disciplines side by side for the discipline-selection decision.

        Args:
            codes: Two or three discipline codes, e.g. [BAR, ISC, TCP].
            include_score_release: Whether to append the full quarterly TestingWindow list.

        Returns:
            Dictionary with a comparison array keyed by each discipline code and,
            optionally, a score_release section.
        """
        if not isinstance(codes, list):
            codes = [codes]
        codes = [c for c in codes if c]
        deduped = []
        for c in codes:
            if c not in deduped:
                deduped.append(c)
        codes = deduped
        if len(codes) < 2 or len(codes) > 3 or any(c not in self.config.content_areas for c in codes):
            return self._error(
                "INVALID_SECTION",
                "compare_sections requires 2-3 discipline codes.",
                valid_codes=_DISCIPLINES,
            )

        rows = []
        rows.append({"field": "Related core", "values": {c: self.config.sections[c].related_core for c in codes}})
        rows.append({
            "field": "Item types",
            "values": {c: f"{self.config.sections[c].mcq_count} MCQ / {self.config.sections[c].tbs_count} TBS" for c in codes},
        })
        rows.append({
            "field": "Score weighting",
            "values": {
                c: "60/40 (MCQ/TBS)" if self.config.sections[c].mcq_weight == 60 else "50/50"
                for c in codes
            },
        })
        rows.append({"field": "Dominant skill", "values": {c: _DOMINANT_SKILL[c] for c in codes}})
        rows.append({"field": "Content areas", "values": {c: _AREA_SUMMARY[c] for c in codes}})

        def _pass_rate_str(code: str, year: int) -> str:
            for pr in self.config.sections[code].pass_rates:
                if pr.year == year:
                    return f"{pr.rate}%"
            return "n/a"

        rows.append({"field": "2025 pass rate", "values": {c: _pass_rate_str(c, 2025) for c in codes}})
        rows.append({"field": "2026 pass rate (through Q2)", "values": {c: _pass_rate_str(c, 2026) for c in codes}})
        rows.append({"field": "Careers", "values": {c: "; ".join(self.config.sections[c].careers) for c in codes}})
        rows.append({"field": "Next discipline window", "values": {c: _NEXT_DISCIPLINE_WINDOW for c in codes}})

        result = {"comparison": rows}
        if include_score_release:
            windows = self.config.discipline_windows.get(2026, [])
            result["score_release"] = {
                c: [w.model_dump(exclude_none=True) for w in windows]
                for c in codes
            }
        return result

    @tool
    def get_testing_windows(self, year: int = 2026, section_type: str = "discipline") -> dict:
        """Return the official administration windows for discipline or core testing.

        Args:
            year: Schedule year (2024-2027).
            section_type: discipline or core.

        Returns:
            Dictionary with the quarterly discipline windows or the continuous
            core notice with rolling release rows.
        """
        err = self._validate_year(year)
        if err:
            return err
        if section_type not in ("discipline", "core"):
            return self._error(
                "INVALID_SECTION",
                "section_type must be 'discipline' or 'core'.",
                valid_types=["discipline", "core"],
            )
        if section_type == "discipline":
            return self._discipline_response(year)
        return self._core_response(year)

    @tool
    def get_score_release_schedule(self, year: int = 2026, section_type: str = "core") -> dict:
        """Return the raw cutoff-to-target score-release table.

        Args:
            year: Schedule year (2024-2027).
            section_type: core or discipline.

        Returns:
            Dictionary with the core ScoreReleaseRow rows or the discipline
            TestingWindow list for the requested year.
        """
        err = self._validate_year(year)
        if err:
            return err
        if section_type not in ("discipline", "core"):
            return self._error(
                "INVALID_SECTION",
                "section_type must be 'discipline' or 'core'.",
                valid_types=["discipline", "core"],
            )
        if section_type == "discipline":
            return self._discipline_response(year)
        return self._core_response(year)

    @tool
    def match_interests(self, interests: list, codes: Optional[list] = None) -> dict:
        """Match interest phrases against each discipline's 2026 blueprint.

        Args:
            interests: Interest phrases to match, e.g. audit analytics.
            codes: Discipline codes to compare against; defaults to all three.

        Returns:
            Dictionary with per-interest InterestMatch results, honestly reporting
            when an interest has no blueprint occurrence.
        """
        if codes is None or not codes:
            codes = list(_DISCIPLINES)
        elif not isinstance(codes, list):
            codes = [codes]
        deduped = []
        for c in codes:
            if c not in deduped:
                deduped.append(c)
        codes = deduped
        for c in codes:
            if c not in self.config.content_areas:
                return self._error(
                    "INVALID_SECTION",
                    "Discipline codes must be BAR, ISC, or TCP.",
                    valid_codes=_DISCIPLINES,
                )

        if not isinstance(interests, list) or not interests:
            return self._error("NO_MATCH", "At least one non-empty interest phrase is required.")
        if any(not isinstance(i, str) or not i.strip() for i in interests):
            return self._error("NO_MATCH", "At least one non-empty interest phrase is required.")

        results = []
        for interest in interests:
            search_terms = self._build_search_terms(interest)
            per_discipline = []
            for c in codes:
                items, score = self._match_discipline(interest, c, search_terms)
                per_discipline.append({
                    "discipline_code": c,
                    "match_score": score,
                    "matched_items": [item.model_dump(exclude_none=True) for item in items],
                    "related_note": self._related_note(interest, c, items),
                })
            results.append({"interest": interest, "results": per_discipline})
        return {"interests": results}

    @tool
    def get_policy_new_pronouncements(self) -> dict:
        """Return the AICPA Policy on New Pronouncements timing rules.

        Args:
            None.

        Returns:
            Dictionary with the official policy rules and the H.R. 1 example.
        """
        return {"rules": [r.model_dump() for r in self.config.policy_rules]}

    @tool
    def get_candidate_rules(self) -> dict:
        """Return candidate-facing scoring, credit, and score-release rules.

        Args:
            None.

        Returns:
            Dictionary with the official candidate rules.
        """
        return {"rules": [r.model_dump() for r in self.config.candidate_rules]}

    @tool
    def get_pass_rates(self, code: Optional[str] = None, year: Optional[int] = None) -> dict:
        """Return the published pass-rate table, optionally filtered.

        Args:
            code: Optional section code filter.
            year: Optional year filter.

        Returns:
            Dictionary with matching PassRate rows; a filter with no published
            rows returns an empty pass_rates array.
        """
        if code is not None and code not in self.config.sections:
            return self._error("INVALID_SECTION", "No such CPA Exam section.", valid_codes=_SECTION_ORDER)
        if year is not None:
            err = self._validate_year(year)
            if err:
                return err
        rows = []
        for pr in self.config.pass_rates:
            if code is not None and pr.section_code != code:
                continue
            if year is not None and pr.year != year:
                continue
            rows.append(pr.model_dump())
        return {"pass_rates": rows}


TOOL_CLASS = CpaEvolutionResearch
