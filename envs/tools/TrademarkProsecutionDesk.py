"""TrademarkProsecutionDesk.

A trademark prosecution and post-registration docketing desk for a single US IP
practice: the USPTO TSDR case-status model, the Trademark Center / TEAS filing
workflow with its statutory response clocks, the TTAB opposition docket and the
Assignment Center ownership chain.  Every state advance is driven by a docket
clock and the practice ledger is reconciled against the register projection.
"""

import datetime as _dt
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# --------------------------------------------------------------------------
# date helpers
# --------------------------------------------------------------------------
def _parse_date(value):
    """Parse an ISO-8601 date or date-time, returning None when malformed."""
    if isinstance(value, _dt.datetime):
        return value.date()
    if isinstance(value, _dt.date):
        return value
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    try:
        return _dt.date.fromisoformat(text)
    except ValueError:
        pass
    try:
        return _dt.datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError:
        return None


def _days_in_month(year, month):
    if month == 12:
        return 31
    return (_dt.date(year, month + 1, 1) - _dt.timedelta(days=1)).day


def _add_days(value, days):
    """Return value + N days as an ISO-8601 date string."""
    return (_dt.date.fromisoformat(value) + _dt.timedelta(days=days)).isoformat()


def _add_months(value, months):
    """Return value + N calendar months as an ISO-8601 date string."""
    base = _dt.date.fromisoformat(value)
    total = base.month - 1 + months
    year = base.year + total // 12
    month = total % 12 + 1
    day = min(base.day, _days_in_month(year, month))
    return _dt.date(year, month, day).isoformat()


def _error(code, type_, message, regulation=None, details=None):
    """Build the uniform error envelope."""
    err = {"code": code, "type": type_, "message": message}
    if regulation is not None:
        err["regulation"] = regulation
    err["details"] = details if details is not None else {}
    return {"error": err}


# --------------------------------------------------------------------------
# controlled vocabularies
# --------------------------------------------------------------------------
TM5_DESCRIPTORS: List[str] = [
    "LIVE/APPLICATION/Awaiting Examination",
    "LIVE/APPLICATION/Under Examination",
    "LIVE/APPLICATION/Appeal of Refusal Pending",
    "LIVE/APPLICATION/Published for Opposition",
    "LIVE/APPLICATION/Opposition Pending",
    "LIVE/REGISTRATION/Issued and Active",
    "LIVE/REGISTRATION/Cancellation/Invalidation Pending",
    "DEAD/APPLICATION/Refused/Dismissed or Invalidated",
    "DEAD/APPLICATION/Withdrawn/Abandoned",
    "DEAD/REGISTRATION/Cancelled/Invalidated",
    "DEAD/REGISTRATION/Expired",
    "DEAD/REGISTRATION/Surrendered",
    "OTHER",
]

_APP_EXAM = "Trademark Examining Attorney"
_APP_WAIT = "Not Assigned to Examiner"
_PUB_LOC = "Publication and Post Publication"
_POST_LOC = "Post Registration"
_TTAB_LOC = "Trademark Trial and Appeal Board"

STATUS_TABLE: Dict[int, Dict[str, str]] = {
    600: {"description": "ABANDONED - INCOMPLETE RESPONSE", "tm5": "DEAD/APPLICATION/Withdrawn/Abandoned", "live_dead": "DEAD", "location": "Abandoned"},
    601: {"description": "ABANDONED - EXPRESS", "tm5": "DEAD/APPLICATION/Withdrawn/Abandoned", "live_dead": "DEAD", "location": "Abandoned"},
    602: {"description": "ABANDONED-FAILURE TO RESPOND OR LATE RESPONSE", "tm5": "DEAD/APPLICATION/Withdrawn/Abandoned", "live_dead": "DEAD", "location": "Abandoned"},
    605: {"description": "ABANDONED - EXPRESS AFTER PUBLICATION", "tm5": "DEAD/APPLICATION/Withdrawn/Abandoned", "live_dead": "DEAD", "location": "Abandoned"},
    606: {"description": "ABANDONED - NO STATEMENT OF USE FILED", "tm5": "DEAD/APPLICATION/Withdrawn/Abandoned", "live_dead": "DEAD", "location": "Abandoned"},
    616: {"description": "REVIVED - AWAITING FURTHER ACTION", "tm5": "LIVE/APPLICATION/Under Examination", "live_dead": "LIVE", "location": _APP_EXAM},
    630: {"description": "NEW APPLICATION - RECORD INITIALIZED NOT ASSIGNED TO EXAMINER", "tm5": "LIVE/APPLICATION/Awaiting Examination", "live_dead": "LIVE", "location": _APP_WAIT},
    638: {"description": "NEW APPLICATION - ASSIGNED TO EXAMINER", "tm5": "LIVE/APPLICATION/Under Examination", "live_dead": "LIVE", "location": _APP_EXAM},
    641: {"description": "NON-FINAL ACTION - MAILED", "tm5": "LIVE/APPLICATION/Under Examination", "live_dead": "LIVE", "location": _APP_EXAM},
    645: {"description": "FINAL REFUSAL - MAILED", "tm5": "LIVE/APPLICATION/Under Examination", "live_dead": "LIVE", "location": _APP_EXAM},
    651: {"description": "SUSPENSION INQUIRY - MAILED", "tm5": "LIVE/APPLICATION/Under Examination", "live_dead": "LIVE", "location": _APP_EXAM},
    653: {"description": "SUSPENSION LETTER - MAILED", "tm5": "LIVE/APPLICATION/Under Examination", "live_dead": "LIVE", "location": _APP_EXAM},
    658: {"description": "PRIORITY ACTION - MAILED", "tm5": "LIVE/APPLICATION/Under Examination", "live_dead": "LIVE", "location": _APP_EXAM},
    661: {"description": "RESPONSE AFTER NON-FINAL ACTION - ENTERED", "tm5": "LIVE/APPLICATION/Under Examination", "live_dead": "LIVE", "location": _APP_EXAM},
    663: {"description": "RESPONSE AFTER FINAL REJECTION - ENTERED", "tm5": "LIVE/APPLICATION/Under Examination", "live_dead": "LIVE", "location": _APP_EXAM},
    666: {"description": "NOTICE OF UNRESPONSIVE AMENDMENT - MAILED", "tm5": "LIVE/APPLICATION/Under Examination", "live_dead": "LIVE", "location": _APP_EXAM},
    680: {"description": "APPROVED FOR PUBLICATION", "tm5": "LIVE/APPLICATION/Under Examination", "live_dead": "LIVE", "location": _APP_EXAM},
    686: {"description": "PUBLISHED FOR OPPOSITION", "tm5": "LIVE/APPLICATION/Published for Opposition", "live_dead": "LIVE", "location": _PUB_LOC},
    688: {"description": "NOTICE OF ALLOWANCE - ISSUED", "tm5": "LIVE/APPLICATION/Published for Opposition", "live_dead": "LIVE", "location": _PUB_LOC},
    700: {"description": "REGISTERED", "tm5": "LIVE/REGISTRATION/Issued and Active", "live_dead": "LIVE", "location": _POST_LOC},
    701: {"description": "SECTION 8 - ACCEPTED", "tm5": "LIVE/REGISTRATION/Issued and Active", "live_dead": "LIVE", "location": _POST_LOC},
    702: {"description": "SECTION 8 & 15 - ACKNOWLEDGED", "tm5": "LIVE/REGISTRATION/Issued and Active", "live_dead": "LIVE", "location": _POST_LOC},
    703: {"description": "SECTION 15 - ACKNOWLEDGED", "tm5": "LIVE/REGISTRATION/Issued and Active", "live_dead": "LIVE", "location": _POST_LOC},
    706: {"description": "SECTION 71 - ACCEPTED", "tm5": "LIVE/REGISTRATION/Issued and Active", "live_dead": "LIVE", "location": _POST_LOC},
    710: {"description": "CANCELLED - SECTION 8", "tm5": "DEAD/REGISTRATION/Cancelled/Invalidated", "live_dead": "DEAD", "location": _POST_LOC},
    718: {"description": "REQUEST FOR FIRST EXTENSION - FILED", "tm5": "LIVE/APPLICATION/Published for Opposition", "live_dead": "LIVE", "location": _PUB_LOC},
    719: {"description": "REQUEST FOR SECOND EXTENSION - FILED", "tm5": "LIVE/APPLICATION/Published for Opposition", "live_dead": "LIVE", "location": _PUB_LOC},
    720: {"description": "REQUEST FOR THIRD EXTENSION - FILED", "tm5": "LIVE/APPLICATION/Published for Opposition", "live_dead": "LIVE", "location": _PUB_LOC},
    721: {"description": "REQUEST FOR FOURTH EXTENSION - FILED", "tm5": "LIVE/APPLICATION/Published for Opposition", "live_dead": "LIVE", "location": _PUB_LOC},
    722: {"description": "REQUEST FOR FIFTH EXTENSION - FILED", "tm5": "LIVE/APPLICATION/Published for Opposition", "live_dead": "LIVE", "location": _PUB_LOC},
    730: {"description": "REQUEST FOR FIRST EXTENSION - GRANTED", "tm5": "LIVE/APPLICATION/Published for Opposition", "live_dead": "LIVE", "location": _PUB_LOC},
    731: {"description": "REQUEST FOR SECOND EXTENSION - GRANTED", "tm5": "LIVE/APPLICATION/Published for Opposition", "live_dead": "LIVE", "location": _PUB_LOC},
    732: {"description": "REQUEST FOR THIRD EXTENSION - GRANTED", "tm5": "LIVE/APPLICATION/Published for Opposition", "live_dead": "LIVE", "location": _PUB_LOC},
    733: {"description": "REQUEST FOR FOURTH EXTENSION - GRANTED", "tm5": "LIVE/APPLICATION/Published for Opposition", "live_dead": "LIVE", "location": _PUB_LOC},
    734: {"description": "REQUEST FOR FIFTH EXTENSION - GRANTED", "tm5": "LIVE/APPLICATION/Published for Opposition", "live_dead": "LIVE", "location": _PUB_LOC},
    744: {"description": "STATEMENT OF USE - FILED", "tm5": "LIVE/APPLICATION/Under Examination", "live_dead": "LIVE", "location": _APP_EXAM},
    774: {"description": "OPPOSITION PENDING", "tm5": "LIVE/APPLICATION/Opposition Pending", "live_dead": "LIVE", "location": _TTAB_LOC},
    790: {"description": "CANCELLATION PENDING", "tm5": "LIVE/REGISTRATION/Cancellation/Invalidation Pending", "live_dead": "LIVE", "location": _TTAB_LOC},
    800: {"description": "REGISTERED AND RENEWED", "tm5": "LIVE/REGISTRATION/Issued and Active", "live_dead": "LIVE", "location": _POST_LOC},
    803: {"description": "PUBLICATION AMENDED", "tm5": "LIVE/APPLICATION/Under Examination", "live_dead": "LIVE", "location": _POST_LOC},
    900: {"description": "EXPIRED", "tm5": "DEAD/REGISTRATION/Expired", "live_dead": "DEAD", "location": _POST_LOC},
}

NICE_CLASSES: Dict[int, str] = {
    1: "Chemicals",
    3: "Cosmetics and cleaning preparations",
    5: "Pharmaceuticals",
    9: "Electrical and scientific apparatus",
    10: "Medical apparatus",
    14: "Jewelry",
    16: "Paper goods and printed matter",
    18: "Leather goods",
    20: "Furniture and articles not otherwise classified",
    21: "Housewares and glass",
    25: "Clothing",
    28: "Toys and sporting goods",
    30: "Staple foods",
    32: "Light beverages",
    33: "Wines and spirits",
    35: "Advertising and business",
    36: "Insurance and financial",
    41: "Education and entertainment",
    42: "Computer and scientific",
    43: "Hotels and restaurants",
    45: "Personal and legal",
}

FILING_BASES: List[str] = ["1(a)", "1(b)", "44(d)", "44(e)", "66(a)"]

MARK_DRAWING_CODES: Dict[str, str] = {
    "4000": "Standard character mark",
    "3000": "Stylized/design mark with words",
    "2000": "Design only (no words)",
}

REFUSAL_GROUNDS: List[str] = [
    "2(d) likelihood of confusion",
    "2(e)(1) merely descriptive",
    "2(e)(2) primarily geographically descriptive",
    "2(e)(3) primarily merely a surname",
    "2(e)(4) deceptively misdescriptive",
    "2(e)(5) functional",
    "2(a) immoral or scandalous",
    "2(b) flag or coat of arms",
    "2(c) name of a living individual",
    "1, 2, 3, 45 deceptiveness/false suggestion",
    "failure to function as a mark",
    "genericness",
    "mere descriptiveness of a domain name",
    "ornamental matter",
    "improper Madrid 66(a) basis",
    "specimen does not show use in commerce",
]

OFFICE_ACTION_TYPES: List[str] = [
    "assigned_to_examiner",
    "approved_for_publication",
    "non_final",
    "final",
    "examiner_amendment",
    "suspension_inquiry",
    "suspension_letter",
    "priority_action",
    "post_registration",
    "notice_of_unresponsive_amendment",
]

OFFICE_ACTION_REQUIREMENTS: List[str] = [
    "description_of_mark",
    "specimen_refusal",
    "disclaimer",
    "translation",
    "color_claim",
    "description_of_design",
    "filing_basis",
    "entity_status",
    "goods_services_amendment",
    "section_2d_consent",
]

# Register codes in which the intent-to-use window is still open (notice of allowance issued or an
# extension already filed/granted) and codes that carry a registration still intact for maintenance.
INTENT_TO_USE_STATUS_CODES: List[int] = [688, 718, 719, 720, 721, 722, 730, 731, 732, 733, 734]
REGISTERED_TRACK_CODES: List[int] = [700, 701, 702, 703, 706, 800]

CONVEYANCE_TYPES: List[str] = [
    "ASSIGNMENT OF ASSIGNORS INTEREST",
    "ASSIGNMENT OF PARTIAL INTEREST",
    "SECURITY AGREEMENT",
    "RELEASE OF SECURITY INTEREST",
    "MERGER",
    "CHANGE OF NAME",
    "CHANGE OF ADDRESS",
    "LICENSE",
    "GOVERNMENT INTEREST",
    "CORRECTIVE ASSIGNMENT",
]

TTAB_PROCEEDING_TYPES: List[str] = [
    "opposition",
    "cancellation",
    "concurrent_use",
    "ex_parte_appeal",
    "interference",
]

TTAB_GROUNDS: List[str] = [
    "likelihood_of_confusion",
    "dilution",
    "descriptiveness",
    "genericness",
    "deceptiveness",
    "false_suggestion_of_connection",
    "primarily_merely_a_surname",
    "geographically_descriptive",
    "abandonment",
    "fraud_on_the_office",
    "specimen_nonuse",
    "failure_to_control_use",
]

DEADLINE_CATEGORIES: List[str] = [
    "office_action_response",
    "response_extension",
    "sou",
    "sou_extension_window",
    "opposition_period",
    "opposition_answer",
    "registration",
    "section_8",
    "section_8_and_9",
    "section_15_optional",
    "post_registration_response",
    "madrid_response",
    "petition_to_revive",
    "section_7",
]

FILING_TYPES: List[str] = [
    "application",
    "office_action_response",
    "voluntary_amendment",
    "statement_of_use",
    "sou_extension",
    "section_8",
    "section_8_and_9",
    "section_9",
    "section_15",
    "section_7",
    "assignment",
    "petition_to_revive",
    "opposition_answer",
    "madrid_response",
]

SUBMISSION_METHODS: List[str] = [
    "teas_plus",
    "teas_standard",
    "teas_international",
    "madrid_mm",
    "ttab_estta",
    "paper",
]

ABANDONMENT_REASONS: List[str] = [
    "failure_to_respond",
    "incomplete_response",
    "no_statement_of_use",
    "defective_statement_of_use",
    "express_abandonment",
    "express_abandonment_after_publication",
    "after_ex_parte_appeal",
    "after_inter_partes_decision",
    "after_petition_decision",
    "defective_divided_application",
]

DOCUMENT_TYPE_CODES: List[Dict[str, str]] = [
    {"code": "APP", "description": "Application"},
    {"code": "NOA", "description": "Notice of Allowance"},
    {"code": "SOU", "description": "Statement of Use"},
    {"code": "D8", "description": "Section 8 declaration"},
    {"code": "D89", "description": "Combined Section 8 and 9"},
    {"code": "D15", "description": "Section 15 declaration"},
    {"code": "S7", "description": "Section 7 amendment"},
    {"code": "ESOA", "description": "Examiner's Office Action"},
    {"code": "ROA", "description": "Response to Office Action"},
    {"code": "PUB", "description": "Publication"},
    {"code": "REG", "description": "Registration certificate"},
    {"code": "ASG", "description": "Assignment recordation"},
    {"code": "OPP", "description": "Notice of Opposition (TTAB)"},
    {"code": "ANS", "description": "Answer (TTAB)"},
    {"code": "ABN", "description": "Notice of Abandonment"},
    {"code": "PET", "description": "Petition to Revive"},
]

DOC_TYPE_DESCRIPTION: Dict[str, str] = {row["code"]: row["description"] for row in DOCUMENT_TYPE_CODES}

DEADLINE_RULES: List[Dict[str, object]] = [
    {"category": "office_action_response", "basis_field": "issue_date", "offset": "+90 days", "grace_offset": "+90 days (one extension)", "regulation": "37 CFR 2.62", "extendable": True, "max_offset": "+180 days"},
    {"category": "response_extension", "basis_field": "issue_date", "offset": "+90 days", "grace_offset": "none", "regulation": "37 CFR 2.62(a)", "extendable": False, "max_offset": "+180 days"},
    {"category": "sou", "basis_field": "notice_of_allowance_date", "offset": "+180 days", "grace_offset": "none", "regulation": "15 U.S.C. §1051(d)", "extendable": True, "max_offset": "+36 months"},
    {"category": "sou_extension_window", "basis_field": "notice_of_allowance_date", "offset": "+180 days", "grace_offset": "none", "regulation": "TMEP 1108.01", "extendable": True, "max_offset": "+36 months"},
    {"category": "opposition_period", "basis_field": "publication_date", "offset": "+30 days", "grace_offset": "none", "regulation": "15 U.S.C. §1063(a)", "extendable": True, "max_offset": "+180 days"},
    {"category": "opposition_answer", "basis_field": "filed_date", "offset": "+40 days", "grace_offset": "stipulation", "regulation": "37 CFR 2.106(b)", "extendable": True, "max_offset": "stipulation"},
    {"category": "registration", "basis_field": "notice_of_allowance_date", "offset": "+90 days", "grace_offset": "none", "regulation": "15 U.S.C. §1051(d)", "extendable": False, "max_offset": "none"},
    {"category": "section_8", "basis_field": "registration_date", "offset": "+5 years to +6 years", "grace_offset": "+6 months", "regulation": "15 U.S.C. §1058", "extendable": False, "max_offset": "+6 years 6 months"},
    {"category": "section_8_and_9", "basis_field": "registration_date", "offset": "+9 years to +10 years", "grace_offset": "+6 months", "regulation": "15 U.S.C. §§1058,1059", "extendable": False, "max_offset": "+10 years 6 months"},
    {"category": "section_15_optional", "basis_field": "registration_date", "offset": "+5 years", "grace_offset": "none", "regulation": "15 U.S.C. §1065", "extendable": False, "max_offset": "none"},
    {"category": "post_registration_response", "basis_field": "issue_date", "offset": "+180 days", "grace_offset": "none", "regulation": "37 CFR 2.171", "extendable": False, "max_offset": "none"},
    {"category": "madrid_response", "basis_field": "ib_forward_date", "offset": "+18 months (USPTO refusal); +3 months (holder)", "grace_offset": "none", "regulation": "TMEP 1904.03(a)", "extendable": False, "max_offset": "none"},
    {"category": "petition_to_revive", "basis_field": "abandonment_date", "offset": "+60 days", "grace_offset": "none", "regulation": "37 CFR 2.66", "extendable": False, "max_offset": "none"},
    {"category": "section_7", "basis_field": "registration_date", "offset": "any time", "grace_offset": "none", "regulation": "TMEP 1609", "extendable": False, "max_offset": "none"},
]

DEFAULT_POLICY_WINDOWS: Dict[str, int] = {
    "office_action_response_days": 90,
    "office_action_extension_days": 90,
    "office_action_max_response_days": 180,
    "sou_window_days": 180,
    "sou_max_extensions": 5,
    "sou_max_total_months": 36,
    "opposition_period_days": 30,
    "opposition_max_extension_days": 180,
    "opposition_answer_days": 40,
    "revival_window_days": 60,
    "post_registration_response_days": 180,
    "madrid_refusal_window_months": 18,
    "madrid_response_months": 3,
}

DEFAULT_FEE_SCHEDULE: Dict[str, int] = {
    "teas_plus_base_per_class": 250,
    "teas_standard_base_per_class": 350,
    "office_action_extension_per_class": 125,
    "sou_per_class": 100,
    "sou_extension_per_class": 125,
    "section_8_per_class": 225,
    "section_9_per_class": 300,
    "section_15_per_class": 200,
    "section_7_per_class": 100,
    "section_71_per_class": 225,
    "assignment_recordation": 40,
    "opposition_per_class": 600,
    "petition_to_revive": 150,
}


def _reference_tables():
    """Build the controlled-vocabulary lookup tables served by get_reference_data."""
    return {
        "status_codes": [
            {
                "code": code,
                "status_description": meta["description"],
                "tm5_status_descriptor": meta["tm5"],
                "live_dead": meta["live_dead"],
            }
            for code, meta in sorted(STATUS_TABLE.items())
        ],
        "tm5_status_descriptors": [{"tm5_status_descriptor": v} for v in TM5_DESCRIPTORS],
        "filing_bases": [
            {"basis": "1(a)", "description": "Use in commerce"},
            {"basis": "1(b)", "description": "Intent to use"},
            {"basis": "44(d)", "description": "Foreign priority (Paris Convention, joinable only with 1(a)/44(e))"},
            {"basis": "44(e)", "description": "Foreign registration"},
            {"basis": "66(a)", "description": "Madrid Protocol extension of protection (never combinable)"},
        ],
        "nice_classes": [
            {"class_number": n, "class_heading": h, "class_type": "goods" if n <= 34 else "services"}
            for n, h in sorted(NICE_CLASSES.items())
        ],
        "refusal_grounds": [{"refusal_ground": g} for g in REFUSAL_GROUNDS],
        "office_action_types": [{"action_type": t} for t in OFFICE_ACTION_TYPES],
        "office_action_requirements": [{"requirement": r} for r in OFFICE_ACTION_REQUIREMENTS],
        "conveyance_types": [{"conveyance_type": c} for c in CONVEYANCE_TYPES],
        "ttab_proceeding_types": [{"proceeding_type": t} for t in TTAB_PROCEEDING_TYPES],
        "ttab_grounds": [{"ground": g} for g in TTAB_GROUNDS],
        "deadline_categories": [{"category": c} for c in DEADLINE_CATEGORIES],
        "deadline_rules": DEADLINE_RULES,
        "filing_types": [{"filing_type": t} for t in FILING_TYPES],
        "submission_methods": [{"submission_method": m} for m in SUBMISSION_METHODS],
        "abandonment_reasons": [{"abandonment_reason": r} for r in ABANDONMENT_REASONS],
        "mark_drawing_codes": [
            {"mark_drawing_code": k, "description": v} for k, v in sorted(MARK_DRAWING_CODES.items())
        ],
        "fee_schedule_usd": [
            {"fee_code": k, "amount_usd": v} for k, v in sorted(DEFAULT_FEE_SCHEDULE.items())
        ],
        "document_type_codes": DOCUMENT_TYPE_CODES,
    }


# --------------------------------------------------------------------------
# database schema
# --------------------------------------------------------------------------
class AttorneyOfRecord(BaseModel):
    """The attorney of record for the portfolio."""

    name: str = Field(default="", description="Attorney name.")
    bar_number: str = Field(default="", description="State bar number.")
    email: str = Field(default="", description="Contact e-mail.")


class Owner(BaseModel):
    """An applicant/owner party projecting the TSDR Owners model."""

    party_type: str = Field(default="Applicant", description="TSDR PartyType, e.g. Applicant or Owner.")
    name: str = Field(default="", description="Party name.")
    entity_type: str = Field(default="Corporation", description="Entity type, e.g. Corporation.")
    address: str = Field(default="", description="Postal address.")
    domicile_country: str = Field(default="US", description="Domicile country code.")


class PracticeProfile(BaseModel):
    """Read-only practice docketing configuration and the simulated clock."""

    firm_name: str = Field(default="Example IP Law LLP", description="Practice name.")
    firm_customer_number: str = Field(
        default="12345", pattern=r"^\d{5,6}$", description="USPTO customer number used on filings."
    )
    attorney_of_record: AttorneyOfRecord = Field(
        default_factory=lambda: AttorneyOfRecord(
            name="A. Attorney", bar_number="123456", email="a.attorney@example.com"
        ),
        description="{name, bar_number, email} for the portfolio.",
    )
    docketing_email: str = Field(default="docket@example.com", description="Where courtesy reminders are routed.")
    policy_windows: Dict[str, int] = Field(
        default_factory=lambda: dict(DEFAULT_POLICY_WINDOWS),
        description="Named statutory windows used by every deadline derivation.",
    )
    fee_schedule_usd: Dict[str, int] = Field(
        default_factory=lambda: dict(DEFAULT_FEE_SCHEDULE), description="Per-class fees keyed by fee code."
    )
    today: str = Field(default="2026-03-02", description="Simulated current date; basis of every status bucket.")


class TmMatter(BaseModel):
    """Root aggregate: one client trademark application or registration."""

    matter_id: str = Field(
        default="TM-0000-0000", pattern=r"^TM-\d{4}-\d{4}$", description="Firm docket identifier."
    )
    client_name: str = Field(default="", description="Client (owner of record).")
    serial_number: str = Field(
        default="00000000", pattern=r"^\d{8}$", description="USPTO application serial number; Madrid-based begin 79."
    )
    registration_number: Optional[str] = Field(
        default=None, pattern=r"^\d{7}$", description="USPTO registration number; null until registered."
    )
    international_registration_number: Optional[str] = Field(
        default=None, description="WIPO international registration number; null unless basis is 66(a)."
    )
    mark_text: str = Field(default="", description="Wording of the mark (TSDR MarkVerbalElementText).")
    mark_drawing_code: str = Field(default="4000", description="4000 standard character, 3000 stylized, 2000 design.")
    transaction_type: str = Field(default="application", description="application | registration.")
    filing_bases: List[str] = Field(default_factory=list, description="Subset of filing_bases; 66(a) stands alone.")
    filing_date: str = Field(default="2026-01-01", description="Application filing date; not after today.")
    international_registration_date: Optional[str] = Field(
        default=None, description="Madrid 66(a) registration date; null unless 66(a)."
    )
    status_code: int = Field(default=630, ge=0, description="TSDR register status code.")
    status_description: str = Field(default="", description="Verbatim description of status_code.")
    tm5_status_descriptor: str = Field(
        default="LIVE/APPLICATION/Awaiting Examination", description="TM5 Common Status Descriptor."
    )
    live_dead: str = Field(default="LIVE", description="LIVE | DEAD register flag.")
    status_date: str = Field(default="2026-01-01", description="Date of the current status.")
    current_location: str = Field(default=_APP_WAIT, description="TSDR current location.")
    examiner_name: Optional[str] = Field(default=None, description="Assigned examining attorney; nullable.")
    publication_date: Optional[str] = Field(default=None, description="TMOG publication date; null until published.")
    opposition_deadline: Optional[str] = Field(default=None, description="Derived publication_date + 30 days.")
    opposition_extension_expires_at: Optional[str] = Field(
        default=None, description="Latest date a potential opposer may file (<= publication + 180 days)."
    )
    notice_of_allowance_date: Optional[str] = Field(default=None, description="NOA issue date; null unless 688.")
    sou_deadline: Optional[str] = Field(default=None, description="Current Statement-of-Use deadline.")
    registration_date: Optional[str] = Field(default=None, description="Date registered; null until registered.")
    abandonment_date: Optional[str] = Field(default=None, description="Date of abandonment; nullable.")
    abandonment_reason: Optional[str] = Field(default=None, description="Reason from abandonment_reasons.")
    cancellation_date: Optional[str] = Field(default=None, description="Date a registration was cancelled.")
    renewal_due_date: Optional[str] = Field(default=None, description="End of the next 9th-10th-year window.")
    applicants_owners: List[Owner] = Field(default_factory=list, description="TSDR Owners projection.")
    class_count: int = Field(default=1, ge=0, description="Count of active mark classes.")
    filing_receipt_date: str = Field(default="2026-01-01", description="TSDR-style receipt date.")
    created_at: str = Field(default="", description="Set at creation.")
    updated_at: str = Field(default="", description="Set on mutation.")
    external_id: Optional[str] = Field(default=None, description="Unique client-matter alignment key.")


class MarkClass(BaseModel):
    """One Nice-class goods/services statement carrying its own basis and use dates."""

    mark_class_id: str = Field(default="MC-0000", pattern=r"^MC-\d{4}$", description="Identifier.")
    matter_id: str = Field(default="TM-0000-0000", description="Owning matter FK.")
    class_number: int = Field(default=1, ge=1, le=45, description="International (Nice) class 1-45.")
    class_type: str = Field(default="goods", description="goods (1-34) | services (35-45).")
    class_heading: str = Field(default="", description="Verbatim Nice class heading.")
    goods_services_text: str = Field(default="", description="Verbatim identification (<= 5000 chars).")
    basis: str = Field(default="1(a)", description="Basis applicable to this class.")
    first_use_anywhere_date: Optional[str] = Field(default=None, description="Required when basis = 1(a).")
    first_use_in_commerce_date: Optional[str] = Field(default=None, description="Required when basis = 1(a).")
    specimen_count: int = Field(default=0, ge=0, description="Specimens on file.")
    status: str = Field(default="active", description="active | deleted | suspended.")
    deleted_reason: Optional[str] = Field(default=None, description="Set by a section 7 or maintenance deletion.")
    external_id: Optional[str] = Field(default=None, description="Unique external key; nullable.")


class OfficeAction(BaseModel):
    """The inbound examiner letter and the counterparty record opening the response clock."""

    office_action_id: str = Field(default="OA-0000", pattern=r"^OA-\d{4}$", description="Identifier.")
    matter_id: str = Field(default="TM-0000-0000", description="Owning matter FK.")
    issue_date: str = Field(default="2026-01-01", description="Office action issue (mail) date; not after today.")
    action_type: str = Field(default="non_final", description="One of office_action_types.")
    refusal_grounds: List[str] = Field(default_factory=list, description="Subset of refusal_grounds.")
    requirements: List[str] = Field(default_factory=list, description="Subset of office_action_requirements.")
    response_due_date: str = Field(default="2026-01-01", description="Derived issue_date + 90 days.")
    extended_due_date: Optional[str] = Field(default=None, description="Set when the single extension is granted.")
    response_received_date: Optional[str] = Field(default=None, description="Set by file_office_action_response.")
    response_entered_status_code: Optional[int] = Field(
        default=None, description="Register code on entry of the response (661/663)."
    )
    status: str = Field(default="awaiting_response", description="awaiting_response | response_received | ...")
    document_url: Optional[str] = Field(default=None, description="Document link; nullable.")
    mailroom_date: str = Field(default="2026-01-01", description="Equals issue_date (TSDR MailRoomDate).")


class FilingRecord(BaseModel):
    """The outbound ledger: everything the practice transmits to the USPTO or TTAB."""

    filing_id: str = Field(default="FR-0000", pattern=r"^FR-\d{4}$", description="Identifier.")
    matter_id: str = Field(default="TM-0000-0000", description="Owning matter FK.")
    filing_type: str = Field(default="application", description="One of filing_types.")
    submission_method: str = Field(default="teas_plus", description="One of submission_methods.")
    filed_date: str = Field(default="2026-01-01", description="Transmission date; not after today.")
    classes_paid: int = Field(default=0, ge=0, description="Class count for class-fee-bearing filings.")
    fee_amount_usd: int = Field(default=0, ge=0, description="Total fee.")
    status: str = Field(default="submitted", description="submitted | formalized | incomplete | refused | accepted.")
    irregularities: List[str] = Field(
        default_factory=list,
        description="Noted irregularities/flags (Madrid informal-notification items; also a section 8 excusable-nonuse claim).",
    )
    document_ids: List[str] = Field(default_factory=list, description="Attached document ids / specimen references.")
    document_type_code: str = Field(default="APP", description="TSDR DocumentTypeCode.")
    category_type_code: str = Field(default="APP", description="TSDR CategoryTypeCode.")
    scan_date_time: str = Field(default="", description="Scan timestamp.")
    total_page_quantity: int = Field(default=1, ge=0, description="Pages in the submission.")
    source_system: str = Field(default="TEAS", description="TEAS / TTAB / TSDR.")
    external_id: Optional[str] = Field(default=None, description="Unique external key; nullable.")


class ExtensionRequest(BaseModel):
    """The Statement-of-Use extension state machine (max five, 36-month cap from NOA)."""

    extension_id: str = Field(default="EXT-0000", pattern=r"^EXT-\d{4}$", description="Identifier.")
    matter_id: str = Field(default="TM-0000-0000", description="Owning matter FK.")
    extension_number: int = Field(default=1, ge=1, le=5, description="Sequence 1-5.")
    filed_date: str = Field(default="2026-01-01", description="Filing date.")
    granted: bool = Field(default=False, description="Set by grant/refusal.")
    new_due_date: Optional[str] = Field(default=None, description="Extended SOU deadline; <= NOA date + 36 months.")
    fee_amount_usd: int = Field(default=0, ge=0, description="Fee = sou_extension_per_class x classes.")
    status: str = Field(default="filed", description="filed | granted | refused | withdrawn.")
    refusal_reason: Optional[str] = Field(default=None, description="Reason a request was refused; nullable.")


class OpposingParty(BaseModel):
    """The party adverse to the matter in a TTAB proceeding."""

    name: str = Field(default="", description="Party name.")
    address: str = Field(default="", description="Party address.")
    counsel_name: str = Field(default="", description="Lead counsel.")


class EsttaFiling(BaseModel):
    """One entry of the ESTTA sequence ledger."""

    filed_date: str = Field(default="", description="ESTTA filing date.")
    filing_name: str = Field(default="", description="ESTTA filing name.")
    sequence_number: int = Field(default=1, ge=0, description="Sequence number.")


class OppositionProceeding(BaseModel):
    """An inbound (or self-filed) TTAB proceeding and its answer clock."""

    proceeding_id: str = Field(default="TTAB-00000000", pattern=r"^TTAB-\d{8}$", description="TTAB proceeding number.")
    matter_id: str = Field(default="TM-0000-0000", description="Matter whose mark is challenged; FK.")
    proceeding_type: str = Field(default="opposition", description="One of ttab_proceeding_types.")
    opposing_party: OpposingParty = Field(default_factory=OpposingParty, description="{name, address, counsel_name}.")
    grounds: List[str] = Field(default_factory=list, description="Subset of ttab_grounds.")
    filed_date: str = Field(default="2026-01-01", description="Institution/filing date.")
    answer_due_date: str = Field(default="2026-01-01", description="Derived filed_date + 40 days.")
    answer_filed_date: Optional[str] = Field(default=None, description="Set by respond_to_opposition; nullable.")
    status: str = Field(default="instituted", description="instituted | answer_due | discovery | ... | suspended.")
    estta_filings: List[EsttaFiling] = Field(default_factory=list, description="ESTTA sequence ledger.")
    decision_date: Optional[str] = Field(default=None, description="Decision date; nullable.")


class AssignmentParty(BaseModel):
    """An assignor or assignee of a recorded conveyance."""

    name: str = Field(default="", description="Party name.")
    execution_date: Optional[str] = Field(default=None, description="Date the party executed the conveyance.")


class AssignmentRecord(BaseModel):
    """Chain-of-title record conveying a matter."""

    assignment_id: str = Field(default="ASG-0000", pattern=r"^ASG-\d{4}$", description="Identifier.")
    matter_id: str = Field(default="TM-0000-0000", description="Conveyed property FK.")
    reel_frame: str = Field(default="00000/0000", pattern=r"^\d{5,6}/\d{4}$", description="USPTO reel/frame.")
    conveyance_type: str = Field(default="ASSIGNMENT OF ASSIGNORS INTEREST", description="One of conveyance_types.")
    execution_date: str = Field(default="2026-01-01", description="Date of execution.")
    recorded_date: Optional[str] = Field(default=None, description="Set on recording.")
    assignors: List[AssignmentParty] = Field(default_factory=list, description="{name, execution_date}, >= 1.")
    assignees: List[AssignmentParty] = Field(default_factory=list, description="{name}, >= 1.")
    property_numbers: List[str] = Field(default_factory=list, description="Serial/registration numbers conveyed.")
    domestic_representative: Optional[str] = Field(default=None, description="Domestic representative; nullable.")
    status: str = Field(default="pending", description="pending | recorded | rejected | corrected.")
    recorded_by: Optional[str] = Field(default=None, description="Recording officer; nullable.")


class DocketDeadline(BaseModel):
    """A dated docket obligation; status and days_remaining are recomputed at read time."""

    deadline_id: str = Field(default="DDL-00000", pattern=r"^DDL-\d{5}$", description="Identifier.")
    matter_id: str = Field(default="TM-0000-0000", description="Owning matter FK.")
    category: str = Field(default="office_action_response", description="One of deadline_categories.")
    obligation: str = Field(default="", description="Human-readable obligation.")
    regulation: str = Field(default="", description="Statutory/CFR citation.")
    basis_date: str = Field(default="2026-01-01", description="Date the offset is measured from.")
    due_date: str = Field(default="2026-01-01", description="Computed due date.")
    grace_end_date: Optional[str] = Field(default=None, description="Nullable grace-period end.")
    days_remaining: int = Field(default=0, description="Recomputed at read time; negative = overdue.")
    status: str = Field(default="upcoming", description="upcoming | due_soon | overdue | met | missed | waived | extended.")
    entity_ref: str = Field(default="", description="Id of the obligation-bearing entity.")


class ProsecutionEvent(BaseModel):
    """Appended prosecution-history ledger, TSDR-projection shaped."""

    event_id: str = Field(default="EV-0000", pattern=r"^EV-\d{4}$", description="Identifier.")
    matter_id: str = Field(default="TM-0000-0000", description="Owning matter FK.")
    event_date: str = Field(default="2026-01-01", description="TSDR MailRoomDate.")
    document_type_code: str = Field(default="APP", description="TSDR DocumentTypeCode.")
    document_type_code_description: str = Field(default="", description="TSDR DocumentTypeCodeDescriptionText.")
    description: str = Field(default="", description="TSDR DocumentTypeDescriptionText.")
    category_type_code: str = Field(default="APP", description="TSDR CategoryTypeCode.")
    total_page_quantity: int = Field(default=1, ge=0, description="Page count.")
    source_system: str = Field(default="TEAS", description="TSDR SourceSystem.")
    origin: str = Field(default="firm", description="firm | uspto | ttab | third_party.")
    document_url: Optional[str] = Field(default=None, description="Document link.")


class RegistryGoodsService(BaseModel):
    """One Nice-class row of a register mark projection."""

    InternationalClass: int = Field(default=1, ge=1, le=45, description="International (Nice) class.")
    GoodsAndServicesText: str = Field(default="", description="Identification of goods/services.")
    Basis: Optional[str] = Field(default=None, description="Filing basis, when published.")


class RegistryOwner(BaseModel):
    """One owner row of a register mark projection."""

    PartyName: str = Field(default="", description="Party name.")
    PartyType: str = Field(default="Applicant", description="Applicant | Owner | Assignee.")


class RegistryMark(BaseModel):
    """Read-only TSDR-shaped register projection of a citeable mark."""

    ApplicationNumber: str = Field(default="00000000", description="Application serial number.")
    ApplicationDate: str = Field(default="2020-01-01", description="Application filing date.")
    RegistrationNumber: Optional[str] = Field(default=None, description="Registration number; nullable.")
    RegistrationDate: Optional[str] = Field(default=None, description="Registration date; nullable.")
    MarkVerbalElementText: str = Field(default="", description="Wording of the mark.")
    MarkDrawingCode: str = Field(default="4000", description="Mark drawing code.")
    MarkCurrentStatusCode: int = Field(default=630, ge=0, description="Current register status code.")
    MarkCurrentStatusExternalDescriptionText: str = Field(default="", description="Current status description.")
    MarkCurrentStatusDate: str = Field(default="2020-01-01", description="Current status date.")
    GoodsAndServices: List[RegistryGoodsService] = Field(default_factory=list, description="Nice-class rows.")
    Owners: List[RegistryOwner] = Field(default_factory=list, description="Owner rows.")
    liveDead: str = Field(default="LIVE", description="LIVE | DEAD register flag.")


# --------------------------------------------------------------------------
# seed data
# --------------------------------------------------------------------------
def _mk_matter(matter_id, client_name, serial_number, mark_text, status_code, **kw):
    meta = STATUS_TABLE[status_code]
    base = {
        "matter_id": matter_id,
        "client_name": client_name,
        "serial_number": serial_number,
        "mark_text": mark_text,
        "status_code": status_code,
        "status_description": meta["description"],
        "tm5_status_descriptor": meta["tm5"],
        "live_dead": meta["live_dead"],
        "current_location": meta["location"],
    }
    base.update(kw)
    return TmMatter(**base)


def _seed_matters() -> Dict[str, TmMatter]:
    return {
        "TM-2025-0187": _mk_matter(
            "TM-2025-0187", "Northwind Logistics, Inc.", "97812345", "NORTHWIND", 641,
            mark_drawing_code="4000", transaction_type="application",
            filing_bases=["1(a)", "1(b)"], filing_date="2025-08-14",
            status_date="2026-02-05", examiner_name="J. Examiner",
            applicants_owners=[Owner(party_type="Applicant", name="Northwind Logistics, Inc.",
                                     entity_type="Corporation", address="100 Harbor Way, Seattle, WA 98101",
                                     domicile_country="US")],
            class_count=2, filing_receipt_date="2025-08-14",
            created_at="2025-08-14T09:00:00Z", updated_at="2026-02-05T09:00:00Z", external_id="NW-0001",
        ),
        "TM-2025-0166": _mk_matter(
            "TM-2025-0166", "Apex Fleet Services LLC", "97100201", "APEXFLEET", 680,
            mark_drawing_code="4000", transaction_type="application",
            filing_bases=["1(a)"], filing_date="2025-07-01",
            status_date="2026-02-10", examiner_name="K. Robinson",
            applicants_owners=[Owner(party_type="Applicant", name="Apex Fleet Services LLC",
                                     entity_type="Limited Liability Company", address="9 Fleet Rd, Denver, CO 80202",
                                     domicile_country="US")],
            class_count=1, filing_receipt_date="2025-07-01",
            created_at="2025-07-01T09:00:00Z", updated_at="2026-02-10T09:00:00Z", external_id="AF-0007",
        ),
        "TM-2025-0142": _mk_matter(
            "TM-2025-0142", "Silverpine Outfitters Inc.", "97100202", "SILVERPINE", 686,
            mark_drawing_code="3000", transaction_type="application",
            filing_bases=["1(b)"], filing_date="2025-06-11",
            status_date="2026-02-17", examiner_name="L. Chen",
            publication_date="2026-02-17", opposition_deadline="2026-03-19",
            opposition_extension_expires_at="2026-08-16",
            applicants_owners=[Owner(party_type="Applicant", name="Silverpine Outfitters Inc.",
                                     entity_type="Corporation", address="44 Pine Ave, Portland, OR 97201",
                                     domicile_country="US")],
            class_count=1, filing_receipt_date="2025-06-11",
            created_at="2025-06-11T09:00:00Z", updated_at="2026-02-17T09:00:00Z", external_id="SP-0011",
        ),
        "TM-2025-0101": _mk_matter(
            "TM-2025-0101", "Veloctea Beverages LLC", "97100203", "VELOCITEA", 688,
            mark_drawing_code="4000", transaction_type="application",
            filing_bases=["1(b)"], filing_date="2025-05-20",
            status_date="2026-01-05", examiner_name="M. Alvarez",
            publication_date="2025-09-09", opposition_deadline="2025-10-09",
            notice_of_allowance_date="2026-01-05", sou_deadline="2026-07-04",
            applicants_owners=[Owner(party_type="Applicant", name="Veloctea Beverages LLC",
                                     entity_type="Limited Liability Company", address="7 Tea Ln, Austin, TX 78701",
                                     domicile_country="US")],
            class_count=1, filing_receipt_date="2025-05-20",
            created_at="2025-05-20T09:00:00Z", updated_at="2026-01-05T09:00:00Z", external_id="VB-0003",
        ),
        "TM-2025-0099": _mk_matter(
            "TM-2025-0099", "Greenloom Textiles Corp.", "97100204", "GREENLOOM", 744,
            mark_drawing_code="4000", transaction_type="application",
            filing_bases=["1(b)"], filing_date="2025-04-15",
            status_date="2025-12-02", examiner_name="N. Patel",
            publication_date="2025-09-02", opposition_deadline="2025-10-02",
            notice_of_allowance_date="2025-10-20", sou_deadline="2026-04-18",
            applicants_owners=[Owner(party_type="Applicant", name="Greenloom Textiles Corp.",
                                     entity_type="Corporation", address="18 Mill St, Charlotte, NC 28202",
                                     domicile_country="US")],
            class_count=1, filing_receipt_date="2025-04-15",
            created_at="2025-04-15T09:00:00Z", updated_at="2025-12-02T09:00:00Z", external_id="GL-0002",
        ),
        "TM-2025-0112": _mk_matter(
            "TM-2025-0112", "Orbitalink Networks Inc.", "97100205", "ORBITALINK", 774,
            mark_drawing_code="4000", transaction_type="application",
            filing_bases=["1(a)"], filing_date="2025-05-05",
            status_date="2026-02-20", examiner_name="P. Okafor",
            publication_date="2026-01-20", opposition_deadline="2026-02-19",
            applicants_owners=[Owner(party_type="Applicant", name="Orbitalink Networks Inc.",
                                     entity_type="Corporation", address="3 Orbit Way, San Jose, CA 95110",
                                     domicile_country="US")],
            class_count=1, filing_receipt_date="2025-05-05",
            created_at="2025-05-05T09:00:00Z", updated_at="2026-02-20T09:00:00Z", external_id="OL-0005",
        ),
        "TM-2023-0042": _mk_matter(
            "TM-2023-0042", "Harborline Marine Ltd.", "88345120", "HARBORLINE", 700,
            mark_drawing_code="3000", transaction_type="registration",
            filing_bases=["1(a)"], filing_date="2021-11-01",
            status_date="2023-06-20", examiner_name="Q. Bennett",
            publication_date="2022-11-15", opposition_deadline="2022-12-15",
            registration_number="3456701", registration_date="2023-06-20",
            renewal_due_date="2033-06-20",
            applicants_owners=[Owner(party_type="Owner", name="Harborline Marine Ltd.",
                                     entity_type="Corporation", address="22 Dockside Rd, Baltimore, MD 21230",
                                     domicile_country="US")],
            class_count=1, filing_receipt_date="2021-11-01",
            created_at="2021-11-01T09:00:00Z", updated_at="2023-06-20T09:00:00Z", external_id="HM-0001",
        ),
        "TM-2024-0311": _mk_matter(
            "TM-2024-0311", "Novaquartz Holdings LLC", "97100206", "NOVAQUARTZ", 602,
            mark_drawing_code="4000", transaction_type="application",
            filing_bases=["1(b)"], filing_date="2024-09-10",
            status_date="2026-02-01", examiner_name="R. Silva",
            abandonment_date="2026-02-01", abandonment_reason="failure_to_respond",
            applicants_owners=[Owner(party_type="Owner", name="Novaquartz Holdings LLC",
                                     entity_type="Limited Liability Company", address="5 Quartz Ct, Reno, NV 89501",
                                     domicile_country="US")],
            class_count=1, filing_receipt_date="2024-09-10",
            created_at="2024-09-10T09:00:00Z", updated_at="2026-02-01T09:00:00Z", external_id="NQ-0009",
        ),
        "TM-2026-0203": _mk_matter(
            "TM-2026-0203", "Lumenarc GmbH", "79900207", "LUMENARC", 641,
            mark_drawing_code="4000", transaction_type="application",
            filing_bases=["66(a)"], filing_date="2025-10-02",
            international_registration_number="1675432", international_registration_date="2025-09-18",
            status_date="2026-01-12", examiner_name="S. Whitfield",
            applicants_owners=[Owner(party_type="Applicant", name="Lumenarc GmbH",
                                     entity_type="Corporation", address="Hauptstrasse 4, 80331 Munich, DE",
                                     domicile_country="DE")],
            class_count=1, filing_receipt_date="2025-10-02",
            created_at="2025-10-02T09:00:00Z", updated_at="2026-01-12T09:00:00Z", external_id="LA-0004",
        ),
    }


def _seed_mark_classes() -> Dict[str, MarkClass]:
    return {
        "MC-0001": MarkClass(
            mark_class_id="MC-0001", matter_id="TM-2025-0187", class_number=9, class_type="goods",
            class_heading=NICE_CLASSES[9],
            goods_services_text="Downloadable software for fleet telemetry analysis",
            basis="1(a)", first_use_anywhere_date="2025-03-01", first_use_in_commerce_date="2025-04-01",
            specimen_count=1, status="active", external_id="MC-NW-9",
        ),
        "MC-0002": MarkClass(
            mark_class_id="MC-0002", matter_id="TM-2025-0187", class_number=42, class_type="services",
            class_heading=NICE_CLASSES[42],
            goods_services_text="Software as a service featuring fleet telemetry analytics",
            basis="1(b)", status="active", external_id="MC-NW-42",
        ),
        "MC-0003": MarkClass(
            mark_class_id="MC-0003", matter_id="TM-2025-0166", class_number=9, class_type="goods",
            class_heading=NICE_CLASSES[9],
            goods_services_text="Fleet management software for vehicle routing",
            basis="1(a)", first_use_anywhere_date="2024-11-02", first_use_in_commerce_date="2024-12-01",
            specimen_count=2, status="active", external_id="MC-AF-9",
        ),
        "MC-0004": MarkClass(
            mark_class_id="MC-0004", matter_id="TM-2025-0142", class_number=25, class_type="goods",
            class_heading=NICE_CLASSES[25],
            goods_services_text="Outdoor clothing, namely jackets and hats",
            basis="1(b)", status="active", external_id="MC-SP-25",
        ),
        "MC-0005": MarkClass(
            mark_class_id="MC-0005", matter_id="TM-2025-0101", class_number=30, class_type="goods",
            class_heading=NICE_CLASSES[30],
            goods_services_text="Tea-based beverages and ready-to-drink tea",
            basis="1(b)", status="active", external_id="MC-VB-30",
        ),
        "MC-0006": MarkClass(
            mark_class_id="MC-0006", matter_id="TM-2025-0099", class_number=35, class_type="services",
            class_heading=NICE_CLASSES[35],
            goods_services_text="Online retail store services featuring textiles",
            basis="1(a)", first_use_anywhere_date="2025-07-04", first_use_in_commerce_date="2025-07-20",
            specimen_count=1, status="active", external_id="MC-GL-35",
        ),
        "MC-0007": MarkClass(
            mark_class_id="MC-0007", matter_id="TM-2025-0112", class_number=42, class_type="services",
            class_heading=NICE_CLASSES[42],
            goods_services_text="Cloud hosting services for satellite telemetry",
            basis="1(a)", first_use_anywhere_date="2025-01-09", first_use_in_commerce_date="2025-02-01",
            specimen_count=1, status="active", external_id="MC-OL-42",
        ),
        "MC-0008": MarkClass(
            mark_class_id="MC-0008", matter_id="TM-2023-0042", class_number=9, class_type="goods",
            class_heading=NICE_CLASSES[9],
            goods_services_text="Computer software for marine navigation",
            basis="1(a)", first_use_anywhere_date="2019-05-01", first_use_in_commerce_date="2019-06-01",
            specimen_count=2, status="active", external_id="MC-HM-9",
        ),
        "MC-0009": MarkClass(
            mark_class_id="MC-0009", matter_id="TM-2024-0311", class_number=16, class_type="goods",
            class_heading=NICE_CLASSES[16],
            goods_services_text="Printed geological reports and charts",
            basis="1(b)", status="active", external_id="MC-NQ-16",
        ),
        "MC-0010": MarkClass(
            mark_class_id="MC-0010", matter_id="TM-2026-0203", class_number=9, class_type="goods",
            class_heading=NICE_CLASSES[9],
            goods_services_text="Optical lenses and light emitting diode modules",
            basis="66(a)", status="active", external_id="MC-LA-9",
        ),
    }


def _seed_office_actions() -> Dict[str, OfficeAction]:
    return {
        "OA-0030": OfficeAction(
            office_action_id="OA-0030", matter_id="TM-2025-0187", issue_date="2026-02-05",
            action_type="non_final",
            refusal_grounds=["2(d) likelihood of confusion", "2(e)(1) merely descriptive"],
            requirements=["description_of_mark", "specimen_refusal"],
            response_due_date="2026-05-06", status="awaiting_response",
            document_url="https://tsdr.example/doc/OA-0030", mailroom_date="2026-02-05",
        ),
        "OA-0029": OfficeAction(
            office_action_id="OA-0029", matter_id="TM-2026-0203", issue_date="2026-01-12",
            action_type="non_final",
            refusal_grounds=["improper Madrid 66(a) basis"],
            requirements=["goods_services_amendment"],
            response_due_date="2026-04-12", status="awaiting_response",
            document_url="https://tsdr.example/doc/OA-0029", mailroom_date="2026-01-12",
        ),
    }


def _seed_filings() -> Dict[str, FilingRecord]:
    def fr(fid, mid, ftype, method, fdate, classes, fee, code, cat, source, doc_ids=None, irr=None, pages=1):
        return FilingRecord(
            filing_id=fid, matter_id=mid, filing_type=ftype, submission_method=method, filed_date=fdate,
            classes_paid=classes, fee_amount_usd=fee, status="submitted",
            irregularities=list(irr or []), document_ids=list(doc_ids or []),
            document_type_code=code, category_type_code=cat,
            scan_date_time=fdate + "T09:00:00Z", total_page_quantity=pages, source_system=source,
        )

    return {
        "FR-0001": fr("FR-0001", "TM-2025-0187", "application", "teas_plus", "2025-08-14", 2, 500, "APP", "APP", "TEAS", pages=3),
        "FR-0002": fr("FR-0002", "TM-2025-0166", "application", "teas_plus", "2025-07-01", 1, 250, "APP", "APP", "TEAS", pages=2),
        "FR-0003": fr("FR-0003", "TM-2025-0142", "application", "teas_standard", "2025-06-11", 1, 350, "APP", "APP", "TEAS", pages=2),
        "FR-0004": fr("FR-0004", "TM-2025-0101", "application", "teas_standard", "2025-05-20", 1, 350, "APP", "APP", "TEAS", pages=2),
        "FR-0005": fr("FR-0005", "TM-2025-0099", "application", "teas_plus", "2025-04-15", 1, 250, "APP", "APP", "TEAS", pages=2),
        "FR-0006": fr("FR-0006", "TM-2025-0099", "statement_of_use", "teas_standard", "2025-12-02", 1, 100, "SOU", "APP", "TEAS", doc_ids=["SPEC-GL-1"], pages=2),
        "FR-0007": fr("FR-0007", "TM-2025-0112", "application", "teas_plus", "2025-05-05", 1, 250, "APP", "APP", "TEAS", pages=2),
        "FR-0008": fr("FR-0008", "TM-2023-0042", "application", "teas_standard", "2021-11-01", 1, 350, "APP", "APP", "TEAS", pages=2),
        "FR-0009": fr("FR-0009", "TM-2023-0042", "section_7", "teas_standard", "2026-02-20", 1, 0, "S7", "REG", "TEAS", pages=1),
        "FR-0010": fr("FR-0010", "TM-2024-0311", "application", "teas_plus", "2024-09-10", 1, 250, "APP", "APP", "TEAS", pages=2),
        "FR-0011": fr("FR-0011", "TM-2026-0203", "application", "teas_international", "2025-10-02", 1, 350, "APP", "APP", "TEAS", pages=2),
    }


def _seed_deadlines() -> Dict[str, DocketDeadline]:
    def dd(did, mid, cat, ob, reg, basis, due, grace, ref, status="upcoming"):
        return DocketDeadline(
            deadline_id=did, matter_id=mid, category=cat, obligation=ob, regulation=reg,
            basis_date=basis, due_date=due, grace_end_date=grace, days_remaining=0,
            status=status, entity_ref=ref,
        )

    return {
        "DDL-00011": dd("DDL-00011", "TM-2023-0042", "section_8",
                        "File section 8 declaration of continued use", "15 U.S.C. §1058",
                        "2028-06-20", "2029-06-20", "2029-12-20", "TM-2023-0042"),
        "DDL-00012": dd("DDL-00012", "TM-2023-0042", "section_8_and_9",
                        "File combined section 8 and 9 renewal", "15 U.S.C. §§1058,1059",
                        "2032-06-20", "2033-06-20", "2033-12-20", "TM-2023-0042"),
        "DDL-00021": dd("DDL-00021", "TM-2025-0142", "opposition_period",
                        "Opposition period closes", "15 U.S.C. §1063(a)",
                        "2026-02-17", "2026-03-19", "2026-08-16", "TM-2025-0142"),
        "DDL-00031": dd("DDL-00031", "TM-2025-0101", "sou",
                        "File statement of use or request an extension", "15 U.S.C. §1051(d)",
                        "2026-01-05", "2026-07-04", None, "TM-2025-0101"),
        "DDL-00041": dd("DDL-00041", "TM-2025-0187", "office_action_response",
                        "Respond to non-final office action OA-0030", "37 CFR 2.62",
                        "2026-02-05", "2026-05-06", None, "OA-0030"),
        "DDL-00042": dd("DDL-00042", "TM-2026-0203", "office_action_response",
                        "Respond to non-final office action OA-0029", "37 CFR 2.62",
                        "2026-01-12", "2026-04-12", None, "OA-0029"),
        "DDL-00043": dd("DDL-00043", "TM-2026-0203", "madrid_response",
                        "Holder response to Madrid 66(a) refusal", "TMEP 1904.03(a)",
                        "2026-01-12", "2026-04-12", None, "OA-0029"),
        "DDL-00051": dd("DDL-00051", "TM-2025-0099", "registration",
                        "Registration to issue after accepted statement of use", "15 U.S.C. §1051(d)",
                        "2025-12-02", "2026-03-02", None, "TM-2025-0099"),
        "DDL-00061": dd("DDL-00061", "TM-2025-0112", "opposition_answer",
                        "Answer the notice of opposition", "37 CFR 2.106(b)",
                        "2026-02-20", "2026-04-01", None, "TTAB-91287654"),
        "DDL-00071": dd("DDL-00071", "TM-2024-0311", "petition_to_revive",
                        "Petition to revive the abandoned application", "37 CFR 2.66",
                        "2026-02-01", "2026-04-02", None, "TM-2024-0311"),
    }


def _seed_proceedings() -> Dict[str, OppositionProceeding]:
    return {
        "TTAB-91287654": OppositionProceeding(
            proceeding_id="TTAB-91287654", matter_id="TM-2025-0112", proceeding_type="opposition",
            opposing_party=OpposingParty(name="Beacon Orbital Systems LLC",
                                         address="77 Beacon St, Boston, MA 02108",
                                         counsel_name="C. Counsel"),
            grounds=["likelihood_of_confusion", "descriptiveness"],
            filed_date="2026-02-20", answer_due_date="2026-04-01", status="instituted",
            estta_filings=[EsttaFiling(filed_date="2026-02-20", filing_name="Notice of Opposition", sequence_number=1)],
        ),
    }


def _seed_assignments() -> Dict[str, AssignmentRecord]:
    return {
        "ASG-0001": AssignmentRecord(
            assignment_id="ASG-0001", matter_id="TM-2024-0311", reel_frame="11203/0007",
            conveyance_type="ASSIGNMENT OF ASSIGNORS INTEREST", execution_date="2024-09-01",
            recorded_date="2024-09-05",
            assignors=[AssignmentParty(name="Novaquartz LLC", execution_date="2024-09-01")],
            assignees=[AssignmentParty(name="Novaquartz Holdings LLC")],
            property_numbers=["97100206"], domestic_representative="Example IP Law LLP",
            status="recorded", recorded_by="A. Attorney",
        ),
    }


def _seed_events() -> Dict[str, ProsecutionEvent]:
    def ev(eid, mid, date, code, desc, origin, source, cat, pages=1, url=None):
        return ProsecutionEvent(
            event_id=eid, matter_id=mid, event_date=date, document_type_code=code,
            document_type_code_description=DOC_TYPE_DESCRIPTION.get(code, code), description=desc,
            category_type_code=cat, total_page_quantity=pages, source_system=source, origin=origin,
            document_url=url or ("https://tsdr.example/doc/" + eid),
        )

    return {
        "EV-0001": ev("EV-0001", "TM-2025-0187", "2025-08-14", "APP", "Application filed", "firm", "TEAS", "APP", 3),
        "EV-0002": ev("EV-0002", "TM-2025-0187", "2026-02-05", "ESOA", "Non-final office action mailed", "uspto", "TSDR", "OA", 8),
        "EV-0003": ev("EV-0003", "TM-2025-0166", "2025-07-01", "APP", "Application filed", "firm", "TEAS", "APP", 2),
        "EV-0004": ev("EV-0004", "TM-2025-0166", "2026-02-10", "PUB", "Approved for publication", "uspto", "TSDR", "PUB", 1),
        "EV-0005": ev("EV-0005", "TM-2025-0142", "2025-06-11", "APP", "Application filed", "firm", "TEAS", "APP", 2),
        "EV-0006": ev("EV-0006", "TM-2025-0142", "2026-02-17", "PUB", "Published for opposition", "uspto", "TSDR", "PUB", 1),
        "EV-0007": ev("EV-0007", "TM-2025-0101", "2025-05-20", "APP", "Application filed", "firm", "TEAS", "APP", 2),
        "EV-0008": ev("EV-0008", "TM-2025-0101", "2026-01-05", "NOA", "Notice of allowance issued", "uspto", "TSDR", "PUB", 2),
        "EV-0009": ev("EV-0009", "TM-2025-0099", "2025-04-15", "APP", "Application filed", "firm", "TEAS", "APP", 2),
        "EV-0010": ev("EV-0010", "TM-2025-0099", "2025-12-02", "SOU", "Statement of use filed", "firm", "TEAS", "APP", 2),
        "EV-0011": ev("EV-0011", "TM-2025-0112", "2025-05-05", "APP", "Application filed", "firm", "TEAS", "APP", 2),
        "EV-0012": ev("EV-0012", "TM-2025-0112", "2026-02-20", "OPP", "Notice of opposition instituted", "ttab", "TTAB", "TTAB", 6),
        "EV-0013": ev("EV-0013", "TM-2023-0042", "2021-11-01", "APP", "Application filed", "firm", "TEAS", "APP", 2),
        "EV-0014": ev("EV-0014", "TM-2023-0042", "2023-06-20", "REG", "Registration certificate issued", "uspto", "TSDR", "REG", 1),
        "EV-0015": ev("EV-0015", "TM-2023-0042", "2026-02-20", "S7", "Section 7 amendment filed", "firm", "TEAS", "REG", 1),
        "EV-0016": ev("EV-0016", "TM-2024-0311", "2024-09-10", "APP", "Application filed", "firm", "TEAS", "APP", 2),
        "EV-0017": ev("EV-0017", "TM-2024-0311", "2026-02-01", "ABN", "Abandoned for failure to respond", "uspto", "TSDR", "APP", 1),
        "EV-0018": ev("EV-0018", "TM-2026-0203", "2025-10-02", "APP", "Application filed", "firm", "TEAS", "APP", 2),
        "EV-0019": ev("EV-0019", "TM-2026-0203", "2026-01-12", "ESOA", "Non-final office action mailed", "uspto", "TSDR", "OA", 5),
    }


def _seed_registry_marks() -> Dict[str, RegistryMark]:
    return {
        "90012345": RegistryMark(
            ApplicationNumber="90012345", ApplicationDate="2020-01-09", RegistrationNumber="6012345",
            RegistrationDate="2020-09-01", MarkVerbalElementText="NORTHWND", MarkDrawingCode="3000",
            MarkCurrentStatusCode=700, MarkCurrentStatusExternalDescriptionText="REGISTERED",
            MarkCurrentStatusDate="2020-09-01",
            GoodsAndServices=[RegistryGoodsService(InternationalClass=9,
                                                   GoodsAndServicesText="Computer software for logistics tracking",
                                                   Basis="1(a)")],
            Owners=[RegistryOwner(PartyName="Northwnd Systems LLC", PartyType="Owner")],
            liveDead="LIVE",
        ),
        "90111222": RegistryMark(
            ApplicationNumber="90111222", ApplicationDate="2021-04-19", RegistrationNumber="6500123",
            RegistrationDate="2022-01-11", MarkVerbalElementText="NORTHWIND EXPRESS", MarkDrawingCode="4000",
            MarkCurrentStatusCode=700, MarkCurrentStatusExternalDescriptionText="REGISTERED",
            MarkCurrentStatusDate="2022-01-11",
            GoodsAndServices=[RegistryGoodsService(InternationalClass=39,
                                                   GoodsAndServicesText="Freight forwarding services",
                                                   Basis="1(a)"),
                              RegistryGoodsService(InternationalClass=9,
                                                   GoodsAndServicesText="Navigation software for freight carriers",
                                                   Basis="1(a)")],
            Owners=[RegistryOwner(PartyName="Northwind Express Inc.", PartyType="Owner")],
            liveDead="LIVE",
        ),
        "90222333": RegistryMark(
            ApplicationNumber="90222333", ApplicationDate="2025-02-03", RegistrationNumber=None,
            RegistrationDate=None, MarkVerbalElementText="HARBORLIGHT", MarkDrawingCode="3000",
            MarkCurrentStatusCode=641, MarkCurrentStatusExternalDescriptionText="NON-FINAL ACTION - MAILED",
            MarkCurrentStatusDate="2025-11-04",
            GoodsAndServices=[RegistryGoodsService(InternationalClass=9,
                                                   GoodsAndServicesText="Marine lighting control software",
                                                   Basis="1(b)")],
            Owners=[RegistryOwner(PartyName="Harborlight Technologies LLC", PartyType="Applicant")],
            liveDead="LIVE",
        ),
        "90333444": RegistryMark(
            ApplicationNumber="90333444", ApplicationDate="2017-06-22", RegistrationNumber="5500999",
            RegistrationDate="2018-03-06", MarkVerbalElementText="ORBITALINC", MarkDrawingCode="4000",
            MarkCurrentStatusCode=710, MarkCurrentStatusExternalDescriptionText="CANCELLED - SECTION 8",
            MarkCurrentStatusDate="2026-01-15",
            GoodsAndServices=[RegistryGoodsService(InternationalClass=42,
                                                   GoodsAndServicesText="Cloud computing services for telemetry",
                                                   Basis="1(a)")],
            Owners=[RegistryOwner(PartyName="Orbitalinc Corp.", PartyType="Owner")],
            liveDead="DEAD",
        ),
    }


class TrademarkDeskState(BaseModel):
    """Complete state of the trademark prosecution desk."""

    current_time: str = Field(default="2026-03-02T09:00:00Z", description="Current simulated time, ISO-8601.")
    practice_profile: PracticeProfile = Field(
        default_factory=PracticeProfile, description="Read-only practice configuration; never mutated."
    )
    matters: Dict[str, TmMatter] = Field(default_factory=_seed_matters, description="Matters keyed by matter_id.")
    mark_classes: Dict[str, MarkClass] = Field(
        default_factory=_seed_mark_classes, description="Mark classes keyed by mark_class_id."
    )
    office_actions: Dict[str, OfficeAction] = Field(
        default_factory=_seed_office_actions, description="Office actions keyed by office_action_id."
    )
    filings: Dict[str, FilingRecord] = Field(
        default_factory=_seed_filings, description="Filing records keyed by filing_id."
    )
    extension_requests: Dict[str, ExtensionRequest] = Field(
        default_factory=dict, description="Statement-of-Use extension requests keyed by extension_id."
    )
    proceedings: Dict[str, OppositionProceeding] = Field(
        default_factory=_seed_proceedings, description="TTAB proceedings keyed by proceeding_id."
    )
    assignments: Dict[str, AssignmentRecord] = Field(
        default_factory=_seed_assignments, description="Assignment records keyed by assignment_id."
    )
    deadlines: Dict[str, DocketDeadline] = Field(
        default_factory=_seed_deadlines, description="Docket deadlines keyed by deadline_id."
    )
    events: Dict[str, ProsecutionEvent] = Field(
        default_factory=_seed_events, description="Prosecution history entries keyed by event_id."
    )
    registry_marks: Dict[str, RegistryMark] = Field(
        default_factory=_seed_registry_marks, description="Citeable register marks keyed by ApplicationNumber."
    )
    next_matter_seq: int = Field(default=312, ge=0, description="Next matter sequence number.")
    next_mark_class_seq: int = Field(default=11, ge=0, description="Next mark-class sequence number.")
    next_office_action_seq: int = Field(default=31, ge=0, description="Next office-action sequence number.")
    next_filing_seq: int = Field(default=12, ge=0, description="Next filing sequence number.")
    next_extension_seq: int = Field(default=1, ge=0, description="Next extension sequence number.")
    next_assignment_seq: int = Field(default=2, ge=0, description="Next assignment sequence number.")
    next_deadline_seq: int = Field(default=80, ge=0, description="Next deadline sequence number.")
    next_event_seq: int = Field(default=20, ge=0, description="Next prosecution-event sequence number.")
    next_serial_seq: int = Field(default=900000, ge=0, description="Next serial-number sequence number.")


# --------------------------------------------------------------------------
# authoring policy
# --------------------------------------------------------------------------
AUTHORING_POLICY: Dict[str, object] = {
    "seed": [
        "/practice_profile",
        "/matters",
        "/mark_classes",
        "/office_actions",
        "/filings",
        "/extension_requests",
        "/proceedings",
        "/assignments",
        "/deadlines",
        "/events",
        "/registry_marks",
        "/next_matter_seq",
        "/next_mark_class_seq",
        "/next_office_action_seq",
        "/next_filing_seq",
        "/next_extension_seq",
        "/next_assignment_seq",
        "/next_deadline_seq",
        "/next_event_seq",
        "/next_serial_seq",
    ],
    "advance": [
        "/office_actions",
        "/proceedings",
        "/assignments",
        "/events",
        "/registry_marks",
        "/deadlines",
        "/filings",
    ],
    "protected": [
        "/practice_profile/firm_name",
        "/practice_profile/firm_customer_number",
        "/practice_profile/today",
        "/matters/*/matter_id",
        "/matters/*/serial_number",
        "/matters/*/created_at",
        "/deadlines/*/deadline_id",
        "/events/*/event_id",
        "/filings/*/filing_id",
    ],
    "collections": {
        "/matters": {"key": "matter_id", "counter": "/next_matter_seq", "counter_pattern": r"TM-\d{4}-(\d{4})"},
        "/mark_classes": {"key": "mark_class_id", "counter": "/next_mark_class_seq", "counter_pattern": r"MC-(\d{4})"},
        "/office_actions": {"key": "office_action_id", "counter": "/next_office_action_seq", "counter_pattern": r"OA-(\d{4})"},
        "/filings": {"key": "filing_id", "counter": "/next_filing_seq", "counter_pattern": r"FR-(\d{4})"},
        "/extension_requests": {"key": "extension_id", "counter": "/next_extension_seq", "counter_pattern": r"EXT-(\d{4})"},
        "/proceedings": {"key": "proceeding_id"},
        "/assignments": {"key": "assignment_id", "counter": "/next_assignment_seq", "counter_pattern": r"ASG-(\d{4})"},
        "/deadlines": {"key": "deadline_id", "counter": "/next_deadline_seq", "counter_pattern": r"DDL-(\d{5})"},
        "/events": {"key": "event_id", "counter": "/next_event_seq", "counter_pattern": r"EV-(\d{4})"},
        "/registry_marks": {"key": "ApplicationNumber"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate a Seed/Advance payload against the desk's domain invariants."""
    if mode not in ("seed", "advance"):
        raise ValueError("authoring mode must be 'seed' or 'advance'")

    matters = after.get("matters") or {}
    if not isinstance(matters, dict):
        raise ValueError("matters must be a mapping keyed by matter_id")

    serials: Dict[str, str] = {}
    registrations: Dict[str, str] = {}

    for mid, matter in matters.items():
        if not isinstance(matter, dict):
            raise ValueError("matter %s must be an object" % mid)
        if matter.get("matter_id") != mid:
            raise ValueError("matter %s carries mismatched matter_id %r" % (mid, matter.get("matter_id")))

        code = matter.get("status_code")
        meta = STATUS_TABLE.get(code)
        if meta is None:
            raise ValueError("matter %s has unknown status_code %r" % (mid, code))
        if matter.get("status_description") != meta["description"]:
            raise ValueError("matter %s status_description %r disagrees with status_code %s; expected %r"
                             % (mid, matter.get("status_description"), code, meta["description"]))
        if matter.get("tm5_status_descriptor") != meta["tm5"]:
            raise ValueError("matter %s TM5 descriptor %r disagrees with status_code %s; expected %r"
                             % (mid, matter.get("tm5_status_descriptor"), code, meta["tm5"]))
        if matter.get("tm5_status_descriptor") not in TM5_DESCRIPTORS:
            raise ValueError("matter %s uses a TM5 descriptor outside the 13 legal values" % mid)
        if matter.get("live_dead") != meta["live_dead"]:
            raise ValueError("matter %s live_dead %r disagrees with status_code %s; expected %r"
                             % (mid, matter.get("live_dead"), code, meta["live_dead"]))

        bases = matter.get("filing_bases") or []
        for basis in bases:
            if basis not in FILING_BASES:
                raise ValueError("matter %s declares unknown filing basis %r" % (mid, basis))
        if "66(a)" in bases and len(bases) > 1:
            raise ValueError("matter %s combines 66(a) with another filing basis" % mid)

        serial = matter.get("serial_number")
        if serial in serials:
            raise ValueError("serial number %s is docked to both %s and %s" % (serial, serials[serial], mid))
        serials[serial] = mid

        registration = matter.get("registration_number")
        if registration:
            if registration in registrations:
                raise ValueError("registration number %s is used twice" % registration)
            registrations[registration] = mid

        if matter.get("publication_date") and not matter.get("opposition_deadline"):
            raise ValueError("matter %s has a publication date without an opposition deadline" % mid)
        if matter.get("notice_of_allowance_date") and not matter.get("sou_deadline"):
            raise ValueError("matter %s has a notice of allowance without a statement-of-use deadline" % mid)
        if code in (700, 701, 702, 703, 706, 710, 800) and not matter.get("registration_number"):
            raise ValueError("matter %s is in a registered status without a registration number" % mid)
        if code in (600, 601, 602, 605, 606):
            if matter.get("live_dead") != "DEAD":
                raise ValueError("matter %s is in an abandoned status but not flagged DEAD" % mid)
            if not matter.get("abandonment_date"):
                raise ValueError("matter %s is abandoned without an abandonment date" % mid)

    classes = after.get("mark_classes") or {}
    for cid, kls in classes.items():
        if not isinstance(kls, dict) or kls.get("mark_class_id") != cid:
            raise ValueError("mark class %s carries a mismatched mark_class_id" % cid)
        if kls.get("matter_id") not in matters:
            raise ValueError("mark class %s references unknown matter %s" % (cid, kls.get("matter_id")))
        if kls.get("basis") not in FILING_BASES:
            raise ValueError("mark class %s declares unknown basis %r" % (cid, kls.get("basis")))
        if kls.get("class_number") not in NICE_CLASSES:
            raise ValueError("mark class %s uses Nice class %r outside the supported table" % (cid, kls.get("class_number")))
        if kls.get("basis") == "1(a)" and not (kls.get("first_use_in_commerce_date") and kls.get("first_use_anywhere_date")):
            raise ValueError("mark class %s claims 1(a) without first-use dates" % cid)

    for collection in ("office_actions", "filings", "extension_requests", "proceedings", "assignments",
                       "deadlines", "events"):
        rows = after.get(collection) or {}
        if not isinstance(rows, dict):
            raise ValueError("%s must be a mapping keyed by id" % collection)
        for rid, row in rows.items():
            if not isinstance(row, dict):
                raise ValueError("%s row %s must be an object" % (collection, rid))
            if row.get("matter_id") not in matters:
                raise ValueError("%s row %s references unknown matter %s" % (collection, rid, row.get("matter_id")))

    for did, deadline in (after.get("deadlines") or {}).items():
        if deadline.get("category") not in DEADLINE_CATEGORIES:
            raise ValueError("deadline %s uses unknown category %r" % (did, deadline.get("category")))
        if deadline.get("grace_end_date") and deadline["grace_end_date"] < deadline["due_date"]:
            raise ValueError("deadline %s grace period ends before its due date" % did)

    for aid, assignment in (after.get("assignments") or {}).items():
        if not (assignment.get("assignors") and assignment.get("assignees")):
            raise ValueError("assignment %s lacks assignors or assignees" % aid)
        if assignment.get("conveyance_type") not in CONVEYANCE_TYPES:
            raise ValueError("assignment %s uses unknown conveyance type" % aid)

    if mode == "advance":
        for collection in ("events", "filings", "assignments", "office_actions"):
            prior = before.get(collection) or {}
            current = after.get(collection) or {}
            for rid, row in prior.items():
                if rid not in current:
                    raise ValueError("advance may not remove committed %s %s" % (collection[:-1], rid))
                if current[rid] != row:
                    raise ValueError("advance may not rewrite committed %s %s" % (collection[:-1], rid))
        for mid, matter in (before.get("matters") or {}).items():
            now = matters.get(mid)
            if now is None:
                raise ValueError("advance may not remove matter %s" % mid)
            for field in ("matter_id", "serial_number", "filing_date", "client_name", "created_at"):
                if now.get(field) != matter.get(field):
                    raise ValueError("advance may not change matter identity field %s of %s" % (field, mid))


DATABASE_SCHEMA = [
    PracticeProfile,
    TmMatter,
    MarkClass,
    OfficeAction,
    FilingRecord,
    ExtensionRequest,
    OppositionProceeding,
    AssignmentRecord,
    DocketDeadline,
    ProsecutionEvent,
    RegistryMark,
    TrademarkDeskState,
]


# --------------------------------------------------------------------------
# environment
# --------------------------------------------------------------------------
class TrademarkProsecutionDesk:
    """The trademark prosecution and post-registration docketing desk."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = TrademarkDeskState(**config)

    # -- private helpers ---------------------------------------------------
    def _today(self):
        return _dt.date.fromisoformat(self.config.practice_profile.today)

    def _today_str(self):
        return self.config.practice_profile.today

    def _profile(self):
        return self.config.practice_profile

    def _next(self, attr, prefix, width):
        n = getattr(self.config, attr)
        setattr(self.config, attr, n + 1)
        return "%s%0*d" % (prefix, width, n)

    def _opt(self, value):
        """Treat a blank optional string as an omitted argument."""
        if not isinstance(value, str):
            return value
        cleaned = value.strip()
        return cleaned if cleaned else None

    def _matter(self, matter_id):
        """Resolve a matter by docket id, serial number or registration number."""
        reference = self._opt(matter_id)
        if reference is None:
            return None
        matter = self.config.matters.get(reference)
        if matter is not None:
            return matter
        for candidate in sorted(self.config.matters.values(), key=lambda m: m.matter_id):
            if candidate.serial_number == reference or candidate.registration_number == reference:
                return candidate
        return None

    def _classes(self, matter_id, active_only=False):
        rows = [c for c in self.config.mark_classes.values() if c.matter_id == matter_id]
        if active_only:
            rows = [c for c in rows if c.status == "active"]
        return sorted(rows, key=lambda c: c.mark_class_id)

    def _sync_class_count(self, matter):
        matter.class_count = len(self._classes(matter.matter_id, active_only=True))

    def _default_classes(self, matter):
        """Active class count used whenever a caller omits classes_paid."""
        active = len(self._classes(matter.matter_id, active_only=True))
        return active if active > 0 else max(1, matter.class_count)

    def _apply_status(self, matter, code, tm5=None, location=None):
        meta = STATUS_TABLE[code]
        matter.status_code = code
        matter.status_description = meta["description"]
        matter.tm5_status_descriptor = tm5 or meta["tm5"]
        matter.live_dead = meta["live_dead"]
        matter.current_location = location or meta["location"]
        matter.status_date = self._today_str()
        matter.updated_at = self.config.current_time

    def _touch(self, matter):
        matter.updated_at = self.config.current_time

    def _status_view(self, matter):
        """Return the four status fields that must always move together."""
        return {
            "status_code": matter.status_code,
            "status_description": matter.status_description,
            "tm5_status_descriptor": matter.tm5_status_descriptor,
            "live_dead": matter.live_dead,
        }

    def _docket_register_step(self, matter, action_type, event_date):
        """Advance the register-code machine one canonical step, opening no response clock."""
        targets = {"assigned_to_examiner": 638, "approved_for_publication": 680}
        allowed = {
            "assigned_to_examiner": (630,),
            "approved_for_publication": (616, 638, 641, 661, 663),
        }
        settled = {"assigned_to_examiner": (638,), "approved_for_publication": (680, 686)}
        target = targets[action_type]
        if matter.status_code in settled[action_type]:
            return {
                "matter_id": matter.matter_id,
                "action_type": action_type,
                "office_action_id": None,
                "issue_date": event_date,
                "status": "already_recorded",
                "idempotent": True,
                "matter_status": self._status_view(matter),
                "event": None,
                "deadlines_created": [],
            }
        if matter.status_code not in allowed[action_type]:
            return _error(409, "TRANSITION_NOT_ALLOWED",
                          "Matter %s is in status %s; the register step %s may not be taken from there."
                          % (matter.matter_id, matter.status_code, action_type),
                          regulation="TMEP 1108",
                          details={"matter_id": matter.matter_id, "status_code": matter.status_code,
                                   "action_type": action_type,
                                   "allowed_from": list(allowed[action_type])})
        self._apply_status(matter, target)
        matter.status_date = event_date
        if action_type == "assigned_to_examiner":
            doc_code, category = "ESOA", "OA"
            description = "Application assigned to an examining attorney"
        else:
            doc_code, category = "PUB", "PUB"
            description = "Approved for publication"
        event = self._event(matter.matter_id, event_date, doc_code, description, "uspto", "TSDR",
                            category, 1)
        return {
            "matter_id": matter.matter_id,
            "action_type": action_type,
            "office_action_id": None,
            "issue_date": event_date,
            "status": matter.status_description,
            "matter_status": self._status_view(matter),
            "event": {"event_id": event.event_id, "document_type_code": event.document_type_code,
                      "description": event.description},
            "deadlines_created": [],
        }

    def _event(self, matter_id, event_date, code, description, origin, source_system, category, pages=1, url=None):
        eid = self._next("next_event_seq", "EV-", 4)
        self.config.events[eid] = ProsecutionEvent(
            event_id=eid, matter_id=matter_id, event_date=event_date, document_type_code=code,
            document_type_code_description=DOC_TYPE_DESCRIPTION.get(code, code), description=description,
            category_type_code=category, total_page_quantity=pages, source_system=source_system,
            origin=origin, document_url=url or ("https://tsdr.example/doc/" + eid),
        )
        return self.config.events[eid]

    def _deadline(self, matter_id, category, obligation, regulation, basis_date, due_date,
                  entity_ref, grace_end_date=None):
        did = self._next("next_deadline_seq", "DDL-", 5)
        row = DocketDeadline(
            deadline_id=did, matter_id=matter_id, category=category, obligation=obligation,
            regulation=regulation, basis_date=basis_date, due_date=due_date,
            grace_end_date=grace_end_date, days_remaining=(_parse_date(due_date) - self._today()).days,
            status="upcoming", entity_ref=entity_ref,
        )
        self.config.deadlines[did] = row
        return row

    def _open_deadline(self, matter_id, category, entity_ref=None):
        for row in sorted(self.config.deadlines.values(), key=lambda d: d.deadline_id):
            if row.matter_id != matter_id or row.category != category:
                continue
            if row.status in ("met", "waived"):
                continue
            if entity_ref is not None and row.entity_ref != entity_ref:
                continue
            return row
        return None

    def _view_deadline(self, row, horizon=None):
        today = self._today()
        due = _parse_date(row.due_date)
        days = (due - today).days if due else 0
        if row.status in ("met", "waived", "missed"):
            status = row.status
        elif days < 0:
            status = "overdue"
        elif horizon is not None and days <= horizon:
            status = "due_soon"
        else:
            status = "upcoming"
        return {
            "deadline_id": row.deadline_id,
            "matter_id": row.matter_id,
            "category": row.category,
            "obligation": row.obligation,
            "regulation": row.regulation,
            "basis_date": row.basis_date,
            "due_date": row.due_date,
            "grace_end_date": row.grace_end_date,
            "days_remaining": days,
            "status": status,
            "entity_ref": row.entity_ref,
        }

    def _open_deadline_views(self, matter_id):
        rows = [d for d in self.config.deadlines.values()
                if d.matter_id == matter_id and d.status not in ("met", "waived")]
        return sorted(rows, key=lambda d: (d.due_date, d.deadline_id))

    def _next_due(self, matter_id):
        rows = self._open_deadline_views(matter_id)
        if not rows:
            return None
        row = rows[0]
        today = self._today()
        due = _parse_date(row.due_date)
        days = (due - today).days if due else 0
        view = {
            "category": row.category,
            "due_date": row.due_date,
            "days_remaining": days,
            "is_overdue": days < 0,
        }
        if row.grace_end_date:
            view["grace_end_date"] = row.grace_end_date
        return view

    def _live_proceeding(self, matter_id):
        for row in sorted(self.config.proceedings.values(), key=lambda p: p.proceeding_id):
            if row.matter_id != matter_id:
                continue
            if row.status in ("decided_for_applicant", "decided_against_applicant", "dismissed", "settled"):
                continue
            return row
        return None

    def _released(self, matter_id):
        return any(e.matter_id == matter_id and e.origin == "uspto" for e in self.config.events.values())

    def _mark_projection(self, matter):
        classes = self._classes(matter.matter_id, active_only=True)
        return {
            "ApplicationNumber": matter.serial_number,
            "ApplicationDate": matter.filing_date,
            "RegistrationNumber": matter.registration_number,
            "RegistrationDate": matter.registration_date,
            "MarkVerbalElementText": matter.mark_text,
            "MarkDrawingCode": matter.mark_drawing_code,
            "MarkCurrentStatusCode": matter.status_code,
            "MarkCurrentStatusExternalDescriptionText": matter.status_description,
            "MarkCurrentStatusDate": matter.status_date,
            "GoodsAndServices": [
                {"InternationalClass": c.class_number, "GoodsAndServicesText": c.goods_services_text,
                 "Basis": c.basis}
                for c in classes
            ],
            "Owners": [{"PartyName": o.name, "PartyType": o.party_type} for o in matter.applicants_owners],
            "liveDead": matter.live_dead,
        }

    def _all_marks(self):
        marks = []
        for matter in self.config.matters.values():
            if self._released(matter.matter_id):
                marks.append(self._mark_projection(matter))
        for row in self.config.registry_marks.values():
            marks.append(row.model_dump())
        return sorted(marks, key=lambda m: m["ApplicationNumber"])

    def _find_mark(self, serial_number=None, registration_number=None):
        for mark in self._all_marks():
            if serial_number and mark["ApplicationNumber"] == serial_number:
                return mark
            if registration_number and mark.get("RegistrationNumber") == registration_number:
                return mark
        for matter in sorted(self.config.matters.values(), key=lambda m: m.matter_id):
            if serial_number and matter.serial_number == serial_number:
                return self._mark_projection(matter)
            if registration_number and matter.registration_number == registration_number:
                return self._mark_projection(matter)
        return None

    def _field_sync_warnings(self, matter_id):
        firm = [e for e in self.config.events.values() if e.matter_id == matter_id and e.origin == "firm"]
        register = [e for e in self.config.events.values()
                    if e.matter_id == matter_id and e.origin in ("uspto", "ttab")]
        if not firm:
            return []
        latest_firm = sorted(firm, key=lambda e: (e.event_date, e.event_id))[-1]
        latest_reg = sorted(register, key=lambda e: (e.event_date, e.event_id))[-1] if register else None
        if latest_reg is not None and latest_reg.event_date >= latest_firm.event_date:
            return []
        field = "TradeMarkAppln.ProsecutionHistoryEntry"
        if latest_firm.document_type_code == "ROA":
            field = "TradeMarkAppln.GoodsAndServices"
        return [{
            "field": field,
            "message": "%s docketed %s has not been transmitted to the register."
                       % (latest_firm.description, latest_firm.event_date),
            "regulation": "37 CFR 2.35(b)",
        }]

    def _fee(self, code, default=0):
        return int(self.config.practice_profile.fee_schedule_usd.get(code, default))

    def _app_fee(self, method, classes):
        if method == "teas_plus":
            return self._fee("teas_plus_base_per_class") * classes
        return self._fee("teas_standard_base_per_class") * classes

    def _record_filing(self, matter_id, filing_type, method, filed_date, classes_paid, fee,
                       code, category, source, document_ids=None, irregularities=None, pages=1,
                       external_id=None):
        fid = self._next("next_filing_seq", "FR-", 4)
        row = FilingRecord(
            filing_id=fid, matter_id=matter_id, filing_type=filing_type, submission_method=method,
            filed_date=filed_date, classes_paid=classes_paid, fee_amount_usd=fee, status="submitted",
            irregularities=list(irregularities or []), document_ids=list(document_ids or []),
            document_type_code=code, category_type_code=category,
            scan_date_time=filed_date + "T09:00:00Z", total_page_quantity=pages,
            source_system=source, external_id=external_id,
        )
        self.config.filings[fid] = row
        return row

    # ==================================================================
    # discovery / configuration
    # ==================================================================
    @tool
    def get_practice_profile(self) -> dict:
        """Return the practice docketing configuration and the simulated clock.

        Returns:
            Dictionary with firm_name, firm_customer_number, attorney_of_record,
            docketing_email, policy_windows, fee_schedule_usd and today.
        """
        return self.config.practice_profile.model_dump()

    @tool
    def get_reference_data(self, table: Optional[str] = None, query: Optional[str] = None, limit: int = 50) -> dict:
        """Return rows of a controlled-vocabulary lookup table.

        Args:
            table: Lookup table name; omit to return every table.
            query: Case-insensitive substring filter applied to the returned rows.
            limit: Maximum rows returned per table.

        Returns:
            Dictionary with the requested table rows, or an UNKNOWN_TABLE error.
        """
        tables = _reference_tables()
        if table is not None and table not in tables:
            return _error(404, "UNKNOWN_TABLE", "No lookup table named '%s' exists." % table,
                          details={"table": table})
        wanted = {table: tables[table]} if table is not None else tables

        def keep(row):
            if not query:
                return True
            needle = str(query).lower()
            return any(needle in str(v).lower() for v in row.values())

        def rows_of(name):
            rows = [r for r in wanted[name] if keep(r)]
            return rows[:limit]

        if table is not None:
            rows = rows_of(table)
            return {"table": table, "total-results": len(rows), "items": rows}
        return {
            "total-results": sum(len(rows_of(n)) for n in wanted),
            "tables": {name: {"total-results": len(rows_of(name)), "items": rows_of(name)} for name in sorted(wanted)},
        }

    @tool
    def list_matters(self, status_code: Optional[int] = None, live_dead: Optional[str] = None,
                     tm5_status_descriptor: Optional[str] = None, owner_query: Optional[str] = None,
                     due_before: Optional[str] = None, overdue_only: bool = False,
                     page_size: int = 20, page_token: Optional[str] = None) -> dict:
        """List matters in a TSDR multi-status envelope, each carrying its next due date.

        Args:
            status_code: Filter to a TSDR status code.
            live_dead: LIVE | DEAD filter.
            tm5_status_descriptor: Filter to a TM5 Common Status Descriptor.
            owner_query: Substring match against client/owner name.
            due_before: Keep only matters whose next deadline falls on or before this date.
            overdue_only: Keep only matters with an overdue deadline.
            page_size: Rows per page, 1-100.
            page_token: Opaque cursor returned by the previous page.

        Returns:
            Dictionary with transactionList, size, oversized and missedElements.
        """
        if live_dead is not None and live_dead not in ("LIVE", "DEAD"):
            return _error(400, "INVALID_FILTER", "Filter combination is not recognized.",
                          details={"live_dead": live_dead})
        if tm5_status_descriptor is not None and tm5_status_descriptor not in TM5_DESCRIPTORS:
            return _error(400, "INVALID_FILTER", "Filter combination is not recognized.",
                          details={"tm5_status_descriptor": tm5_status_descriptor})
        if status_code is not None and status_code not in STATUS_TABLE:
            return _error(400, "INVALID_FILTER", "Filter combination is not recognized.",
                          details={"status_code": status_code})
        if not isinstance(page_size, int) or page_size < 1 or page_size > 100:
            return _error(400, "INVALID_FILTER", "page_size must be between 1 and 100.",
                          details={"page_size": page_size})
        cutoff = None
        if due_before is not None:
            cutoff = _parse_date(due_before)
            if cutoff is None:
                return _error(400, "INVALID_FILTER", "due_before must be an ISO-8601 date.",
                              details={"due_before": due_before})

        rows = []
        for matter in sorted(self.config.matters.values(), key=lambda m: m.matter_id):
            if status_code is not None and matter.status_code != status_code:
                continue
            if live_dead is not None and matter.live_dead != live_dead:
                continue
            if tm5_status_descriptor is not None and matter.tm5_status_descriptor != tm5_status_descriptor:
                continue
            if owner_query:
                needle = owner_query.lower()
                names = [matter.client_name] + [o.name for o in matter.applicants_owners]
                if not any(needle in (n or "").lower() for n in names):
                    continue
            next_due = self._next_due(matter.matter_id)
            if overdue_only and not (next_due and next_due["is_overdue"]):
                continue
            if cutoff is not None:
                if not next_due or _parse_date(next_due["due_date"]) > cutoff:
                    continue
            rows.append({
                "matter_id": matter.matter_id,
                "serial_number": matter.serial_number,
                "mark_text": matter.mark_text,
                "client_name": matter.client_name,
                "status_code": matter.status_code,
                "status_description": matter.status_description,
                "tm5_status_descriptor": matter.tm5_status_descriptor,
                "live_dead": matter.live_dead,
                "status_date": matter.status_date,
                "next_due": next_due,
            })

        start = 0
        if page_token:
            try:
                start = int(page_token)
            except (TypeError, ValueError):
                return _error(400, "INVALID_FILTER", "page_token is not a valid cursor.",
                              details={"page_token": page_token})
        page = rows[start:start + page_size]
        out = {"transactionList": page, "size": len(page), "oversized": False, "missedElements": []}
        if start + page_size < len(rows):
            out["page_token"] = str(start + page_size)
        return out

    @tool
    def get_matter(self, matter_id: Optional[str] = None, serial_number: Optional[str] = None,
                   registration_number: Optional[str] = None) -> dict:
        """Return the full docket record for one matter, with every nested child.

        Args:
            matter_id: Firm docket id, e.g. TM-2025-0187.
            serial_number: USPTO application serial number.
            registration_number: USPTO registration number.

        Returns:
            Dictionary with the matter fields plus nested child collections and counts.
        """
        supplied = [v for v in (matter_id, serial_number, registration_number) if v]
        if len(supplied) != 1:
            return _error(400, "INVALID_IDENTIFIER",
                          "Supply exactly one of matter_id, serial_number or registration_number.",
                          details={"matter_id": matter_id, "serial_number": serial_number,
                                   "registration_number": registration_number})
        found = None
        for matter in sorted(self.config.matters.values(), key=lambda m: m.matter_id):
            if matter_id and matter.matter_id == matter_id:
                found = matter
                break
            if serial_number and matter.serial_number == serial_number:
                found = matter
                break
            if registration_number and matter.registration_number == registration_number:
                found = matter
                break
        if found is None:
            if matter_id:
                return _error(404, "MATTER_NOT_FOUND", "No matter with id %s." % matter_id,
                              details={"matter_id": matter_id})
            if serial_number:
                return _error(404, "MATTER_NOT_FOUND", "No matter matches serial number %s." % serial_number,
                              details={"serial_number": serial_number})
            return _error(404, "MATTER_NOT_FOUND", "No matter matches registration number %s." % registration_number,
                          details={"registration_number": registration_number})

        mid = found.matter_id
        classes = [c.model_dump() for c in self._classes(mid)]
        actions = sorted([a for a in self.config.office_actions.values() if a.matter_id == mid],
                         key=lambda a: a.office_action_id)
        filings = sorted([f for f in self.config.filings.values() if f.matter_id == mid],
                         key=lambda f: f.filing_id)
        extensions = sorted([e for e in self.config.extension_requests.values() if e.matter_id == mid],
                            key=lambda e: e.extension_id)
        proceedings = sorted([p for p in self.config.proceedings.values() if p.matter_id == mid],
                             key=lambda p: p.proceeding_id)
        assignments = sorted([a for a in self.config.assignments.values() if a.matter_id == mid],
                             key=lambda a: a.assignment_id)

        data = found.model_dump()
        data["mark_classes"] = classes
        data["office_actions"] = [a.model_dump() for a in actions]
        data["filings"] = [f.model_dump() for f in filings]
        data["extension_requests"] = [e.model_dump() for e in extensions]
        data["proceedings"] = [p.model_dump() for p in proceedings]
        data["assignments"] = [a.model_dump() for a in assignments]
        data["deadlines"] = [self._view_deadline(d) for d in self._open_deadline_views(mid)]
        data["counts"] = {
            "mark_classes": len(classes),
            "office_actions": len(actions),
            "filings": len(filings),
            "extension_requests": len(extensions),
            "proceedings": len(proceedings),
            "assignments": len(assignments),
        }
        return data

    @tool
    def list_deadlines(self, matter_id: Optional[str] = None, category: Optional[str] = None,
                       horizon_days: int = 30, include_overdue: bool = True) -> dict:
        """List open docket obligations computed against the practice clock.

        Args:
            matter_id: Restrict to one matter; omit for the whole portfolio.
            category: Filter to a deadline category.
            horizon_days: Only rows due within this many days.
            include_overdue: Include rows already past due.

        Returns:
            Dictionary with as_of and the computed deadline rows.
        """
        matter = None
        if self._opt(matter_id) is not None:
            matter = self._matter(matter_id)
            if matter is None:
                return _error(404, "MATTER_NOT_FOUND", "No matter with id %s." % matter_id,
                              details={"matter_id": matter_id})
        category = self._opt(category)
        if category is not None and category not in DEADLINE_CATEGORIES:
            return _error(400, "INVALID_FILTER", "Unknown deadline category.",
                          details={"category": category})
        today = self._today()
        rows = []
        for row in sorted(self.config.deadlines.values(), key=lambda d: (d.due_date, d.deadline_id)):
            if matter is not None and row.matter_id != matter.matter_id:
                continue
            if category is not None and row.category != category:
                continue
            if row.status in ("met", "waived"):
                continue
            due = _parse_date(row.due_date)
            if due is None:
                continue
            days = (due - today).days
            if days < 0 and not include_overdue:
                continue
            if days > horizon_days:
                continue
            rows.append(self._view_deadline(row, horizon=horizon_days))
        return {"as_of": self._today_str(), "deadlines": rows}

    @tool
    def list_office_actions(self, matter_id: Optional[str] = None, status: Optional[str] = None,
                            awaiting_response_only: bool = False) -> dict:
        """List office actions for a matter, optionally only those awaiting response.

        Args:
            matter_id: Owning matter.
            status: Filter by office-action status.
            awaiting_response_only: Only actions still awaiting response.

        Returns:
            Dictionary with matter_id and the matching office actions.
        """
        matter = None
        if self._opt(matter_id) is not None:
            matter = self._matter(matter_id)
            if matter is None:
                return _error(404, "MATTER_NOT_FOUND", "No matter with id %s." % matter_id,
                              details={"matter_id": matter_id})
        status = self._opt(status)
        rows = []
        for row in sorted(self.config.office_actions.values(), key=lambda a: a.office_action_id):
            if matter is not None and row.matter_id != matter.matter_id:
                continue
            if status is not None and row.status != status:
                continue
            if awaiting_response_only and row.status != "awaiting_response":
                continue
            rows.append(row.model_dump())
        return {"matter_id": None if matter is None else matter.matter_id, "office_actions": rows}

    @tool
    def list_events(self, matter_id: Optional[str] = None, origin: Optional[str] = None,
                    document_type_code: Optional[str] = None, page_size: int = 20,
                    page_token: Optional[str] = None) -> dict:
        """List the prosecution-history ledger for a matter.

        Args:
            matter_id: Owning matter.
            origin: firm | uspto | ttab | third_party.
            document_type_code: TSDR DocumentTypeCode filter.
            page_size: Rows per page.
            page_token: Opaque cursor.

        Returns:
            Dictionary with matter_id, the matching events, size and the next page token.
        """
        matter = None
        if self._opt(matter_id) is not None:
            matter = self._matter(matter_id)
            if matter is None:
                return _error(404, "MATTER_NOT_FOUND", "No matter with id %s." % matter_id,
                              details={"matter_id": matter_id})
        origin = self._opt(origin)
        document_type_code = self._opt(document_type_code)
        size = page_size if isinstance(page_size, int) and page_size >= 1 else 20
        rows = []
        for row in sorted(self.config.events.values(), key=lambda e: (e.event_date, e.event_id)):
            if matter is not None and row.matter_id != matter.matter_id:
                continue
            if origin is not None and row.origin != origin:
                continue
            if document_type_code is not None and row.document_type_code != document_type_code:
                continue
            rows.append(row.model_dump())
        start = 0
        if page_token:
            try:
                start = int(page_token)
            except (TypeError, ValueError):
                return _error(400, "INVALID_FILTER", "page_token is not a valid cursor.",
                              details={"page_token": page_token})
        page = rows[start:start + size]
        return {"matter_id": None if matter is None else matter.matter_id, "events": page,
                "size": len(page),
                "page_token": str(start + size) if start + size < len(rows) else None}

    @tool
    def search_registry_marks(self, query: Optional[str] = None, owner: Optional[str] = None,
                              class_number: Optional[int] = None, live_dead: Optional[str] = None,
                              page: int = 1, page_size: int = 20) -> dict:
        """Search citeable marks on the register (practice matters and third-party marks).

        Args:
            query: Mark wording substring.
            owner: Owner name substring.
            class_number: Nice class filter.
            live_dead: LIVE | DEAD filter.
            page: Page number, starting at 1.
            page_size: Results per page.

        Returns:
            ResultList envelope with results and international-class aggregations.
        """
        if not query and not owner:
            return _error(400, "INVALID_FILTER", "Provide at least a mark query or an owner.", details={})
        if live_dead is not None and live_dead not in ("LIVE", "DEAD"):
            return _error(400, "INVALID_FILTER", "live_dead must be LIVE or DEAD.",
                          details={"live_dead": live_dead})
        if not isinstance(page, int) or page < 1:
            return _error(400, "INVALID_FILTER", "page must be a positive integer.", details={"page": page})
        if not isinstance(page_size, int) or page_size < 1:
            return _error(400, "INVALID_FILTER", "page_size must be a positive integer.",
                          details={"page_size": page_size})

        results = []
        for mark in self._all_marks():
            if query and query.lower() not in (mark["MarkVerbalElementText"] or "").lower():
                continue
            if owner and not any(owner.lower() in (o["PartyName"] or "").lower() for o in mark["Owners"]):
                continue
            if live_dead is not None and mark["liveDead"] != live_dead:
                continue
            if class_number is not None and not any(
                    g["InternationalClass"] == class_number for g in mark["GoodsAndServices"]):
                continue
            results.append(mark)

        counts: Dict[int, int] = {}
        for mark in results:
            for g in mark["GoodsAndServices"]:
                counts[g["InternationalClass"]] = counts.get(g["InternationalClass"], 0) + 1
        buckets = [
            {"data": {"id": str(c), "label": NICE_CLASSES.get(c, "")}, "count": counts[c]}
            for c in sorted(counts)
        ]

        total = len(results)
        start = (page - 1) * page_size
        return {
            "type": "ResultList",
            "pageSize": page_size,
            "totalPages": max(1, (total + page_size - 1) // page_size),
            "totalResults": total,
            "results": results[start:start + page_size],
            "aggregations": {"internationalClass": {"buckets": buckets}},
        }

    @tool
    def get_registry_mark(self, serial_number: Optional[str] = None,
                          registration_number: Optional[str] = None) -> dict:
        """Return one mark's full register record by serial or registration number.

        Args:
            serial_number: Application serial number.
            registration_number: Registration number.

        Returns:
            The TSDR-shaped register record, or MARK_NOT_FOUND.
        """
        serial = self._opt(serial_number)
        registration = self._opt(registration_number)
        if serial is None and registration is None:
            return _error(400, "INVALID_IDENTIFIER",
                          "Supply a serial_number or a registration_number.",
                          details={"serial_number": serial_number,
                                   "registration_number": registration_number})
        mark = self._find_mark(serial_number=serial, registration_number=registration)
        if mark is None:
            return _error(404, "MARK_NOT_FOUND",
                          "No register mark matches serial number %s or registration number %s."
                          % (serial, registration),
                          details={"serial_number": serial, "registration_number": registration})
        return mark

    @tool
    def search_assignments(self, property_number: Optional[str] = None, assignee_name: Optional[str] = None,
                           conveyance_type: Optional[str] = None, recorded_from: Optional[str] = None,
                           recorded_to: Optional[str] = None) -> dict:
        """Search the ownership-chain records of the practice.

        Args:
            property_number: Serial or registration number conveyed.
            assignee_name: Assignee name filter.
            conveyance_type: Assignment conveyance type filter.
            recorded_from: Earliest recorded_date.
            recorded_to: Latest recorded_date.

        Returns:
            Dictionary with totalResults and the matching assignment records.
        """
        property_number = self._opt(property_number)
        assignee_name = self._opt(assignee_name)
        conveyance_type = self._opt(conveyance_type)
        recorded_from = self._opt(recorded_from)
        recorded_to = self._opt(recorded_to)
        numbers = []
        if property_number is not None:
            numbers = [property_number]
            matter = self._matter(property_number)
            if matter is not None:
                for candidate in (matter.serial_number, matter.registration_number):
                    if candidate and candidate not in numbers:
                        numbers.append(candidate)
        rows = []
        for row in sorted(self.config.assignments.values(), key=lambda a: a.assignment_id):
            if numbers and not any(n in row.property_numbers for n in numbers):
                continue
            if assignee_name and not any(assignee_name.lower() in (a.name or "").lower()
                                         for a in row.assignees):
                continue
            if conveyance_type and row.conveyance_type != conveyance_type:
                continue
            if recorded_from and (row.recorded_date or "") < recorded_from:
                continue
            if recorded_to and (row.recorded_date or "") > recorded_to:
                continue
            data = row.model_dump()
            data["reelFrame"] = row.reel_frame
            data["conveyanceText"] = row.conveyance_type
            data["recordedDate"] = row.recorded_date
            data["executionDate"] = row.execution_date
            data["propertyNumbers"] = list(row.property_numbers)
            rows.append(data)
        return {"totalResults": len(rows), "results": rows}

    # ==================================================================
    # core state advance
    # ==================================================================
    @tool
    def create_application(self, client_name: Optional[str] = None, mark_text: Optional[str] = None,
                           mark_drawing_code: str = "4000", filing_bases: Optional[List[str]] = None,
                           filing_date: Optional[str] = None,
                           international_registration_number: Optional[str] = None,
                           international_registration_date: Optional[str] = None,
                           mark_classes: Optional[List[dict]] = None,
                           submission_method: str = "teas_plus",
                           external_id: Optional[str] = None) -> dict:
        """Docket a new trademark application with its Nice classes and open the examination track.

        Args:
            client_name: Client / owner of record.
            mark_text: Wording of the mark.
            mark_drawing_code: 4000 standard character | 3000 stylized | 2000 design.
            filing_bases: Subset of 1(a), 1(b), 44(d), 44(e), 66(a); 66(a) must stand alone.
            filing_date: Application filing date (not after today); defaults to the practice date.
            international_registration_number: Required iff basis is 66(a).
            international_registration_date: Required iff basis is 66(a).
            mark_classes: List of {class_number, goods_services_text, basis,
                first_use_anywhere_date, first_use_in_commerce_date}.
            submission_method: One of submission_methods.
            external_id: Client-matter alignment key.

        Returns:
            Dictionary describing the created matter, its filing record and its first event.
        """
        if not client_name:
            return _error(422, "INVALID_REQUEST", "client_name is required.", details={"field": "client_name"})
        if not mark_text:
            return _error(422, "INVALID_REQUEST", "mark_text is required.", details={"field": "mark_text"})
        if not filing_bases:
            return _error(422, "INVALID_REQUEST", "filing_bases is required.", details={"field": "filing_bases"})
        if filing_date is None:
            filing_date = self._today_str()
        if _parse_date(filing_date) is None:
            return _error(422, "INVALID_REQUEST", "filing_date must be an ISO-8601 date.",
                          details={"field": "filing_date"})
        if _parse_date(filing_date) > self._today():
            return _error(422, "INVALID_REQUEST", "filing_date may not be after the practice date.",
                          details={"filing_date": filing_date, "today": self._today_str()})
        if not mark_classes:
            return _error(422, "INVALID_REQUEST", "mark_classes is required.", details={"field": "mark_classes"})
        if mark_drawing_code not in MARK_DRAWING_CODES:
            return _error(422, "INVALID_MARK_DRAWING_CODE", "Unknown mark drawing code %s." % mark_drawing_code,
                          details={"mark_drawing_code": mark_drawing_code})
        if submission_method not in SUBMISSION_METHODS:
            return _error(422, "UNKNOWN_SUBMISSION_METHOD", "Unknown submission method %s." % submission_method,
                          details={"submission_method": submission_method})

        bases = list(filing_bases)
        for basis in bases:
            if basis not in FILING_BASES:
                return _error(422, "UNKNOWN_FILING_BASIS", "Unknown filing basis %s." % basis,
                              details={"filing_bases": bases})
        if "66(a)" in bases and len(bases) > 1:
            return _error(422, "INVALID_BASIS_COMBINATION",
                          "Basis 66(a) may not be combined with any other filing basis.",
                          regulation="15 U.S.C. §1141f", details={"filing_bases": bases})
        if "66(a)" in bases:
            if not international_registration_number or not _parse_date(international_registration_date or ""):
                return _error(422, "INVALID_BASIS_COMBINATION",
                              "A 66(a) filing requires an international registration number and date.",
                              regulation="15 U.S.C. §1141f",
                              details={"filing_bases": bases,
                                       "international_registration_number": international_registration_number,
                                       "international_registration_date": international_registration_date})

        prepared = []
        for raw in mark_classes:
            if not isinstance(raw, dict):
                return _error(422, "INVALID_REQUEST", "Each mark class must be an object.",
                              details={"mark_class": raw})
            number = raw.get("class_number")
            if isinstance(number, str) and number.isdigit():
                number = int(number)
            if not isinstance(number, int) or number not in NICE_CLASSES:
                return _error(422, "UNKNOWN_NICE_CLASS",
                              "Class %r is not a supported international class." % raw.get("class_number"),
                              details={"class_number": raw.get("class_number")})
            text = raw.get("goods_services_text")
            if not text or len(str(text)) > 5000:
                return _error(422, "INVALID_REQUEST",
                              "goods_services_text is required and must be at most 5000 characters.",
                              details={"class_number": number})
            basis = raw.get("basis")
            if basis not in FILING_BASES:
                return _error(422, "UNKNOWN_FILING_BASIS", "Unknown filing basis %r." % basis,
                              details={"class_number": number, "basis": basis})
            if basis not in bases:
                return _error(422, "INVALID_BASIS_COMBINATION",
                              "Class %s basis %s is not among the application filing bases." % (number, basis),
                              regulation="15 U.S.C. §1141f",
                              details={"class_number": number, "basis": basis, "filing_bases": bases})
            anywhere = raw.get("first_use_anywhere_date")
            in_commerce = raw.get("first_use_in_commerce_date")
            if basis == "1(a)" and (not anywhere or not in_commerce):
                return _error(422, "MISSING_FIRST_USE_DATE",
                              "Class %s claims basis 1(a) and requires first-use dates." % number,
                              regulation="15 U.S.C. §1051(a)",
                              details={"class_number": number})
            if basis == "1(a)":
                for label, value in (("first_use_anywhere_date", anywhere),
                                     ("first_use_in_commerce_date", in_commerce)):
                    if _parse_date(value) is None:
                        return _error(422, "MISSING_FIRST_USE_DATE",
                                      "%s must be an ISO-8601 date." % label,
                                      regulation="15 U.S.C. §1051(a)",
                                      details={"class_number": number, "field": label})
                    if _parse_date(value) > _parse_date(filing_date):
                        return _error(422, "USE_DATE_AFTER_FILING_DATE",
                                      "First-use date %s for class %s is after the filing date %s."
                                      % (value, number, filing_date),
                                      regulation="15 U.S.C. §1051(a)",
                                      details={"class_number": number, "field": label, "value": value})
            prepared.append({
                "class_number": number, "goods_services_text": str(text), "basis": basis,
                "first_use_anywhere_date": anywhere if basis == "1(a)" else None,
                "first_use_in_commerce_date": in_commerce if basis == "1(a)" else None,
            })

        madrid = "66(a)" in bases
        serial = None
        for _ in range(1000):
            candidate = ("79" if madrid else "97") + "%06d" % self.config.next_serial_seq
            self.config.next_serial_seq += 1
            if not any(m.serial_number == candidate for m in self.config.matters.values()):
                serial = candidate
                break
        if serial is None:
            return _error(422, "SERIAL_ALREADY_DOCKETED",
                          "A free application serial number could not be allocated.",
                          details={"serial_number": None})

        matter_id = "TM-%s-%04d" % (self._today_str()[:4], self.config.next_matter_seq)
        self.config.next_matter_seq += 1

        owner = Owner(party_type="Applicant", name=client_name)
        matter = TmMatter(
            matter_id=matter_id, client_name=client_name, serial_number=serial,
            mark_text=mark_text, mark_drawing_code=mark_drawing_code, transaction_type="application",
            filing_bases=bases, filing_date=filing_date,
            international_registration_number=international_registration_number if madrid else None,
            international_registration_date=international_registration_date if madrid else None,
            status_code=630, status_description=STATUS_TABLE[630]["description"],
            tm5_status_descriptor=STATUS_TABLE[630]["tm5"], live_dead="LIVE",
            status_date=filing_date, current_location=STATUS_TABLE[630]["location"],
            applicants_owners=[owner], class_count=len(prepared),
            filing_receipt_date=filing_date, created_at=self.config.current_time,
            updated_at=self.config.current_time, external_id=external_id,
        )
        self.config.matters[matter_id] = matter
        for item in prepared:
            cid = self._next("next_mark_class_seq", "MC-", 4)
            self.config.mark_classes[cid] = MarkClass(
                mark_class_id=cid, matter_id=matter_id, class_number=item["class_number"],
                class_type="goods" if item["class_number"] <= 34 else "services",
                class_heading=NICE_CLASSES[item["class_number"]],
                goods_services_text=item["goods_services_text"], basis=item["basis"],
                first_use_anywhere_date=item["first_use_anywhere_date"],
                first_use_in_commerce_date=item["first_use_in_commerce_date"],
                specimen_count=0, status="active",
            )
        self._sync_class_count(matter)
        filing = self._record_filing(
            matter_id, "application", submission_method, filing_date, len(prepared),
            self._app_fee(submission_method, len(prepared)), "APP", "APP",
            "TEAS" if submission_method != "ttab_estta" else "TTAB",
            pages=1 + len(prepared), external_id=external_id,
        )
        event = self._event(matter_id, filing_date, "APP", "Application filed", "firm",
                            filing.source_system, "APP", pages=1 + len(prepared))
        return {
            "matter_id": matter_id,
            "serial_number": serial,
            "mark_text": mark_text,
            "mark_drawing_code": mark_drawing_code,
            "filing_bases": bases,
            "filing_date": filing_date,
            "status_code": matter.status_code,
            "status_description": matter.status_description,
            "tm5_status_descriptor": matter.tm5_status_descriptor,
            "live_dead": matter.live_dead,
            "class_count": matter.class_count,
            "filing_id": filing.filing_id,
            "fee_amount_usd": filing.fee_amount_usd,
            "deadlines_created": [],
            "event": {"event_id": event.event_id, "document_type_code": event.document_type_code,
                      "origin": event.origin},
        }

    @tool
    def record_office_action(self, matter_id: Optional[str] = None, issue_date: Optional[str] = None,
                             action_type: Optional[str] = None,
                             refusal_grounds: Optional[List[str]] = None,
                             requirements: Optional[List[str]] = None,
                             citing_marks: Optional[List[dict]] = None,
                             document_url: Optional[str] = None) -> dict:
        """Docket an inbound examiner letter and open the office-action response clock.

        Args:
            matter_id: Owning matter.
            issue_date: Office action issue (mail) date; defaults to the practice date.
            action_type: One of office_action_types; defaults to non_final. Use assigned_to_examiner
                (630 -> 638) or approved_for_publication (638/641/661/663 -> 680) to docket a canonical
                register step, which opens no response clock.
            refusal_grounds: Subset of refusal_grounds.
            requirements: Subset of office_action_requirements.
            citing_marks: List of {serial_number, class_number}; each must resolve on the register.
            document_url: Document link.

        Returns:
            Dictionary describing the created office action, the new matter status and the deadlines.
        """
        matter = self._matter(matter_id) if matter_id else None
        if matter is None:
            return _error(404, "MATTER_NOT_FOUND", "No matter with id %s." % matter_id,
                          details={"matter_id": matter_id})
        if matter.live_dead != "LIVE":
            return _error(409, "MATTER_DEAD", "Matter %s is dead and cannot receive an office action."
                          % matter.matter_id, regulation="15 U.S.C. §1051(d)",
                          details={"matter_id": matter.matter_id, "status_code": matter.status_code})
        if issue_date is None:
            issue_date = self._today_str()
        if action_type is None:
            action_type = "non_final"
        if action_type not in OFFICE_ACTION_TYPES:
            return _error(422, "UNKNOWN_ACTION_TYPE", "Unknown office action type %r." % action_type,
                          details={"action_type": action_type})
        if _parse_date(issue_date) is None:
            return _error(422, "INVALID_REQUEST", "issue_date must be an ISO-8601 date.",
                          details={"field": "issue_date"})
        if _parse_date(issue_date) > self._today():
            return _error(422, "INVALID_CITED_DATE", "issue_date may not be after the practice date.",
                          details={"issue_date": issue_date, "today": self._today_str()})
        for ground in (refusal_grounds or []):
            if ground not in REFUSAL_GROUNDS:
                return _error(422, "UNKNOWN_REFUSAL_GROUND", "Unknown refusal ground %r." % ground,
                              details={"refusal_ground": ground})
        for requirement in (requirements or []):
            if requirement not in OFFICE_ACTION_REQUIREMENTS:
                return _error(422, "UNKNOWN_REQUIREMENT", "Unknown office action requirement %r." % requirement,
                              details={"requirement": requirement})
        # [G2] every register-code transition is guarded by the code the matter holds right now.
        if action_type == "post_registration":
            if not matter.registration_number:
                return _error(409, "MATTER_NOT_REGISTERED",
                              "Matter %s is not registered and cannot receive a post-registration action."
                              % matter.matter_id, details={"matter_id": matter.matter_id})
            if matter.status_code not in REGISTERED_TRACK_CODES:
                return _error(409, "REGISTRATION_NOT_INTACT",
                              "Matter %s is in status %s and its registration is not intact for a "
                              "post-registration action."
                              % (matter.matter_id, matter.status_code),
                              regulation="15 U.S.C. \u00a71058",
                              details={"matter_id": matter.matter_id,
                                       "status_code": matter.status_code})
        elif not matter.tm5_status_descriptor.startswith("LIVE/APPLICATION/"):
            return _error(409, "OFFICE_ACTION_NOT_PERMITTED",
                          "Matter %s is in status %s (%s); an examiner letter may only be docketed while "
                          "the matter is on the live application track."
                          % (matter.matter_id, matter.status_code, matter.tm5_status_descriptor),
                          regulation="TMEP 1108",
                          details={"matter_id": matter.matter_id, "status_code": matter.status_code,
                                   "tm5_status_descriptor": matter.tm5_status_descriptor})

        if action_type in ("assigned_to_examiner", "approved_for_publication"):
            if citing_marks:
                return _error(422, "INVALID_REQUEST",
                              "A canonical register step cites no third-party marks.",
                              details={"action_type": action_type})
            return self._docket_register_step(matter, action_type, issue_date)

        resolved = []
        for raw in (citing_marks or []):
            if not isinstance(raw, dict):
                return _error(422, "INVALID_REQUEST", "Each citing mark must be an object.",
                              details={"citing_mark": raw})
            serial = raw.get("serial_number")
            if not serial or not str(serial).isdigit() or len(str(serial)) != 8:
                return _error(422, "INVALID_REQUEST",
                              "Each citing mark requires an 8-digit serial_number.",
                              details={"citing_mark": raw})
            mark = self._find_mark(serial_number=str(serial))
            if mark is None:
                return _error(422, "CITED_MARK_NOT_FOUND",
                              "Cited mark %s does not resolve on the register." % serial,
                              regulation="15 U.S.C. §1052(d)",
                              details={"serial_number": str(serial)})
            klass = raw.get("class_number")
            if isinstance(klass, str) and klass.isdigit():
                klass = int(klass)
            if klass is not None and not isinstance(klass, int):
                return _error(422, "INVALID_REQUEST", "citing_marks class_number must be an integer.",
                              details={"citing_mark": raw})
            resolved.append({"serial_number": str(serial), "class_number": klass,
                             "mark_text": mark["MarkVerbalElementText"]})

        for existing in sorted(self.config.office_actions.values(), key=lambda a: a.office_action_id):
            if existing.matter_id != matter.matter_id or existing.status != "awaiting_response":
                continue
            if existing.issue_date == issue_date and existing.action_type == action_type:
                return {
                    "office_action_id": existing.office_action_id,
                    "matter_id": matter.matter_id,
                    "issue_date": existing.issue_date,
                    "mailroom_date": existing.mailroom_date,
                    "action_type": existing.action_type,
                    "refusal_grounds": list(existing.refusal_grounds),
                    "requirements": list(existing.requirements),
                    "response_due_date": existing.response_due_date,
                    "extended_due_date": existing.extended_due_date,
                    "response_received_date": existing.response_received_date,
                    "status": existing.status,
                    "citing_marks": resolved,
                    "idempotent": True,
                    "matter_status": {
                        "status_code": matter.status_code,
                        "status_description": matter.status_description,
                        "tm5_status_descriptor": matter.tm5_status_descriptor,
                        "live_dead": matter.live_dead,
                    },
                    "deadlines_created": [],
                }

        due = _add_days(issue_date, self._profile().policy_windows.get("office_action_response_days", 90))
        oa_id = self._next("next_office_action_seq", "OA-", 4)
        action = OfficeAction(
            office_action_id=oa_id, matter_id=matter.matter_id, issue_date=issue_date,
            action_type=action_type, refusal_grounds=list(refusal_grounds or []),
            requirements=list(requirements or []), response_due_date=due, status="awaiting_response",
            document_url=document_url, mailroom_date=issue_date,
        )
        self.config.office_actions[oa_id] = action

        status_by_type = {
            "assigned_to_examiner": 638,
            "approved_for_publication": 680,
            "non_final": 641,
            "final": 645,
            "suspension_letter": 653,
            "suspension_inquiry": 651,
            "priority_action": 658,
            "notice_of_unresponsive_amendment": 666,
            "examiner_amendment": 641,
        }
        if action_type == "post_registration":
            self._touch(matter)
            matter.status_date = issue_date
            matter.current_location = "Post Registration"
        else:
            self._apply_status(matter, status_by_type[action_type])
            matter.status_date = issue_date

        self._event(matter.matter_id, issue_date, "ESOA",
                    "%s office action mailed" % action_type.replace("_", " "),
                    "uspto", "TSDR", "OA", pages=3)

        created = []
        if action_type == "post_registration":
            deadline = self._deadline(
                matter.matter_id, "post_registration_response",
                "Respond to post-registration office action %s" % oa_id, "37 CFR 2.171",
                issue_date, _add_days(issue_date, self._profile().policy_windows.get("post_registration_response_days", 180)),
                oa_id,
            )
        else:
            deadline = self._deadline(
                matter.matter_id, "office_action_response",
                "Respond to %s office action %s" % (action_type.replace("_", " "), oa_id),
                "37 CFR 2.62", issue_date, due, oa_id,
            )
        created.append({"deadline_id": deadline.deadline_id, "category": deadline.category,
                        "due_date": deadline.due_date, "regulation": deadline.regulation})
        if "66(a)" in matter.filing_bases:
            madrid = self._deadline(
                matter.matter_id, "madrid_response",
                "Holder response to Madrid 66(a) refusal on %s" % oa_id, "TMEP 1904.03(a)",
                issue_date,
                _add_months(issue_date, self._profile().policy_windows.get("madrid_response_months", 3)),
                oa_id,
            )
            created.append({"deadline_id": madrid.deadline_id, "category": madrid.category,
                            "due_date": madrid.due_date, "regulation": madrid.regulation})

        return {
            "office_action_id": oa_id,
            "matter_id": matter.matter_id,
            "issue_date": issue_date,
            "mailroom_date": action.mailroom_date,
            "action_type": action_type,
            "refusal_grounds": action.refusal_grounds,
            "requirements": action.requirements,
            "response_due_date": due,
            "extended_due_date": None,
            "response_received_date": None,
            "status": action.status,
            "citing_marks": resolved,
            "matter_status": {
                "status_code": matter.status_code,
                "status_description": matter.status_description,
                "tm5_status_descriptor": matter.tm5_status_descriptor,
                "live_dead": matter.live_dead,
            },
            "deadlines_created": created,
        }

    @tool
    def file_office_action_response(self, office_action_id: Optional[str] = None,
                                    filed_date: Optional[str] = None,
                                    submission_method: str = "teas_standard",
                                    classes_paid: Optional[int] = None,
                                    amendments: Optional[dict] = None,
                                    evidence_refs: Optional[List[str]] = None,
                                    note: Optional[str] = None) -> dict:
        """Transmit the response to an open examiner letter and discharge the response deadline.

        Args:
            office_action_id: Action to respond to.
            filed_date: Transmission date; defaults to the practice date.
            submission_method: One of submission_methods.
            classes_paid: Classes covered by the response; defaults to the matter's active classes.
            amendments: {goods_services_text, disclaimer, mark_drawing_code, basis_change,
                first_use_anywhere_date, first_use_in_commerce_date}.
            evidence_refs: Evidence document references.
            note: Attorney note recorded on the prosecution history entry.

        Returns:
            Dictionary describing the filing, the new matter status and the closed deadline.
        """
        action = self.config.office_actions.get(office_action_id or "")
        if action is None:
            return _error(404, "OFFICE_ACTION_NOT_FOUND", "No office action with id %s." % office_action_id,
                          details={"office_action_id": office_action_id})
        matter = self._matter(action.matter_id)
        if action.status != "awaiting_response":
            return {
                "office_action_id": action.office_action_id,
                "matter_id": action.matter_id,
                "filing_type": "office_action_response",
                "filed_date": action.response_received_date,
                "classes_paid": matter.class_count if matter is not None else 1,
                "fee_amount_usd": 0,
                "status": "already_responded",
                "idempotent": True,
                "response_received_date": action.response_received_date,
                "response_entered_status_code": action.response_entered_status_code,
                "matter_status": None if matter is None else {
                    "status_code": matter.status_code,
                    "status_description": matter.status_description,
                    "tm5_status_descriptor": matter.tm5_status_descriptor,
                },
                "deadline": None,
            }
        if filed_date is None:
            filed_date = self._today_str()
        if _parse_date(filed_date) is None:
            return _error(422, "INVALID_REQUEST", "filed_date must be an ISO-8601 date.",
                          details={"field": "filed_date"})
        if submission_method not in SUBMISSION_METHODS:
            return _error(422, "UNKNOWN_SUBMISSION_METHOD", "Unknown submission method %s." % submission_method,
                          details={"submission_method": submission_method})
        if classes_paid is None and matter is not None:
            classes_paid = self._default_classes(matter)
        if not isinstance(classes_paid, int) or classes_paid < 1:
            return _error(422, "INVALID_REQUEST", "classes_paid must be a positive integer.",
                          details={"field": "classes_paid"})
        effective_due = action.extended_due_date or action.response_due_date
        if _parse_date(filed_date) > _parse_date(effective_due):
            return _error(409, "RESPONSE_PERIOD_EXPIRED",
                          "The effective response due date %s for %s has passed; the matter may be revived by petition."
                          % (effective_due, action.office_action_id),
                          regulation="37 CFR 2.62",
                          details={"office_action_id": action.office_action_id,
                                   "effective_due_date": effective_due,
                                   "revival_window_days": self._profile().policy_windows.get("revival_window_days", 60)})

        payload = amendments if isinstance(amendments, dict) else {}
        if amendments is not None and not isinstance(amendments, dict):
            return _error(422, "INVALID_REQUEST", "amendments must be an object.",
                          details={"field": "amendments"})
        basis_change = payload.get("basis_change")
        notes = []
        if basis_change is not None:
            if basis_change not in FILING_BASES:
                return _error(422, "UNKNOWN_FILING_BASIS", "Unknown filing basis %r." % basis_change,
                              details={"basis_change": basis_change})
            if "66(a)" in matter.filing_bases or basis_change == "66(a)":
                return _error(422, "INVALID_BASIS_COMBINATION",
                              "Basis 66(a) may never be added by amendment nor combined with another basis.",
                              regulation="15 U.S.C. §1141f",
                              details={"filing_bases": matter.filing_bases, "basis_change": basis_change})
            notes.append("basis change to %s" % basis_change)
        drawing = payload.get("mark_drawing_code")
        if drawing is not None and drawing not in MARK_DRAWING_CODES:
            return _error(422, "INVALID_MARK_DRAWING_CODE", "Unknown mark drawing code %r." % drawing,
                          details={"mark_drawing_code": drawing})

        targets = []
        if basis_change == "1(a)":
            targets = [c for c in self._classes(matter.matter_id) if c.status == "active" and c.basis == "1(b)"]
            anywhere = payload.get("first_use_anywhere_date")
            in_commerce = payload.get("first_use_in_commerce_date")
            if targets and (not anywhere or not in_commerce):
                return _error(422, "MISSING_FIRST_USE_DATE",
                              "A 1(b) to 1(a) basis amendment requires first_use_anywhere_date and "
                              "first_use_in_commerce_date.",
                              regulation="15 U.S.C. §1051(a)",
                              details={"matter_id": matter.matter_id})
            for value in (anywhere, in_commerce):
                if value and _parse_date(value) is None:
                    return _error(422, "MISSING_FIRST_USE_DATE",
                                  "First-use dates must be ISO-8601 dates.",
                                  details={"matter_id": matter.matter_id})
                if value and _parse_date(value) > _parse_date(filed_date):
                    return _error(422, "USE_DATE_AFTER_FILED_DATE",
                                  "First-use date %s is after the response filing date %s." % (value, filed_date),
                                  regulation="15 U.S.C. §1051(a)",
                                  details={"value": value, "filed_date": filed_date})

        text_amendment = payload.get("goods_services_text")
        text_by_class = {}
        if isinstance(text_amendment, dict):
            for key, value in text_amendment.items():
                number = int(key) if isinstance(key, str) and key.isdigit() else key
                if number not in NICE_CLASSES:
                    return _error(422, "UNKNOWN_NICE_CLASS", "Unknown Nice class %r in the amendment." % key,
                                  details={"class_number": key})
                text_by_class[number] = str(value)
        elif isinstance(text_amendment, str):
            active = self._classes(matter.matter_id, active_only=True)
            if len(active) != 1:
                return _error(422, "INVALID_REQUEST",
                              "A plain goods_services_text amendment requires exactly one active class.",
                              details={"active_classes": len(active)})
            text_by_class[active[0].class_number] = text_amendment
        elif text_amendment is not None:
            return _error(422, "INVALID_REQUEST", "goods_services_text must be a string or an object.",
                          details={"field": "goods_services_text"})

        for klass in targets:
            klass.basis = "1(a)"
            klass.first_use_anywhere_date = payload.get("first_use_anywhere_date")
            klass.first_use_in_commerce_date = payload.get("first_use_in_commerce_date")
            notes.append("class %s converted to 1(a)" % klass.class_number)
        for klass in self._classes(matter.matter_id, active_only=True):
            if klass.class_number in text_by_class:
                klass.goods_services_text = text_by_class[klass.class_number]
                notes.append("class %s goods/services amended" % klass.class_number)
        disclaimer = payload.get("disclaimer")
        if disclaimer:
            notes.append("disclaimer: %s" % disclaimer)
        if drawing:
            matter.mark_drawing_code = drawing
            notes.append("mark drawing code amended to %s" % drawing)

        code = 663 if action.action_type == "final" else 661
        filing = self._record_filing(
            matter.matter_id, "office_action_response", submission_method, filed_date, classes_paid,
            self._app_fee(submission_method, classes_paid), "ROA", "OA",
            "TEAS" if submission_method != "ttab_estta" else "TTAB",
            document_ids=list(evidence_refs or []), pages=1 + len(evidence_refs or []),
        )
        action.response_received_date = filed_date
        action.status = "response_received"
        action.response_entered_status_code = code
        self._apply_status(matter, code)
        matter.status_date = filed_date

        description = "Response to %s office action %s filed" % (action.action_type.replace("_", " "),
                                                                 action.office_action_id)
        if notes:
            description += "; " + "; ".join(notes)
        if note:
            description += "; note: " + str(note)
        self._event(matter.matter_id, filed_date, "ROA", description, "firm",
                    filing.source_system, "OA", pages=filing.total_page_quantity)

        closed = None
        for category in ("office_action_response", "madrid_response", "post_registration_response"):
            deadline = self._open_deadline(matter.matter_id, category, action.office_action_id)
            if deadline is not None:
                deadline.status = "met"
                if closed is None:
                    closed = self._view_deadline(deadline)

        return {
            "filing_id": filing.filing_id,
            "matter_id": matter.matter_id,
            "filing_type": filing.filing_type,
            "submission_method": filing.submission_method,
            "filed_date": filing.filed_date,
            "classes_paid": filing.classes_paid,
            "fee_amount_usd": filing.fee_amount_usd,
            "status": filing.status,
            "office_action_id": action.office_action_id,
            "response_received_date": action.response_received_date,
            "response_entered_status_code": action.response_entered_status_code,
            "matter_status": {
                "status_code": matter.status_code,
                "status_description": matter.status_description,
                "tm5_status_descriptor": matter.tm5_status_descriptor,
            },
            "deadline": closed,
        }

    @tool
    def extend_response_period(self, office_action_id: Optional[str] = None,
                               requested_date: Optional[str] = None,
                               classes_paid: Optional[int] = None) -> dict:
        """Grant the single three-month extension of the office-action response period.

        Args:
            office_action_id: Action to extend.
            requested_date: Date the extension is requested; defaults to the practice date.
            classes_paid: Classes covered by the extension; defaults to the matter's active classes.

        Returns:
            Dictionary describing the extended due date, the fee and the updated deadline.
        """
        action = self.config.office_actions.get(office_action_id or "")
        if action is None:
            return _error(404, "OFFICE_ACTION_NOT_FOUND", "No office action with id %s." % office_action_id,
                          details={"office_action_id": office_action_id})
        windows = self._profile().policy_windows
        if action.status != "awaiting_response":
            return _error(409, "ALREADY_RESPONDED",
                          "Office action %s is no longer awaiting a response." % action.office_action_id,
                          regulation="37 CFR 2.62(a)",
                          details={"office_action_id": action.office_action_id, "status": action.status})
        if requested_date is None:
            requested_date = self._today_str()
        if _parse_date(requested_date) is None:
            return _error(422, "INVALID_REQUEST", "requested_date must be an ISO-8601 date.",
                          details={"field": "requested_date"})
        if action.extended_due_date is not None:
            return _error(409, "EXTENSION_ALREADY_GRANTED",
                          "Office action %s has already been extended to %s; one extension is permitted."
                          % (action.office_action_id, action.extended_due_date),
                          regulation="37 CFR 2.62(a)",
                          details={"office_action_id": action.office_action_id,
                                   "extended_due_date": action.extended_due_date,
                                   "max_response_days": windows.get("office_action_max_response_days", 180)})
        if _parse_date(requested_date) > _parse_date(action.response_due_date):
            return _error(409, "RESPONSE_PERIOD_EXPIRED",
                          "The base response period for %s closed %s and can no longer be extended."
                          % (action.office_action_id, action.response_due_date),
                          regulation="37 CFR 2.62",
                          details={"office_action_id": action.office_action_id,
                                   "response_due_date": action.response_due_date,
                                   "requested_date": requested_date})
        if classes_paid is None:
            matter_for_classes = self._matter(action.matter_id)
            classes_paid = self._default_classes(matter_for_classes) if matter_for_classes else 1
        if not isinstance(classes_paid, int) or classes_paid < 1:
            return _error(422, "INVALID_REQUEST", "classes_paid must be a positive integer.",
                          details={"field": "classes_paid"})

        new_due = _add_days(action.issue_date,
                            windows.get("office_action_response_days", 90)
                            + windows.get("office_action_extension_days", 90))
        elapsed = (_parse_date(new_due) - _parse_date(action.issue_date)).days
        if elapsed > windows.get("office_action_max_response_days", 180):
            return _error(422, "EXTENSION_BEYOND_MAXIMUM",
                          "The extension would run to %s, beyond the %s-day statutory maximum."
                          % (new_due, windows.get("office_action_max_response_days", 180)),
                          regulation="15 U.S.C. §1062(b)(2)-(3)",
                          details={"office_action_id": action.office_action_id,
                                   "requested_due_date": new_due,
                                   "max_response_days": windows.get("office_action_max_response_days", 180)})

        action.extended_due_date = new_due
        fee = self._fee("office_action_extension_per_class") * classes_paid
        deadline = self._open_deadline(action.matter_id, "office_action_response", action.office_action_id)
        if deadline is not None:
            deadline.due_date = new_due
            deadline.status = "extended"
            deadline.days_remaining = (_parse_date(new_due) - self._today()).days
        matter = self._matter(action.matter_id)
        if matter is not None:
            matter.updated_at = self.config.current_time
        return {
            "office_action_id": action.office_action_id,
            "extended_due_date": new_due,
            "base_response_due_date": action.response_due_date,
            "classes_paid": classes_paid,
            "fee_amount_usd": fee,
            "status": action.status,
            "deadline": None if deadline is None else {
                "deadline_id": deadline.deadline_id,
                "category": deadline.category,
                "status": deadline.status,
                "due_date": deadline.due_date,
            },
        }

    @tool
    def docket_publication(self, matter_id: Optional[str] = None, publication_date: Optional[str] = None,
                           opposition_extension_expires_at: Optional[str] = None) -> dict:
        """Record TMOG publication and open the 30-day opposition window.

        Args:
            matter_id: Owning matter.
            publication_date: TMOG publication date; defaults to the practice date.
            opposition_extension_expires_at: Latest opposer filing date (<= publication + 180 days).

        Returns:
            Dictionary describing the publication, the new status and the created deadline.
        """
        matter = self._matter(matter_id) if matter_id else None
        if matter is None:
            return _error(404, "MATTER_NOT_FOUND", "No matter with id %s." % matter_id,
                          details={"matter_id": matter_id})
        if matter.publication_date:
            return {
                "matter_id": matter.matter_id,
                "publication_date": matter.publication_date,
                "opposition_deadline": matter.opposition_deadline,
                "opposition_extension_expires_at": matter.opposition_extension_expires_at,
                "matter_status": {
                    "status_code": matter.status_code,
                    "status_description": matter.status_description,
                    "tm5_status_descriptor": matter.tm5_status_descriptor,
                },
                "deadlines_created": [],
                "idempotent": True,
            }
        pending_actions = [a for a in sorted(self.config.office_actions.values(),
                                             key=lambda a: a.office_action_id)
                           if a.matter_id == matter.matter_id and a.status == "awaiting_response"]
        if pending_actions:
            return _error(409, "NOT_APPROVED_FOR_PUBLICATION",
                          "Matter %s has office action %s awaiting response; the application is not in "
                          "condition for publication."
                          % (matter.matter_id, pending_actions[0].office_action_id),
                          regulation="TMEP 1108",
                          details={"matter_id": matter.matter_id,
                                   "office_action_id": pending_actions[0].office_action_id})
        if matter.status_code not in (680, 681, 682):
            return _error(409, "NOT_APPROVED_FOR_PUBLICATION",
                          "Matter %s is in status %s and is not recorded as approved for publication; the "
                          "examiner's approval (code 680) must be docketed before publication."
                          % (matter.matter_id, matter.status_code),
                          regulation="TMEP 1108",
                          details={"matter_id": matter.matter_id, "status_code": matter.status_code})
        if publication_date is None:
            publication_date = self._today_str()
        if _parse_date(publication_date) is None:
            return _error(422, "INVALID_REQUEST", "publication_date must be an ISO-8601 date.",
                          details={"field": "publication_date"})
        extension = None
        if opposition_extension_expires_at is not None:
            if _parse_date(opposition_extension_expires_at) is None:
                return _error(422, "INVALID_EXTENSION_DATE",
                              "opposition_extension_expires_at must be an ISO-8601 date.",
                              regulation="15 U.S.C. §1063(a)",
                              details={"opposition_extension_expires_at": opposition_extension_expires_at})
            latest = _add_days(publication_date,
                               self._profile().policy_windows.get("opposition_max_extension_days", 180))
            if (_parse_date(opposition_extension_expires_at) > _parse_date(latest)
                    or _parse_date(opposition_extension_expires_at) < _parse_date(publication_date)):
                return _error(422, "INVALID_EXTENSION_DATE",
                              "The opposition extension date must fall between %s and %s."
                              % (publication_date, latest),
                              regulation="15 U.S.C. §1063(a)",
                              details={"publication_date": publication_date,
                                       "latest_extension_date": latest,
                                       "opposition_extension_expires_at": opposition_extension_expires_at})
            extension = opposition_extension_expires_at

        deadline_date = _add_days(publication_date,
                                  self._profile().policy_windows.get("opposition_period_days", 30))
        matter.publication_date = publication_date
        matter.opposition_deadline = deadline_date
        matter.opposition_extension_expires_at = extension
        self._apply_status(matter, 686)
        matter.status_date = publication_date

        self._event(matter.matter_id, publication_date, "PUB", "Published for opposition", "uspto", "TSDR", "PUB", 1)
        deadline = self._deadline(
            matter.matter_id, "opposition_period", "Opposition period closes", "15 U.S.C. §1063(a)",
            publication_date, deadline_date, matter.matter_id, grace_end_date=extension,
        )
        return {
            "matter_id": matter.matter_id,
            "publication_date": publication_date,
            "opposition_deadline": deadline_date,
            "opposition_extension_expires_at": extension,
            "matter_status": {
                "status_code": matter.status_code,
                "status_description": matter.status_description,
                "tm5_status_descriptor": matter.tm5_status_descriptor,
            },
            "deadlines_created": [{
                "deadline_id": deadline.deadline_id,
                "category": deadline.category,
                "due_date": deadline.due_date,
                "regulation": deadline.regulation,
            }],
        }

    @tool
    def record_opposition(self, matter_id: Optional[str] = None, proceeding_type: str = "opposition",
                          proceeding_number: Optional[str] = None,
                          opposing_party: Optional[dict] = None,
                          grounds: Optional[List[str]] = None,
                          filed_date: Optional[str] = None,
                          estta_filing_name: Optional[str] = None) -> dict:
        """Docket an inbound TTAB proceeding, suspend the registration track and open the answer clock.

        Args:
            matter_id: Matter whose mark is challenged.
            proceeding_type: One of ttab_proceeding_types.
            proceeding_number: Eight-digit TTAB proceeding number.
            opposing_party: {name, address, counsel_name}.
            grounds: Subset of ttab_grounds.
            filed_date: Institution / filing date; defaults to the practice date.
            estta_filing_name: ESTTA filing name for the sequence ledger.

        Returns:
            Dictionary describing the proceeding, the new matter status and the answer deadline.
        """
        matter = self._matter(matter_id) if matter_id else None
        if matter is None:
            return _error(404, "MATTER_NOT_FOUND", "No matter with id %s." % matter_id,
                          details={"matter_id": matter_id})
        if proceeding_type not in TTAB_PROCEEDING_TYPES:
            return _error(422, "UNKNOWN_PROCEEDING_TYPE", "Unknown TTAB proceeding type %r." % proceeding_type,
                          details={"proceeding_type": proceeding_type})
        if not proceeding_number or not str(proceeding_number).isdigit() or len(str(proceeding_number)) != 8:
            return _error(422, "INVALID_PROCEEDING_NUMBER",
                          "proceeding_number must be an 8-digit TTAB proceeding number.",
                          details={"proceeding_number": proceeding_number})
        if filed_date is None:
            filed_date = self._today_str()
        if _parse_date(filed_date) is None:
            return _error(422, "INVALID_REQUEST", "filed_date must be an ISO-8601 date.",
                          details={"field": "filed_date"})
        for ground in (grounds or []):
            if ground not in TTAB_GROUNDS:
                return _error(422, "UNKNOWN_GROUND", "Unknown TTAB ground %r." % ground,
                              details={"ground": ground})
        if not isinstance(opposing_party, dict) or not opposing_party.get("name"):
            return _error(422, "INVALID_REQUEST", "opposing_party requires a name.",
                          details={"opposing_party": opposing_party})
        if proceeding_type == "cancellation" and not matter.registration_number:
            return _error(422, "PROCEEDING_TYPE_NOT_ALLOWED",
                          "A cancellation requires a registered matter; %s is not registered." % matter.matter_id,
                          regulation="15 U.S.C. §1064",
                          details={"matter_id": matter.matter_id, "proceeding_type": proceeding_type})
        if proceeding_type in ("opposition", "concurrent_use"):
            if not matter.publication_date:
                return _error(409, "OPPOSITION_PERIOD_CLOSED",
                              "Matter %s has not been published for opposition." % matter.matter_id,
                              regulation="15 U.S.C. §1063(a)",
                              details={"matter_id": matter.matter_id})
            latest = matter.opposition_extension_expires_at or matter.opposition_deadline
            if _parse_date(filed_date) > _parse_date(latest):
                return _error(409, "OPPOSITION_PERIOD_CLOSED",
                              "The opposition window for %s closed %s and cannot accept a filing dated %s."
                              % (matter.matter_id, latest, filed_date),
                              regulation="15 U.S.C. §1063(a)",
                              details={"matter_id": matter.matter_id,
                                       "opposition_extension_expires_at": latest,
                                       "filed_date": filed_date})

        proceeding_id = "TTAB-" + str(proceeding_number)
        if proceeding_id in self.config.proceedings:
            return _error(409, "PROCEEDING_ALREADY_DOCKETED",
                          "Proceeding %s is already docketed." % proceeding_id,
                          details={"proceeding_id": proceeding_id})

        answer_due = _add_days(filed_date, self._profile().policy_windows.get("opposition_answer_days", 40))
        proceeding = OppositionProceeding(
            proceeding_id=proceeding_id, matter_id=matter.matter_id, proceeding_type=proceeding_type,
            opposing_party=OpposingParty(
                name=str(opposing_party.get("name", "")),
                address=str(opposing_party.get("address", "")),
                counsel_name=str(opposing_party.get("counsel_name", "")),
            ),
            grounds=list(grounds or []), filed_date=filed_date, answer_due_date=answer_due,
            status="instituted",
            estta_filings=[EsttaFiling(filed_date=filed_date,
                                       filing_name=estta_filing_name or "Notice of Opposition",
                                       sequence_number=1)],
        )
        self.config.proceedings[proceeding_id] = proceeding

        code = 790 if proceeding_type == "cancellation" else 774
        self._apply_status(matter, code)
        matter.status_date = filed_date
        self._event(matter.matter_id, filed_date, "OPP",
                    "%s instituted (%s)" % (proceeding_type.replace("_", " "), proceeding_id),
                    "ttab", "TTAB", "TTAB", 6)
        deadline = self._deadline(
            matter.matter_id, "opposition_answer", "Answer the notice of opposition", "37 CFR 2.106(b)",
            filed_date, answer_due, proceeding_id,
        )
        return {
            "proceeding_id": proceeding_id,
            "matter_id": matter.matter_id,
            "proceeding_type": proceeding_type,
            "opposing_party": proceeding.opposing_party.model_dump(),
            "grounds": proceeding.grounds,
            "filed_date": filed_date,
            "answer_due_date": answer_due,
            "status": proceeding.status,
            "estta_filings": [e.model_dump() for e in proceeding.estta_filings],
            "matter_status": {
                "status_code": matter.status_code,
                "status_description": matter.status_description,
                "tm5_status_descriptor": matter.tm5_status_descriptor,
            },
            "deadlines_created": [{
                "deadline_id": deadline.deadline_id,
                "category": deadline.category,
                "due_date": deadline.due_date,
                "regulation": deadline.regulation,
            }],
        }

    @tool
    def respond_to_opposition(self, proceeding_id: Optional[str] = None, filed_date: Optional[str] = None,
                              defenses: Optional[List[str]] = None, consent_to_extend: bool = False,
                              note: Optional[str] = None) -> dict:
        """File the applicant's answer, advance the proceeding to discovery and close the answer clock.

        Args:
            proceeding_id: TTAB proceeding.
            filed_date: Answer filing date; defaults to the practice date.
            defenses: Defenses pleaded.
            consent_to_extend: Stipulated extension permitting a late answer.
            note: Attorney note recorded on the prosecution history entry.

        Returns:
            Dictionary describing the answer, the new proceeding status and the closed deadline.
        """
        reference = self._opt(proceeding_id)
        proceeding = self.config.proceedings.get(reference) if reference else None
        if proceeding is None and reference and reference.isdigit() and len(reference) == 8:
            proceeding = self.config.proceedings.get("TTAB-" + reference)
        if proceeding is None:
            return _error(404, "PROCEEDING_NOT_FOUND", "No TTAB proceeding with id %s." % proceeding_id,
                          details={"proceeding_id": proceeding_id})
        explicit_date = filed_date is not None
        if filed_date is None:
            filed_date = self._today_str()
        if _parse_date(filed_date) is None:
            return _error(422, "INVALID_REQUEST", "filed_date must be an ISO-8601 date.",
                          details={"field": "filed_date"})
        if proceeding.answer_filed_date is not None:
            if not explicit_date or filed_date == proceeding.answer_filed_date:
                answered = self._open_deadline(proceeding.matter_id, "opposition_answer",
                                               proceeding.proceeding_id)
                return {
                    "proceeding_id": proceeding.proceeding_id,
                    "answer_filed_date": proceeding.answer_filed_date,
                    "status": proceeding.status,
                    "estta_filings": [e.model_dump() for e in proceeding.estta_filings],
                    "filing": None,
                    "deadline": None if answered is None else self._view_deadline(answered),
                    "idempotent": True,
                }
            return _error(409, "ANSWER_ALREADY_FILED",
                          "An answer for %s was already filed on %s."
                          % (proceeding.proceeding_id, proceeding.answer_filed_date),
                          regulation="37 CFR 2.106(b)",
                          details={"proceeding_id": proceeding.proceeding_id,
                                   "answer_filed_date": proceeding.answer_filed_date})
        if _parse_date(filed_date) > _parse_date(proceeding.answer_due_date) and not consent_to_extend:
            return _error(422, "ANSWER_PERIOD_EXPIRED",
                          "The answer period for %s closed %s; a stipulated extension is required."
                          % (proceeding.proceeding_id, proceeding.answer_due_date),
                          regulation="37 CFR 2.106(b)",
                          details={"proceeding_id": proceeding.proceeding_id,
                                   "answer_due_date": proceeding.answer_due_date,
                                   "filed_date": filed_date})

        proceeding.answer_filed_date = filed_date
        proceeding.status = "discovery"
        sequence = len(proceeding.estta_filings) + 1
        proceeding.estta_filings.append(
            EsttaFiling(filed_date=filed_date, filing_name="Answer", sequence_number=sequence)
        )
        matter = self._matter(proceeding.matter_id)
        filing = self._record_filing(
            proceeding.matter_id, "opposition_answer", "ttab_estta", filed_date,
            max(1, matter.class_count) if matter else 1, 0, "ANS", "TTAB", "TTAB",
            document_ids=[], pages=1,
        )
        description = "Answer to %s filed" % proceeding.proceeding_id
        if defenses:
            description += "; defenses: " + ", ".join(defenses)
        if consent_to_extend:
            description += "; stipulated extension of time"
        if note:
            description += "; note: " + str(note)
        self._event(proceeding.matter_id, filed_date, "ANS", description, "ttab", "TTAB", "TTAB", 1)
        if matter is not None:
            matter.updated_at = self.config.current_time

        deadline = self._open_deadline(proceeding.matter_id, "opposition_answer", proceeding.proceeding_id)
        if deadline is not None:
            deadline.status = "met"
        return {
            "proceeding_id": proceeding.proceeding_id,
            "answer_filed_date": proceeding.answer_filed_date,
            "status": proceeding.status,
            "estta_filings": [e.model_dump() for e in proceeding.estta_filings],
            "filing": {
                "filing_id": filing.filing_id,
                "filing_type": filing.filing_type,
                "submission_method": filing.submission_method,
            },
            "deadline": None if deadline is None else self._view_deadline(deadline),
        }

    @tool
    def docket_notice_of_allowance(self, matter_id: Optional[str] = None,
                                   issue_date: Optional[str] = None) -> dict:
        """Record the notice of allowance for an intent-to-use matter and open the SOU window.

        Args:
            matter_id: Owning matter.
            issue_date: NOA issue date; defaults to the practice date.

        Returns:
            Dictionary describing the NOA, the new status and the created SOU deadline.
        """
        matter = self._matter(matter_id) if matter_id else None
        if matter is None:
            return _error(404, "MATTER_NOT_FOUND", "No matter with id %s." % matter_id,
                          details={"matter_id": matter_id})
        if matter.notice_of_allowance_date:
            return {
                "matter_id": matter.matter_id,
                "notice_of_allowance_date": matter.notice_of_allowance_date,
                "sou_deadline": matter.sou_deadline,
                "status": "notice_of_allowance_on_file",
                "idempotent": True,
                "matter_status": {
                    "status_code": matter.status_code,
                    "status_description": matter.status_description,
                    "tm5_status_descriptor": matter.tm5_status_descriptor,
                },
                "deadlines_created": [],
            }
        if issue_date is None:
            issue_date = self._today_str()
        if _parse_date(issue_date) is None:
            return _error(422, "INVALID_REQUEST", "issue_date must be an ISO-8601 date.",
                          details={"field": "issue_date"})
        if matter.status_code != 686:
            return _error(409, "NOT_PUBLISHED",
                          "Matter %s is in status %s and has not reached publication." % (matter.matter_id,
                                                                                          matter.status_code),
                          regulation="TMEP 1108",
                          details={"matter_id": matter.matter_id, "status_code": matter.status_code})
        live = self._live_proceeding(matter.matter_id)
        if live is not None:
            return _error(409, "OPPOSITION_PENDING",
                          "Matter %s has a live TTAB proceeding %s." % (matter.matter_id, live.proceeding_id),
                          regulation="15 U.S.C. §1063(a)",
                          details={"matter_id": matter.matter_id, "proceeding_id": live.proceeding_id})

        sou_deadline = _add_days(issue_date, self._profile().policy_windows.get("sou_window_days", 180))
        matter.notice_of_allowance_date = issue_date
        matter.sou_deadline = sou_deadline
        self._apply_status(matter, 688)
        matter.status_date = issue_date
        self._event(matter.matter_id, issue_date, "NOA", "Notice of allowance issued", "uspto", "TSDR", "PUB", 2)
        deadline = self._deadline(
            matter.matter_id, "sou", "File statement of use or request an extension", "15 U.S.C. §1051(d)",
            issue_date, sou_deadline, matter.matter_id,
        )
        return {
            "matter_id": matter.matter_id,
            "notice_of_allowance_date": issue_date,
            "sou_deadline": sou_deadline,
            "matter_status": {
                "status_code": matter.status_code,
                "status_description": matter.status_description,
                "tm5_status_descriptor": matter.tm5_status_descriptor,
            },
            "deadlines_created": [{
                "deadline_id": deadline.deadline_id,
                "category": deadline.category,
                "due_date": deadline.due_date,
                "regulation": deadline.regulation,
            }],
        }

    @tool
    def file_extension_of_time(self, matter_id: Optional[str] = None, filed_date: Optional[str] = None,
                               classes_paid: Optional[int] = None) -> dict:
        """Request one six-month Statement-of-Use extension within the 36-month cap.

        Args:
            matter_id: Owning matter.
            filed_date: Filing date of the extension request; defaults to the practice date.
            classes_paid: Classes covered; defaults to the matter's active classes.

        Returns:
            Dictionary describing the granted extension and the rolled SOU deadline.
        """
        matter = self._matter(matter_id) if matter_id else None
        if matter is None:
            return _error(404, "MATTER_NOT_FOUND", "No matter with id %s." % matter_id,
                          details={"matter_id": matter_id})
        if filed_date is None:
            filed_date = self._today_str()
        if _parse_date(filed_date) is None:
            return _error(422, "INVALID_REQUEST", "filed_date must be an ISO-8601 date.",
                          details={"field": "filed_date"})
        windows = self._profile().policy_windows
        if matter.registration_number is not None:
            return _error(409, "SOU_WINDOW_CLOSED",
                          "Matter %s is registered as %s; the intent-to-use window has closed."
                          % (matter.matter_id, matter.registration_number),
                          regulation="TMEP 1108.01",
                          details={"matter_id": matter.matter_id,
                                   "registration_number": matter.registration_number})
        for prior_filing in sorted(self.config.filings.values(), key=lambda f: f.filing_id):
            if prior_filing.matter_id == matter.matter_id \
                    and prior_filing.filing_type == "statement_of_use":
                return _error(409, "SOU_ALREADY_FILED",
                              "A statement of use for %s was filed on %s; no further extension of the "
                              "intent-to-use period is available."
                              % (matter.matter_id, prior_filing.filed_date),
                              regulation="15 U.S.C. \u00a71051(d)",
                              details={"matter_id": matter.matter_id,
                                       "filing_id": prior_filing.filing_id,
                                       "filed_date": prior_filing.filed_date})
        if matter.status_code not in INTENT_TO_USE_STATUS_CODES:
            return _error(409, "SOU_WINDOW_CLOSED",
                          "Matter %s is in status %s, which is not an open intent-to-use window."
                          % (matter.matter_id, matter.status_code),
                          regulation="TMEP 1108.01",
                          details={"matter_id": matter.matter_id,
                                   "status_code": matter.status_code})
        if not matter.notice_of_allowance_date or not matter.sou_deadline:
            return _error(409, "SOU_WINDOW_CLOSED",
                          "Matter %s has no open statement-of-use window." % matter.matter_id,
                          regulation="TMEP 1108.01",
                          details={"matter_id": matter.matter_id,
                                   "notice_of_allowance_date": matter.notice_of_allowance_date})
        if _parse_date(filed_date) > _parse_date(matter.sou_deadline):
            return _error(409, "SOU_WINDOW_CLOSED",
                          "The statement-of-use deadline %s for %s has passed."
                          % (matter.sou_deadline, matter.matter_id),
                          regulation="TMEP 1108.01",
                          details={"matter_id": matter.matter_id, "sou_deadline": matter.sou_deadline,
                                   "filed_date": filed_date})
        if classes_paid is None:
            classes_paid = self._default_classes(matter)
        if not isinstance(classes_paid, int) or classes_paid < 1:
            return _error(422, "INVALID_REQUEST", "classes_paid must be a positive integer.",
                          details={"field": "classes_paid"})
        for prior in self.config.extension_requests.values():
            if prior.matter_id == matter.matter_id and prior.filed_date == filed_date:
                return _error(409, "EXTENSION_ALREADY_REQUESTED",
                              "An extension request for %s was already filed on %s."
                              % (matter.matter_id, filed_date),
                              regulation="TMEP 1108.01",
                              details={"matter_id": matter.matter_id, "filed_date": filed_date})

        used = len([e for e in self.config.extension_requests.values()
                    if e.matter_id == matter.matter_id and e.status in ("filed", "granted")])
        maximum = windows.get("sou_max_extensions", 5)
        if used >= maximum:
            return _error(409, "SOU_EXTENSION_LIMIT_REACHED",
                          "Matter %s has already used its five permitted Statement-of-Use extensions."
                          % matter.matter_id,
                          regulation="TMEP 1108.01",
                          details={"matter_id": matter.matter_id, "extensions_used": used,
                                   "sou_max_extensions": maximum})

        number = used + 1
        new_due = _add_days(matter.sou_deadline, windows.get("sou_window_days", 180))
        cap = _add_months(matter.notice_of_allowance_date, windows.get("sou_max_total_months", 36))
        if _parse_date(new_due) > _parse_date(cap):
            return _error(422, "EXTENSION_BEYOND_THIRTY_SIX_MONTHS",
                          "The requested deadline %s would run beyond %s, thirty-six months from the notice "
                          "of allowance." % (new_due, cap),
                          regulation="TMEP 1108.01",
                          details={"matter_id": matter.matter_id,
                                   "new_due_date": new_due,
                                   "noa_max_date": cap})

        fee = self._fee("sou_extension_per_class") * classes_paid
        extension_id = self._next("next_extension_seq", "EXT-", 4)
        record = ExtensionRequest(
            extension_id=extension_id, matter_id=matter.matter_id, extension_number=number,
            filed_date=filed_date, granted=True, new_due_date=new_due, fee_amount_usd=fee, status="granted",
        )
        self.config.extension_requests[extension_id] = record
        self._record_filing(matter.matter_id, "sou_extension", "teas_standard", filed_date, classes_paid,
                            fee, "SOU", "APP", "TEAS", pages=1)
        matter.sou_deadline = new_due
        self._apply_status(matter, 730 + (number - 1))
        matter.status_date = filed_date
        self._event(matter.matter_id, filed_date, "SOU",
                    "Request for extension number %d granted until %s" % (number, new_due),
                    "firm", "TEAS", "APP", 1)

        deadline = self._open_deadline(matter.matter_id, "sou")
        if deadline is not None:
            deadline.due_date = new_due
            deadline.status = "extended"
            deadline.days_remaining = (_parse_date(new_due) - self._today()).days
        return {
            "extension_id": extension_id,
            "matter_id": matter.matter_id,
            "extension_number": number,
            "filed_date": filed_date,
            "granted": True,
            "new_due_date": new_due,
            "fee_amount_usd": fee,
            "status": record.status,
            "matter_status": {
                "status_code": matter.status_code,
                "status_description": matter.status_description,
                "tm5_status_descriptor": matter.tm5_status_descriptor,
            },
            "deadline": None if deadline is None else {
                "category": deadline.category,
                "due_date": deadline.due_date,
                "status": deadline.status,
            },
        }

    @tool
    def file_statement_of_use(self, matter_id: Optional[str] = None, filed_date: Optional[str] = None,
                              classes_paid: Optional[int] = None,
                              use_evidence: Optional[dict] = None) -> dict:
        """File the Statement of Use, convert every 1(b) class to 1(a) and open the registration clock.

        Args:
            matter_id: Owning matter.
            filed_date: SOU filing date; defaults to the practice date.
            classes_paid: Classes covered; defaults to the matter's active classes.
            use_evidence: Class number -> {first_use_anywhere_date, first_use_in_commerce_date, specimen_refs}.

        Returns:
            Dictionary describing the filing, the converted classes and the registration deadline.
        """
        matter = self._matter(matter_id) if matter_id else None
        if matter is None:
            return _error(404, "MATTER_NOT_FOUND", "No matter with id %s." % matter_id,
                          details={"matter_id": matter_id})
        if filed_date is None:
            filed_date = self._today_str()
        if _parse_date(filed_date) is None:
            return _error(422, "INVALID_REQUEST", "filed_date must be an ISO-8601 date.",
                          details={"field": "filed_date"})
        if not matter.notice_of_allowance_date or not matter.sou_deadline:
            return _error(409, "SOU_WINDOW_CLOSED",
                          "Matter %s has no open statement-of-use window." % matter.matter_id,
                          regulation="15 U.S.C. §1051(d)",
                          details={"matter_id": matter.matter_id})
        if _parse_date(filed_date) > _parse_date(matter.sou_deadline):
            return _error(409, "SOU_DEADLINE_PASSED",
                          "The Statement-of-Use deadline %s for %s has passed."
                          % (matter.sou_deadline, matter.matter_id),
                          regulation="15 U.S.C. §1051(d)",
                          details={"matter_id": matter.matter_id, "sou_deadline": matter.sou_deadline,
                                   "filed_date": filed_date})
        if classes_paid is None:
            classes_paid = self._default_classes(matter)
        if not isinstance(classes_paid, int) or classes_paid < 1:
            return _error(422, "INVALID_REQUEST", "classes_paid must be a positive integer.",
                          details={"field": "classes_paid"})
        if not isinstance(use_evidence, dict):
            return _error(422, "MISSING_USE_EVIDENCE",
                          "use_evidence must be an object keyed by class number.",
                          regulation="15 U.S.C. §1051(d)", details={})

        pending = [c for c in self._classes(matter.matter_id) if c.status == "active" and c.basis == "1(b)"]
        if not pending:
            return _error(409, "SOU_ALREADY_FILED",
                          "Matter %s has no remaining 1(b) classes; a statement of use is already on file."
                          % matter.matter_id,
                          regulation="15 U.S.C. §1051(d)",
                          details={"matter_id": matter.matter_id})
        normalized = {}
        for key, value in use_evidence.items():
            number = int(key) if isinstance(key, str) and str(key).isdigit() else key
            if not isinstance(number, int) or number not in NICE_CLASSES:
                return _error(422, "UNKNOWN_NICE_CLASS", "Unknown Nice class %r in use_evidence." % key,
                              details={"class_number": key})
            if not isinstance(value, dict):
                return _error(422, "MISSING_USE_EVIDENCE",
                              "Use evidence for class %s must be an object." % number,
                              details={"class_number": number})
            normalized[number] = value
        for klass in pending:
            if klass.class_number not in normalized:
                return _error(422, "MISSING_USE_EVIDENCE",
                              "Class %s has no use evidence." % klass.class_number,
                              regulation="15 U.S.C. §1051(d)",
                              details={"class_number": klass.class_number, "matter_id": matter.matter_id})

        evidence_summary = {}
        specimen_refs = []
        for number in sorted(normalized):
            value = normalized[number]
            anywhere = value.get("first_use_anywhere_date")
            in_commerce = value.get("first_use_in_commerce_date")
            refs = value.get("specimen_refs") or []
            if not isinstance(refs, list):
                return _error(422, "MISSING_USE_EVIDENCE",
                              "specimen_refs for class %s must be a list." % number,
                              details={"class_number": number})
            if not anywhere or not in_commerce:
                return _error(422, "MISSING_USE_EVIDENCE",
                              "Class %s requires first_use_anywhere_date and first_use_in_commerce_date."
                              % number, regulation="15 U.S.C. §1051(d)",
                              details={"class_number": number})
            for label, value_date in (("first_use_anywhere_date", anywhere),
                                      ("first_use_in_commerce_date", in_commerce)):
                if _parse_date(value_date) is None:
                    return _error(422, "MISSING_USE_EVIDENCE",
                                  "%s for class %s must be an ISO-8601 date." % (label, number),
                                  details={"class_number": number, "field": label})
                if _parse_date(value_date) > _parse_date(filed_date):
                    return _error(422, "USE_DATE_AFTER_FILED_DATE",
                                  "First-use date %s for class %s is after the filing date %s."
                                  % (value_date, number, filed_date),
                                  regulation="15 U.S.C. §1051(d)",
                                  details={"class_number": number, "value": value_date,
                                           "filed_date": filed_date})
            evidence_summary[str(number)] = {
                "first_use_anywhere_date": anywhere,
                "first_use_in_commerce_date": in_commerce,
                "specimen_count": len(refs),
            }
            specimen_refs.extend([str(r) for r in refs])

        for klass in pending:
            value = normalized[klass.class_number]
            klass.basis = "1(a)"
            klass.first_use_anywhere_date = value["first_use_anywhere_date"]
            klass.first_use_in_commerce_date = value["first_use_in_commerce_date"]
            refs = value.get("specimen_refs") or []
            klass.specimen_count = max(klass.specimen_count, len(refs))

        extensions_used = len([e for e in self.config.extension_requests.values()
                               if e.matter_id == matter.matter_id and e.status == "granted"])
        fee = self._fee("sou_per_class") * classes_paid
        filing = self._record_filing(
            matter.matter_id, "statement_of_use", "teas_standard", filed_date, classes_paid, fee,
            "SOU", "APP", "TEAS", document_ids=specimen_refs, pages=1 + len(specimen_refs),
        )
        self._apply_status(matter, 744)
        matter.status_date = filed_date
        self._event(matter.matter_id, filed_date, "SOU",
                    "Statement of use filed for %d class(es)" % len(pending), "firm", "TEAS", "APP",
                    pages=filing.total_page_quantity)

        for deadline in self.config.deadlines.values():
            if deadline.matter_id == matter.matter_id and deadline.category == "sou" and deadline.status not in ("met", "waived"):
                deadline.status = "met"
        registration_due = _add_days(filed_date, 90)
        deadline = self._deadline(
            matter.matter_id, "registration", "Registration to issue after accepted statement of use",
            "15 U.S.C. §1051(d)", filed_date, registration_due, matter.matter_id,
        )
        return {
            "filing_id": filing.filing_id,
            "matter_id": matter.matter_id,
            "filing_type": filing.filing_type,
            "submission_method": filing.submission_method,
            "filed_date": filing.filed_date,
            "classes_paid": filing.classes_paid,
            "fee_amount_usd": filing.fee_amount_usd,
            "status": filing.status,
            "extension_number_used": extensions_used,
            "use_evidence": evidence_summary,
            "matter_status": {
                "status_code": matter.status_code,
                "status_description": matter.status_description,
                "tm5_status_descriptor": matter.tm5_status_descriptor,
            },
            "deadlines_created": [{
                "category": deadline.category,
                "due_date": deadline.due_date,
                "regulation": deadline.regulation,
            }],
        }

    @tool
    def record_registration(self, matter_id: Optional[str] = None, registration_number: Optional[str] = None,
                            registration_date: Optional[str] = None) -> dict:
        """Record the registration and create the post-registration maintenance obligations.

        Args:
            matter_id: Owning matter.
            registration_number: USPTO registration number.
            registration_date: Registration date; defaults to the practice date.

        Returns:
            Dictionary describing the registration and the created maintenance obligations.
        """
        matter = self._matter(matter_id) if matter_id else None
        if matter is None:
            return _error(404, "MATTER_NOT_FOUND", "No matter with id %s." % matter_id,
                          details={"matter_id": matter_id})
        if matter.registration_number:
            return _error(409, "ALREADY_REGISTERED",
                          "Matter %s is already registered as %s."
                          % (matter.matter_id, matter.registration_number),
                          regulation="15 U.S.C. §1057",
                          details={"matter_id": matter.matter_id,
                                   "registration_number": matter.registration_number})
        if not registration_number or not str(registration_number).isdigit() or len(str(registration_number)) != 7:
            return _error(422, "INVALID_REGISTRATION_NUMBER",
                          "registration_number must be a 7-digit USPTO registration number.",
                          details={"registration_number": registration_number})
        if registration_date is None:
            registration_date = self._today_str()
        if _parse_date(registration_date) is None:
            return _error(422, "INVALID_REQUEST", "registration_date must be an ISO-8601 date.",
                          details={"field": "registration_date"})
        for other in self.config.matters.values():
            if other.registration_number == str(registration_number) and other.matter_id != matter.matter_id:
                return _error(422, "REGISTRATION_NUMBER_IN_USE",
                              "Registration number %s is already docked to %s."
                              % (registration_number, other.matter_id),
                              details={"registration_number": str(registration_number),
                                       "matter_id": other.matter_id})
        live = self._live_proceeding(matter.matter_id)
        if live is not None:
            return _error(422, "LIVE_OPPOSITION_PENDING",
                          "Matter %s has a live TTAB proceeding %s and cannot register."
                          % (matter.matter_id, live.proceeding_id),
                          regulation="15 U.S.C. §1063(a)",
                          details={"matter_id": matter.matter_id, "proceeding_id": live.proceeding_id})
        if not matter.publication_date:
            return _error(409, "NOT_APPROVED_FOR_PUBLICATION",
                          "Matter %s has not been published for opposition and cannot register."
                          % matter.matter_id,
                          regulation="TMEP 1108",
                          details={"matter_id": matter.matter_id, "status_code": matter.status_code})
        window_end = matter.opposition_extension_expires_at or matter.opposition_deadline
        if window_end and _parse_date(registration_date) < _parse_date(window_end):
            return _error(409, "OPPOSITION_PERIOD_CLOSED",
                          "The opposition window for %s does not close until %s."
                          % (matter.matter_id, window_end),
                          regulation="15 U.S.C. §1063(a)",
                          details={"matter_id": matter.matter_id, "opposition_window_end": window_end,
                                   "registration_date": registration_date})
        unperfected = [c.class_number for c in self._classes(matter.matter_id)
                       if c.status == "active" and c.basis == "1(b)"]
        if unperfected:
            return _error(422, "BASIS_NOT_PERFECTED",
                          "Classes %s still rest on a 1(b) basis and must be converted before registration."
                          % ", ".join(str(n) for n in sorted(unperfected)),
                          regulation="15 U.S.C. §1051(d)",
                          details={"matter_id": matter.matter_id, "class_numbers": sorted(unperfected)})

        matter.registration_number = str(registration_number)
        matter.registration_date = registration_date
        matter.transaction_type = "registration"
        matter.renewal_due_date = _add_months(registration_date, 120)
        self._apply_status(matter, 700)
        matter.status_date = registration_date
        self._event(matter.matter_id, registration_date, "REG", "Registration certificate issued",
                    "uspto", "TSDR", "REG", 1)

        section_8_start = _add_months(registration_date, 60)
        section_8_end = _add_months(registration_date, 72)
        section_8_grace = _add_months(registration_date, 78)
        section_89_start = _add_months(registration_date, 108)
        section_89_end = _add_months(registration_date, 120)
        section_89_grace = _add_months(registration_date, 126)
        d8 = self._deadline(
            matter.matter_id, "section_8", "File section 8 declaration of continued use",
            "15 U.S.C. §1058", section_8_start, section_8_end, matter.matter_id,
            grace_end_date=section_8_grace,
        )
        d89 = self._deadline(
            matter.matter_id, "section_8_and_9", "File combined section 8 and 9 renewal",
            "15 U.S.C. §§1058,1059", section_89_start, section_89_end, matter.matter_id,
            grace_end_date=section_89_grace,
        )
        for deadline in self.config.deadlines.values():
            if deadline.matter_id == matter.matter_id and deadline.category == "registration" and deadline.status not in ("met", "waived"):
                deadline.status = "met"
        return {
            "matter_id": matter.matter_id,
            "registration_number": matter.registration_number,
            "registration_date": matter.registration_date,
            "renewal_due_date": matter.renewal_due_date,
            "matter_status": {
                "status_code": matter.status_code,
                "status_description": matter.status_description,
                "tm5_status_descriptor": matter.tm5_status_descriptor,
                "live_dead": matter.live_dead,
            },
            "deadlines_created": [
                {"category": d8.category, "basis_date": d8.basis_date, "due_date": d8.due_date,
                 "grace_end_date": d8.grace_end_date, "regulation": d8.regulation},
                {"category": d89.category, "basis_date": d89.basis_date, "due_date": d89.due_date,
                 "grace_end_date": d89.grace_end_date, "regulation": d89.regulation},
            ],
        }

    @tool
    def file_maintenance_declaration(self, matter_id: Optional[str] = None,
                                     filing_section: Optional[str] = None, filed_date: Optional[str] = None,
                                     classes_paid: Optional[int] = None, goods_deleted: Optional[dict] = None,
                                     specimen_refs: Optional[List[str]] = None,
                                     excusable_nonuse: bool = False,
                                     incontestability_claim: bool = False) -> dict:
        """File a section 8, 8&9, 9, 15 or 71 maintenance declaration and discharge its obligation.

        Args:
            matter_id: Owning matter.
            filing_section: 8 | 8_and_9 | 9 | 15 | 71.
            filed_date: Filing date; defaults to the practice date.
            classes_paid: Classes covered; defaults to the matter's active classes.
            goods_deleted: Class number -> list of deleted goods/services.
            specimen_refs: Specimen references, one per class.
            excusable_nonuse: Claim of excusable nonuse waiving the specimen requirement.
            incontestability_claim: Whether a section 15 incontestability claim is combined.

        Returns:
            Dictionary describing the filing, the maintenance window and the new matter status.
        """
        matter = self._matter(matter_id) if matter_id else None
        if matter is None:
            return _error(404, "MATTER_NOT_FOUND", "No matter with id %s." % matter_id,
                          details={"matter_id": matter_id})
        if filing_section not in ("8", "8_and_9", "9", "15", "71"):
            return _error(422, "INVALID_SECTION", "filing_section must be one of 8, 8_and_9, 9, 15, 71.",
                          details={"filing_section": filing_section})
        if filed_date is None:
            filed_date = self._today_str()
        if _parse_date(filed_date) is None:
            return _error(422, "INVALID_REQUEST", "filed_date must be an ISO-8601 date.",
                          details={"field": "filed_date"})
        if not matter.registration_date:
            return _error(409, "MATTER_NOT_REGISTERED",
                          "Matter %s is not registered and has no maintenance obligation." % matter.matter_id,
                          regulation="15 U.S.C. §1058",
                          details={"matter_id": matter.matter_id})
        if classes_paid is None:
            classes_paid = self._default_classes(matter)
        if not isinstance(classes_paid, int) or classes_paid < 1:
            return _error(422, "INVALID_REQUEST", "classes_paid must be a positive integer.",
                          details={"field": "classes_paid"})

        reg = matter.registration_date
        section_8_window = (_add_months(reg, 60), _add_months(reg, 72), _add_months(reg, 78))
        section_89_window = (_add_months(reg, 108), _add_months(reg, 120), _add_months(reg, 126))
        if filing_section in ("8", "71"):
            start, end, grace = section_8_window
        elif filing_section in ("9", "8_and_9"):
            start, end, grace = section_89_window
        else:
            start, end, grace = _add_months(reg, 60), None, None

        filed = _parse_date(filed_date)
        if filing_section == "9" and _parse_date(section_8_window[0]) <= filed <= _parse_date(section_8_window[2]):
            return _error(422, "INCORRECT_SECTION_FOR_DATE",
                          "A section 9 renewal alone is not the correct filing between the 5th and 6th "
                          "anniversaries; use section 8 or section 8 and 9.",
                          regulation="15 U.S.C. §1059",
                          details={"matter_id": matter.matter_id, "filed_date": filed_date,
                                   "section_8_window": {"start": section_8_window[0], "end": section_8_window[1],
                                                        "grace_end": section_8_window[2]}})
        if filing_section in ("8", "71") and _parse_date(section_89_window[0]) <= filed <= _parse_date(section_89_window[2]):
            return _error(422, "INCORRECT_SECTION_FOR_DATE",
                          "Between the 9th and 10th anniversaries the combined section 8 and 9 renewal is "
                          "required, not a section %s alone." % filing_section,
                          regulation="15 U.S.C. §1059",
                          details={"matter_id": matter.matter_id, "filed_date": filed_date,
                                   "section_8_and_9_window": {"start": section_89_window[0],
                                                              "end": section_89_window[1],
                                                              "grace_end": section_89_window[2]}})

        if filed < _parse_date(start):
            return _error(409, "WINDOW_NOT_OPEN",
                          "The section %s filing window for %s does not open until %s."
                          % (filing_section, matter.matter_id, start),
                          regulation="15 U.S.C. §1058",
                          details={"matter_id": matter.matter_id, "window_start": start,
                                   "filed_date": filed_date})
        in_grace = False
        if end is not None and filed > _parse_date(end):
            if grace is None or filed > _parse_date(grace):
                return _error(409, "GRACE_PERIOD_EXPIRED",
                              "The section %s grace period for %s closed %s; the registration is subject to "
                              "cancellation." % (filing_section, matter.matter_id, grace),
                              regulation="15 U.S.C. §1058",
                              details={"matter_id": matter.matter_id, "grace_end_date": grace,
                                       "filed_date": filed_date})
            in_grace = True

        refs = list(specimen_refs or [])
        if not excusable_nonuse and len(refs) < max(1, classes_paid):
            return _error(422, "MISSING_SPECIMEN",
                          "A specimen is required for each class unless excusable nonuse is claimed.",
                          regulation="15 U.S.C. §1058",
                          details={"matter_id": matter.matter_id, "specimen_refs": len(refs),
                                   "classes_paid": classes_paid})

        if filing_section == "9":
            filing_type = "section_9"
            doc_code = "D89"
        elif filing_section == "8_and_9":
            filing_type = "section_8_and_9"
            doc_code = "D89"
        elif filing_section == "15":
            filing_type = "section_15"
            doc_code = "D15"
        elif filing_section == "71":
            filing_type = "section_8"
            doc_code = "D8"
        else:
            filing_type = "section_8"
            doc_code = "D8"
        guard_categories = {
            "8": ("section_8",), "71": ("section_8",), "9": ("section_8_and_9",),
            "8_and_9": ("section_8_and_9",), "15": ("section_15_optional",),
        }[filing_section]
        already_filed = any(f.matter_id == matter.matter_id and f.filing_type == filing_type
                            for f in self.config.filings.values())
        if already_filed and not any(self._open_deadline(matter.matter_id, c) for c in guard_categories):
            return _error(409, "OBLIGATION_ALREADY_MET",
                          "The section %s obligation for %s has already been discharged."
                          % (filing_section, matter.matter_id),
                          regulation="15 U.S.C. §1058",
                          details={"matter_id": matter.matter_id, "filing_section": filing_section})

        deletions = goods_deleted if isinstance(goods_deleted, dict) else {}
        if goods_deleted is not None and not isinstance(goods_deleted, dict):
            return _error(422, "INVALID_REQUEST", "goods_deleted must be an object keyed by class number.",
                          details={"field": "goods_deleted"})
        affected = []
        planned = []
        for key, items in deletions.items():
            number = int(key) if isinstance(key, str) and str(key).isdigit() else key
            klass = None
            for candidate in self._classes(matter.matter_id):
                if candidate.class_number == number and candidate.status == "active":
                    klass = candidate
                    break
            if klass is None:
                return _error(422, "UNKNOWN_NICE_CLASS",
                              "No active class %r exists on matter %s." % (key, matter.matter_id),
                              details={"class_number": key, "matter_id": matter.matter_id})
            if not isinstance(items, list):
                return _error(422, "INVALID_REQUEST",
                              "goods_deleted values must be lists of deleted goods/services.",
                              details={"class_number": key})
            planned.append((klass, "; ".join(str(i) for i in items)))
            affected.append(number)
        for klass, text in planned:
            klass.deleted_reason = ("Deleted by maintenance filing: " + text)[:5000]
            if text.strip().lower() == (klass.goods_services_text or "").strip().lower():
                klass.status = "deleted"
        self._sync_class_count(matter)

        for klass in self._classes(matter.matter_id, active_only=True):
            klass.specimen_count = max(klass.specimen_count, len(refs))

        if filing_section == "8_and_9":
            fee = (self._fee("section_8_per_class") + self._fee("section_9_per_class")) * classes_paid
        elif filing_section == "9":
            fee = self._fee("section_9_per_class") * classes_paid
        elif filing_section == "15":
            fee = self._fee("section_15_per_class") * classes_paid
        else:
            fee = self._fee("section_8_per_class") * classes_paid
        if filing_section in ("8", "71") and incontestability_claim:
            fee += self._fee("section_15_per_class") * classes_paid

        irregularities = ["excusable_nonuse"] if excusable_nonuse else []
        if goods_deleted:
            irregularities.append("goods_deleted")
        if in_grace:
            irregularities.append("grace_period_surcharge_disclosed")
        filing = self._record_filing(
            matter.matter_id, filing_type, "teas_standard", filed_date, classes_paid, fee,
            doc_code, "REG", "TEAS", document_ids=refs, irregularities=irregularities,
            pages=1 + len(refs),
        )
        self._event(matter.matter_id, filed_date, doc_code,
                    "Section %s declaration filed for %d class(es)" % (filing_section, classes_paid),
                    "firm", "TEAS", "REG", pages=filing.total_page_quantity)

        if filing_section == "71":
            code = 706
        elif filing_section == "15":
            code = 703
        elif filing_section == "8_and_9" or filing_section == "9":
            code = 800
            matter.renewal_due_date = _add_months(reg, 240)
        elif incontestability_claim:
            code = 702
        else:
            code = 701
        self._apply_status(matter, code)
        matter.status_date = filed_date

        closed = None
        target_categories = {
            "8": ("section_8",), "71": ("section_8",), "9": ("section_8_and_9",),
            "8_and_9": ("section_8_and_9",), "15": ("section_15_optional",),
        }[filing_section]
        for category in target_categories:
            deadline = self._open_deadline(matter.matter_id, category)
            if deadline is not None:
                deadline.status = "met"
                closed = deadline
                break
        return {
            "filing_id": filing.filing_id,
            "matter_id": matter.matter_id,
            "filing_type": filing.filing_type,
            "filing_section": filing_section,
            "window": {"start": start, "end": end, "grace_end": grace},
            "filed_date": filed_date,
            "in_grace_period": in_grace,
            "classes_paid": filing.classes_paid,
            "fee_amount_usd": filing.fee_amount_usd,
            "goods_deleted": deletions,
            "deleted_classes": sorted(affected),
            "status": filing.status,
            "matter_status": {
                "status_code": matter.status_code,
                "status_description": matter.status_description,
                "tm5_status_descriptor": matter.tm5_status_descriptor,
                "renewal_due_date": matter.renewal_due_date,
            },
            "deadline": None if closed is None else {
                "category": closed.category,
                "status": closed.status,
                "grace_end_date": closed.grace_end_date,
            },
        }

    @tool
    def file_section_7_amendment(self, matter_id: Optional[str] = None, filed_date: Optional[str] = None,
                                 deletions: Optional[dict] = None,
                                 correction: Optional[dict] = None) -> dict:
        """File a section 7 amendment deleting goods/services or correcting non-material register data.

        Args:
            matter_id: Owning matter.
            filed_date: Filing date; defaults to the practice date.
            deletions: Class number -> list of deleted goods/services.
            correction: {mark_drawing_code, disclaimer} non-material corrections.

        Returns:
            Dictionary describing the filing, the deleted classes and the new matter status.
        """
        matter = self._matter(matter_id) if matter_id else None
        if matter is None:
            return _error(404, "MATTER_NOT_FOUND", "No matter with id %s." % matter_id,
                          details={"matter_id": matter_id})
        if matter.live_dead != "LIVE":
            return _error(409, "MATTER_DEAD", "Matter %s is dead and cannot be amended." % matter.matter_id,
                          regulation="TMEP 1609",
                          details={"matter_id": matter.matter_id, "status_code": matter.status_code})
        if filed_date is None:
            filed_date = self._today_str()
        if _parse_date(filed_date) is None:
            return _error(422, "INVALID_REQUEST", "filed_date must be an ISO-8601 date.",
                          details={"field": "filed_date"})
        payload = correction if isinstance(correction, dict) else {}
        if correction is not None and not isinstance(correction, dict):
            return _error(422, "INVALID_REQUEST", "correction must be an object.",
                          details={"field": "correction"})
        if "mark_text" in payload and payload.get("mark_text") != matter.mark_text:
            return _error(422, "INCORRECTABLE_CHANGE",
                          "Changing the mark from %s to %s is a material change and is not a section 7 matter."
                          % (matter.mark_text, payload.get("mark_text")),
                          regulation="TMEP 1609",
                          details={"matter_id": matter.matter_id,
                                   "requested_mark_text": payload.get("mark_text")})
        if "mark_drawing_code" in payload and payload.get("mark_drawing_code") not in MARK_DRAWING_CODES:
            return _error(422, "INVALID_MARK_DRAWING_CODE",
                          "Unknown mark drawing code %r." % payload.get("mark_drawing_code"),
                          details={"mark_drawing_code": payload.get("mark_drawing_code")})

        deletion_map = deletions if isinstance(deletions, dict) else {}
        if deletions is not None and not isinstance(deletions, dict):
            return _error(422, "INVALID_REQUEST", "deletions must be an object keyed by class number.",
                          details={"field": "deletions"})
        affected = []
        planned = []
        for key, items in deletion_map.items():
            number = int(key) if isinstance(key, str) and str(key).isdigit() else key
            klass = None
            for candidate in self._classes(matter.matter_id):
                if candidate.class_number == number:
                    klass = candidate
                    break
            if klass is None:
                return _error(422, "UNKNOWN_NICE_CLASS",
                              "No class %r exists on matter %s." % (key, matter.matter_id),
                              details={"class_number": key, "matter_id": matter.matter_id})
            if not isinstance(items, list):
                return _error(422, "INVALID_REQUEST", "deletions values must be lists of goods/services.",
                              details={"class_number": key})
            if klass.status != "active":
                continue
            planned.append((klass, "; ".join(str(i) for i in items)))
            affected.append(number)
        if not affected and not payload:
            return _error(422, "INVALID_REQUEST",
                          "A section 7 filing requires deletions or a correction.", details={})
        for klass, text in planned:
            klass.deleted_reason = ("Deleted by section 7: " + text)[:5000]
            if text.strip().lower() == (klass.goods_services_text or "").strip().lower():
                klass.status = "deleted"
        self._sync_class_count(matter)

        if "mark_drawing_code" in payload:
            matter.mark_drawing_code = payload["mark_drawing_code"]
        if payload.get("disclaimer"):
            for klass in self._classes(matter.matter_id, active_only=True):
                note = "Disclaimer: %s" % payload["disclaimer"]
                if note not in (klass.deleted_reason or ""):
                    klass.deleted_reason = ((klass.deleted_reason + "; ") if klass.deleted_reason else "") + note

        classes = max(1, len(affected))
        fee = self._fee("section_7_per_class") * classes
        filing = self._record_filing(
            matter.matter_id, "section_7", "teas_standard", filed_date, classes, fee, "S7", "REG", "TEAS",
            pages=1,
        )
        self._event(matter.matter_id, filed_date, "S7",
                    "Section 7 amendment filed deleting goods/services from class(es) %s"
                    % (", ".join(str(n) for n in sorted(affected)) or "none"),
                    "firm", "TEAS", "REG", 1)
        if matter.publication_date:
            tm5 = ("LIVE/REGISTRATION/Issued and Active" if matter.registration_number
                   else "LIVE/APPLICATION/Under Examination")
            self._apply_status(matter, 803, tm5=tm5)
            matter.status_date = filed_date
        else:
            self._touch(matter)
        return {
            "filing_id": filing.filing_id,
            "matter_id": matter.matter_id,
            "filing_type": filing.filing_type,
            "filed_date": filed_date,
            "deletions": deletion_map,
            "correction": payload,
            "status": filing.status,
            "matter_status": {
                "status_code": matter.status_code,
                "status_description": matter.status_description,
                "tm5_status_descriptor": matter.tm5_status_descriptor,
            },
            "deleted_classes": sorted(affected),
        }

    @tool
    def abandon_application(self, matter_id: Optional[str] = None, abandonment_date: Optional[str] = None,
                            reason: Optional[str] = None, express: bool = False) -> dict:
        """Abandon an application, cancel its open deadlines and open the petition-to-revive window.

        Args:
            matter_id: Owning matter.
            abandonment_date: Date of abandonment; defaults to the practice date.
            reason: One of abandonment_reasons.
            express: Express abandonment.

        Returns:
            Dictionary describing the abandonment, the cancelled deadlines and the revival deadline.
        """
        matter = self._matter(matter_id) if matter_id else None
        if matter is None:
            return _error(404, "MATTER_NOT_FOUND", "No matter with id %s." % matter_id,
                          details={"matter_id": matter_id})
        if matter.live_dead != "LIVE":
            return _error(409, "MATTER_ALREADY_DEAD",
                          "Matter %s is already dead." % matter.matter_id,
                          regulation="TMEP 1610",
                          details={"matter_id": matter.matter_id, "status_code": matter.status_code})
        if matter.registration_number:
            return _error(409, "CANNOT_ABANDON_REGISTRATION",
                          "Matter %s is registered; a registration must be surrendered or cancelled, not abandoned."
                          % matter.matter_id,
                          regulation="TMEP 1610",
                          details={"matter_id": matter.matter_id, "status_code": matter.status_code})
        if reason not in ABANDONMENT_REASONS:
            return _error(422, "UNKNOWN_ABANDONMENT_REASON",
                          "Unknown abandonment reason %r." % reason,
                          details={"reason": reason, "allowed": ABANDONMENT_REASONS})
        if abandonment_date is None:
            abandonment_date = self._today_str()
        if _parse_date(abandonment_date) is None:
            return _error(422, "INVALID_REQUEST", "abandonment_date must be an ISO-8601 date.",
                          details={"field": "abandonment_date"})

        if express:
            code = 605 if matter.publication_date else 601
        elif reason in ("incomplete_response",):
            code = 600
        elif reason in ("no_statement_of_use", "defective_statement_of_use"):
            code = 606
        else:
            code = 602

        cancelled = []
        for deadline in self.config.deadlines.values():
            if deadline.matter_id == matter.matter_id and deadline.status not in ("met", "waived"):
                deadline.status = "waived"
                cancelled.append(deadline.deadline_id)
        cancelled.sort()

        matter.abandonment_date = abandonment_date
        matter.abandonment_reason = reason
        self._apply_status(matter, code)
        matter.status_date = abandonment_date
        self._event(matter.matter_id, abandonment_date, "ABN",
                    "Application abandoned (%s)" % reason.replace("_", " "), "uspto", "TSDR", "APP", 1)

        revival_due = _add_days(abandonment_date, self._profile().policy_windows.get("revival_window_days", 60))
        deadline = self._deadline(
            matter.matter_id, "petition_to_revive", "Petition to revive the abandoned application",
            "37 CFR 2.66", abandonment_date, revival_due, matter.matter_id,
        )
        return {
            "matter_id": matter.matter_id,
            "abandonment_date": abandonment_date,
            "abandonment_reason": reason,
            "matter_status": {
                "status_code": matter.status_code,
                "status_description": matter.status_description,
                "tm5_status_descriptor": matter.tm5_status_descriptor,
                "live_dead": matter.live_dead,
                "current_location": matter.current_location,
            },
            "deadlines_cancelled": cancelled,
            "deadlines_created": [{
                "category": deadline.category,
                "basis_date": deadline.basis_date,
                "due_date": deadline.due_date,
                "regulation": deadline.regulation,
            }],
        }

    @tool
    def file_petition_to_revive(self, matter_id: Optional[str] = None, filed_date: Optional[str] = None,
                                grounds: Optional[str] = None,
                                fee_amount_usd: Optional[int] = None) -> dict:
        """File the petition to revive within the 60-day window and reinstate the interrupted deadline.

        Args:
            matter_id: Owning matter.
            filed_date: Petition filing date; defaults to the practice date.
            grounds: Grounds for revival.
            fee_amount_usd: Petition fee paid.

        Returns:
            Dictionary describing the revival and the reinstated deadline.
        """
        matter = self._matter(matter_id) if matter_id else None
        if matter is None:
            return _error(404, "MATTER_NOT_FOUND", "No matter with id %s." % matter_id,
                          details={"matter_id": matter_id})
        if matter.live_dead != "DEAD" or not matter.abandonment_date:
            return _error(409, "MATTER_NOT_ABANDONED",
                          "Matter %s is not abandoned and cannot be revived." % matter.matter_id,
                          regulation="37 CFR 2.66",
                          details={"matter_id": matter.matter_id, "status_code": matter.status_code})
        if filed_date is None:
            filed_date = self._today_str()
        if _parse_date(filed_date) is None:
            return _error(422, "INVALID_REQUEST", "filed_date must be an ISO-8601 date.",
                          details={"field": "filed_date"})
        if fee_amount_usd is not None and (not isinstance(fee_amount_usd, int) or fee_amount_usd < 0):
            return _error(422, "INVALID_REQUEST", "fee_amount_usd must be a non-negative integer.",
                          details={"field": "fee_amount_usd"})
        revival_due = _add_days(matter.abandonment_date,
                                self._profile().policy_windows.get("revival_window_days", 60))
        if _parse_date(filed_date) > _parse_date(revival_due):
            return _error(409, "REVIVAL_WINDOW_EXPIRED",
                          "The petition to revive was filed %s, more than two months after abandonment on %s; "
                          "it will be denied as untimely." % (filed_date, matter.abandonment_date),
                          regulation="USPTO §1(a) timeline step 4b; 37 CFR 2.66",
                          details={"matter_id": matter.matter_id,
                                   "abandonment_date": matter.abandonment_date,
                                   "revival_due_date": revival_due,
                                   "filed_date": filed_date})

        self._apply_status(matter, 616)
        matter.status_date = filed_date
        fee = self._fee("petition_to_revive") if fee_amount_usd is None else fee_amount_usd
        filing = self._record_filing(
            matter.matter_id, "petition_to_revive", "teas_standard", filed_date,
            max(1, matter.class_count), fee, "PET", "APP", "TEAS", pages=1,
        )
        self._event(matter.matter_id, filed_date, "PET",
                    "Petition to revive filed (%s)" % (grounds or "unintentional delay"),
                    "firm", "TEAS", "APP", 1)

        reinstated = None
        waived = [d for d in self.config.deadlines.values()
                  if d.matter_id == matter.matter_id and d.status == "waived"]
        if waived:
            target = sorted(waived, key=lambda d: (d.due_date, d.deadline_id))[0]
            target.status = "upcoming"
            reinstated = self._view_deadline(target)
        for deadline in self.config.deadlines.values():
            if deadline.matter_id == matter.matter_id and deadline.category == "petition_to_revive" \
                    and deadline.status not in ("met", "waived"):
                deadline.status = "met"
                break
        return {
            "matter_id": matter.matter_id,
            "filed_date": filed_date,
            "grounds": grounds,
            "fee_amount_usd": fee,
            "filing_id": filing.filing_id,
            "matter_status": {
                "status_code": matter.status_code,
                "status_description": matter.status_description,
                "tm5_status_descriptor": matter.tm5_status_descriptor,
                "live_dead": matter.live_dead,
            },
            "reinstated_deadline": reinstated,
        }

    @tool
    def record_assignment(self, matter_id: Optional[str] = None, conveyance_type: Optional[str] = None,
                          execution_date: Optional[str] = None, assignors: Optional[List[dict]] = None,
                          assignees: Optional[List[dict]] = None,
                          property_numbers: Optional[List[str]] = None,
                          domestic_representative: Optional[str] = None) -> dict:
        """Record a conveyance, allocate a reel/frame and update the owner of record.

        Args:
            matter_id: Conveyed matter.
            conveyance_type: One of conveyance_types.
            execution_date: Execution date of the conveyance; defaults to the practice date.
            assignors: List of {name, execution_date}; must include the current owner of record.
            assignees: List of {name}.
            property_numbers: Serial/registration numbers conveyed.
            domestic_representative: Domestic representative name.

        Returns:
            Dictionary describing the recorded assignment and the new owner of record.
        """
        matter = self._matter(matter_id) if matter_id else None
        if matter is None:
            return _error(404, "MATTER_NOT_FOUND", "No matter with id %s." % matter_id,
                          details={"matter_id": matter_id})
        if conveyance_type not in CONVEYANCE_TYPES:
            return _error(422, "UNKNOWN_CONVEYANCE_TYPE", "Unknown conveyance type %r." % conveyance_type,
                          details={"conveyance_type": conveyance_type})
        if execution_date is None:
            execution_date = self._today_str()
        if _parse_date(execution_date) is None:
            return _error(422, "INVALID_REQUEST", "execution_date must be an ISO-8601 date.",
                          details={"field": "execution_date"})
        if _parse_date(execution_date) > self._today():
            return _error(422, "EXECUTION_AFTER_RECORDING",
                          "The conveyance was executed %s, after the recording date %s."
                          % (execution_date, self._today_str()),
                          regulation="15 U.S.C. §1060",
                          details={"matter_id": matter.matter_id, "execution_date": execution_date,
                                   "recorded_date": self._today_str()})
        if not isinstance(assignors, list) or not assignors:
            return _error(422, "INVALID_REQUEST", "assignors must be a non-empty list.",
                          details={"field": "assignors"})
        if not isinstance(assignees, list) or not assignees:
            return _error(422, "INVALID_REQUEST", "assignees must be a non-empty list.",
                          details={"field": "assignees"})
        clean_assignors = []
        for raw in assignors:
            if not isinstance(raw, dict) or not raw.get("name"):
                return _error(422, "INVALID_REQUEST", "Each assignor must be an object with a name.",
                              details={"assignor": raw})
            if raw.get("execution_date") is not None and _parse_date(raw.get("execution_date")) is None:
                return _error(422, "INVALID_REQUEST", "assignor execution_date must be an ISO-8601 date.",
                              details={"assignor": raw})
            clean_assignors.append({"name": str(raw.get("name")),
                                    "execution_date": raw.get("execution_date")})
        clean_assignees = []
        for raw in assignees:
            if not isinstance(raw, dict) or not raw.get("name"):
                return _error(422, "INVALID_REQUEST", "Each assignee must be an object with a name.",
                              details={"assignee": raw})
            clean_assignees.append(str(raw.get("name")))

        owners = [o.name for o in matter.applicants_owners if o.name]
        if owners:
            current = owners[0]
            if not any(a["name"] == current for a in clean_assignors):
                return _error(422, "ASSIGNOR_NOT_CURRENT_OWNER",
                              "Assignor %s is not the current owner of record for %s."
                              % (clean_assignors[0]["name"], matter.matter_id),
                              regulation="15 U.S.C. §1060",
                              details={"matter_id": matter.matter_id, "current_owner": current,
                                       "assignor": clean_assignors[0]["name"]})

        encumbered = False
        for row in sorted(self.config.assignments.values(), key=lambda a: (a.recorded_date or "", a.assignment_id)):
            if row.matter_id != matter.matter_id or row.status != "recorded":
                continue
            if row.conveyance_type == "SECURITY AGREEMENT":
                encumbered = True
            elif row.conveyance_type == "RELEASE OF SECURITY INTEREST":
                encumbered = False
        if encumbered and conveyance_type != "RELEASE OF SECURITY INTEREST":
            return _error(409, "SECURITY_INTEREST_REQUIRES_RELEASE",
                          "Matter %s is encumbered by a recorded security agreement; record a release first."
                          % matter.matter_id,
                          regulation="15 U.S.C. §1060",
                          details={"matter_id": matter.matter_id, "conveyance_type": conveyance_type})

        seq = self.config.next_assignment_seq
        assignment_id = self._next("next_assignment_seq", "ASG-", 4)
        reel_frame = "%05d/%04d" % (12000 + seq, 600 + seq)
        numbers = [str(n) for n in (property_numbers or [])] or [matter.serial_number] + (
            [matter.registration_number] if matter.registration_number else [])
        record = AssignmentRecord(
            assignment_id=assignment_id, matter_id=matter.matter_id, reel_frame=reel_frame,
            conveyance_type=conveyance_type, execution_date=execution_date,
            recorded_date=self._today_str(),
            assignors=[AssignmentParty(name=a["name"], execution_date=a["execution_date"])
                       for a in clean_assignors],
            assignees=[AssignmentParty(name=n) for n in clean_assignees],
            property_numbers=numbers, domestic_representative=domestic_representative,
            status="recorded", recorded_by=self._profile().attorney_of_record.name,
        )
        self.config.assignments[assignment_id] = record

        template = matter.applicants_owners[0] if matter.applicants_owners else Owner()
        matter.applicants_owners = [
            Owner(party_type="Owner", name=name, entity_type=template.entity_type,
                  address=template.address, domicile_country=template.domicile_country)
            for name in clean_assignees
        ]
        self._touch(matter)
        self._event(matter.matter_id, self._today_str(), "ASG",
                    "%s recorded on reel/frame %s" % (conveyance_type, reel_frame),
                    "third_party", "TSDR", "ASG", 1)
        owner = matter.applicants_owners[0]
        return {
            "assignment_id": assignment_id,
            "matter_id": matter.matter_id,
            "reel_frame": reel_frame,
            "conveyance_type": conveyance_type,
            "execution_date": execution_date,
            "recorded_date": record.recorded_date,
            "assignors": [p.model_dump() for p in record.assignors],
            "assignees": [p.model_dump() for p in record.assignees],
            "property_numbers": numbers,
            "domestic_representative": domestic_representative,
            "status": record.status,
            "matter_owner": {
                "party_type": owner.party_type,
                "party_name": owner.name,
                "entity_type": owner.entity_type,
                "domicile_country": owner.domicile_country,
            },
        }

    # ==================================================================
    # verification
    # ==================================================================
    @tool
    def get_registry_record(self, matter_id: Optional[str] = None) -> dict:
        """Return the released register record for a matter plus field-sync warnings.

        Args:
            matter_id: Owning matter.

        Returns:
            Dictionary with the TSDR TradeMarkAppln projection, field_sync_warnings and
            record_verification_date.
        """
        matter = self._matter(matter_id) if matter_id else None
        if matter is None:
            return _error(404, "MATTER_NOT_FOUND", "No matter with id %s." % matter_id,
                          details={"matter_id": matter_id})
        if not self._released(matter.matter_id):
            return _error(409, "RECORD_NOT_RELEASED",
                          "Matter %s has no register transaction yet." % matter.matter_id,
                          details={"matter_id": matter.matter_id})

        application_types = {
            "teas_plus": "TEAS Plus", "teas_standard": "TEAS Standard",
            "teas_international": "TEAS International", "madrid_mm": "Madrid MM",
            "ttab_estta": "ESTTA", "paper": "Paper",
        }
        application_type = "TEAS Plus"
        for filing in sorted(self.config.filings.values(), key=lambda f: f.filing_id):
            if filing.matter_id == matter.matter_id and filing.filing_type == "application":
                application_type = application_types.get(filing.submission_method, "TEAS Plus")
                break

        history = []
        for event in sorted(self.config.events.values(), key=lambda e: (e.event_date, e.event_id)):
            if event.matter_id != matter.matter_id:
                continue
            history.append({
                "MailRoomDate": event.event_date,
                "DocumentTypeCode": event.document_type_code,
                "DocumentTypeDescriptionText": event.description,
            })

        record = {
            "ApplicationNumber": matter.serial_number,
            "ApplicationDate": matter.filing_date,
            "ApplicationType": application_type,
            "RegistrationNumber": matter.registration_number,
            "RegistrationDate": matter.registration_date,
            "MarkVerbalElementText": matter.mark_text,
            "MarkDrawingCode": matter.mark_drawing_code,
            "MarkCurrentStatusCode": matter.status_code,
            "MarkCurrentStatusExternalDescriptionText": matter.status_description,
            "MarkCurrentStatusDate": matter.status_date,
            "GoodsAndServices": [
                {"InternationalClass": c.class_number, "GoodsAndServicesText": c.goods_services_text,
                 "Basis": c.basis}
                for c in self._classes(matter.matter_id, active_only=True)
            ],
            "Owners": [
                {"PartyType": o.party_type, "PartyName": o.name, "EntityType": o.entity_type,
                 "DomicileCountry": o.domicile_country}
                for o in matter.applicants_owners
            ],
            "ProsecutionHistoryEntry": history,
        }
        return {
            "matter_id": matter.matter_id,
            "record_verification_date": self._today_str(),
            "TradeMarkAppln": record,
            "field_sync_warnings": self._field_sync_warnings(matter.matter_id),
        }

    @tool
    def check_docket_compliance(self, matter_id: Optional[str] = None, horizon_days: int = 30) -> dict:
        """Audit one matter or the portfolio for procedural violations and near-due warnings.

        Args:
            matter_id: Restrict to one matter; omit for the portfolio.
            horizon_days: Window for due-soon warnings.

        Returns:
            Dictionary with as_of, scope, violations and warnings.
        """
        scope_matter = None
        if self._opt(matter_id) is not None:
            scope_matter = self._matter(matter_id)
            if scope_matter is None:
                return _error(404, "MATTER_NOT_FOUND", "No matter with id %s." % matter_id,
                              details={"matter_id": matter_id})
        today = self._today()
        matters = [scope_matter] if scope_matter is not None else \
            sorted(self.config.matters.values(), key=lambda m: m.matter_id)

        violations = []
        warnings = []

        for matter in matters:
            mid = matter.matter_id
            live = self._live_proceeding(mid)
            for deadline in self._open_deadline_views(mid):
                due = _parse_date(deadline.due_date)
                days = (due - today).days
                ref = deadline.entity_ref or mid
                if deadline.category == "registration" and live is not None:
                    continue
                if days < 0:
                    if deadline.category == "office_action_response":
                        violations.append({
                            "code": "OFFICE_ACTION_RESPONSE_OVERDUE",
                            "message": "The response period for office action %s closed %s with no response "
                                       "entered." % (ref, deadline.due_date),
                            "regulation": "37 CFR 2.62", "entity_ref": ref,
                        })
                    elif deadline.category == "sou":
                        violations.append({
                            "code": "SOU_DEADLINE_PASSED",
                            "message": "The Statement-of-Use deadline %s for %s passed with no statement of use "
                                       "or extension." % (deadline.due_date, mid),
                            "regulation": "15 U.S.C. §1051(d)", "entity_ref": mid,
                        })
                    elif deadline.category in ("section_8", "section_8_and_9", "section_9"):
                        grace = deadline.grace_end_date
                        if grace and _parse_date(grace) < today:
                            violations.append({
                                "code": "MAINTENANCE_GRACE_PERIOD_EXPIRED",
                                "message": "The %s obligation for %s passed its grace period on %s."
                                           % (deadline.category, mid, grace),
                                "regulation": deadline.regulation, "entity_ref": mid,
                            })
                        else:
                            warnings.append({
                                "code": "MAINTENANCE_GRACE_PERIOD_OPEN",
                                "message": "The %s obligation for %s is past due and in its grace period "
                                           "ending %s." % (deadline.category, mid, grace or deadline.due_date),
                                "regulation": deadline.regulation, "entity_ref": mid,
                            })
                    elif deadline.category == "madrid_response":
                        violations.append({
                            "code": "MADRID_RESPONSE_PERIOD_EXPIRED",
                            "message": "The three-month holder response window for %s closed %s."
                                       % (mid, deadline.due_date),
                            "regulation": "TMEP 1904.03(a)", "entity_ref": ref,
                        })
                    elif deadline.category == "opposition_answer":
                        violations.append({
                            "code": "OPPOSITION_ANSWER_OVERDUE",
                            "message": "The answer deadline %s for %s passed with no answer filed."
                                       % (deadline.due_date, ref),
                            "regulation": "37 CFR 2.106(b)", "entity_ref": ref,
                        })
                    elif deadline.category == "petition_to_revive":
                        violations.append({
                            "code": "REVIVAL_WINDOW_EXPIRED",
                            "message": "The petition-to-revive window for %s closed %s." % (mid, deadline.due_date),
                            "regulation": "37 CFR 2.66", "entity_ref": mid,
                        })
                    else:
                        warnings.append({
                            "code": deadline.category.upper() + "_OVERDUE",
                            "message": "The %s obligation for %s is past due (%s)."
                                       % (deadline.category, mid, deadline.due_date),
                            "regulation": deadline.regulation, "entity_ref": ref,
                        })
                elif days <= horizon_days:
                    warnings.append({
                        "code": deadline.category.upper() + "_DUE_SOON",
                        "message": "The %s obligation for %s is due %s." % (deadline.category, mid,
                                                                            deadline.due_date),
                        "regulation": deadline.regulation, "entity_ref": ref,
                    })

            for action in sorted(self.config.office_actions.values(), key=lambda a: a.office_action_id):
                if action.matter_id != mid or action.status != "awaiting_response":
                    continue
                effective = action.extended_due_date or action.response_due_date
                if action.action_type == "final" and _parse_date(effective) < today:
                    violations.append({
                        "code": "FINAL_OFFICE_ACTION_UNRESPONDED",
                        "message": "Final office action %s issued %s has no response or notice of appeal; "
                                   "the response period closed %s."
                                   % (action.office_action_id, action.issue_date, effective),
                        "regulation": "37 CFR 2.62; 37 CFR 2.141", "entity_ref": action.office_action_id,
                    })

            if matter.registration_number:
                for filing in sorted(self.config.filings.values(), key=lambda f: f.filing_id):
                    if filing.matter_id != mid:
                        continue
                    if filing.filing_type in ("section_8", "section_8_and_9") and not filing.document_ids \
                            and "excusable_nonuse" not in filing.irregularities:
                        violations.append({
                            "code": "SECTION_8_MISSING_SPECIMEN",
                            "message": "Section %s filing %s has no specimen on file."
                                       % (filing.filing_type.replace("section_", ""), filing.filing_id),
                            "regulation": "15 U.S.C. §1058", "entity_ref": filing.filing_id,
                        })
                    if filing.filing_type == "section_7" and filing.fee_amount_usd <= 0:
                        violations.append({
                            "code": "S7_DELETION_FEE_UNPAID",
                            "message": "Goods deleted by section 7 request %s have an unpaid per-class deletion "
                                       "fee." % filing.filing_id,
                            "regulation": "TMEP 1609; USPTO fee schedule 7012",
                            "entity_ref": filing.filing_id,
                        })

            for klass in self._classes(mid):
                if klass.status == "deleted" and klass.specimen_count > 0:
                    violations.append({
                        "code": "USE_CLAIM_ON_DELETED_GOODS",
                        "message": "Class %s of %s is deleted but still claims use with %d specimen(s) on file."
                                   % (klass.class_number, mid, klass.specimen_count),
                        "regulation": "TMEP 1609", "entity_ref": klass.mark_class_id,
                    })

            if self._released(mid):
                for warning in self._field_sync_warnings(mid):
                    warnings.append({
                        "code": "RECORD_NOT_SYNCED",
                        "message": warning["message"],
                        "regulation": warning["regulation"],
                        "entity_ref": mid,
                    })

        return {
            "as_of": self._today_str(),
            "scope": {"matter_id": None if scope_matter is None else scope_matter.matter_id},
            "violations": violations,
            "warnings": warnings,
        }


TOOL_CLASS = TrademarkProsecutionDesk
