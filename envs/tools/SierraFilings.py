"""SierraFilings — California SOS bizfile Online business-formation environment.

Reproduces the California Secretary of State bizfile Online portal: account
creation, Business Search, preliminary name-availability checks, the $70 LLC-1
Articles of Organization filing (which creates the searchable registry
EntityRecord and the initial $20 LLC-12 Statement of Information obligation),
$10 name reservations, and the IRS EIN (Form SS-4) application, with
time-driven events such as reservation expiry and SOS Suspension for missing
Statements of Information.
"""
import hashlib
import re
from datetime import date, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Reference data
# ---------------------------------------------------------------------------

PURPOSE_STATEMENT = (
    "The purpose of the limited liability company is to engage in any lawful "
    "act or activity for which a limited liability company may be organized "
    "under the California Revised Uniform Limited Liability Company Act."
)

_LLC_IDENTIFIERS = [
    "LLC",
    "L.L.C.",
    "LIMITED LIABILITY COMPANY",
    "LIMITED LIABILITY CO",
    "LTD LIABILITY COMPANY",
    "LTD LIABILITY CO",
]

_RESTRICTED_PATTERNS = [
    "bank",
    "trust",
    "trustee",
    "incorporated",
    "inc",
    "corporation",
    "corp",
    "insurer",
    "insurance company",
    "insurance",
]

_LLC_TYPES = {"Limited Liability Company", "Foreign LLC", "Reserved name"}

_MANAGEMENT_OPTIONS = {"ONE_MANAGER", "MORE_THAN_ONE_MANAGER", "ALL_MEMBERS"}

_EIN_ENTITY_TYPES = {
    "OTHER_DISREGARDED_ENTITY",
    "PARTNERSHIP",
    "CORPORATION_1120",
    "CORPORATION_1120S",
    "SOLE_PROPRIETOR_SSN",
    "PERSONAL_SERVICE_CORPORATION",
    "OTHER_NONPROFIT_ORGANIZATION",
    "ESTATE",
    "TRUST",
    "PLAN_ADMINISTRATOR",
    "CHURCH_OR_CHURCH_CONTROLLED_ORGANIZATION",
    "REMIC",
    "STATE_LOCAL_GOVERNMENT",
    "FEDERAL_GOVERNMENT",
    "FARMERS_COOPERATIVE",
    "INDIAN_TRIBAL_GOVERNMENTS_ENTERPRISES",
    "OTHER_SPECIFY",
}

_EIN_ENTITY_TYPE_DISPLAY = {
    "OTHER_DISREGARDED_ENTITY": "OTHER (Disregarded entity)",
    "PARTNERSHIP": "Partnership",
    "CORPORATION_1120": "Corporation (enter form number to be filed)",
    "CORPORATION_1120S": "Corporation (enter form number to be filed)",
    "SOLE_PROPRIETOR_SSN": "Sole proprietor (SSN)",
    "PERSONAL_SERVICE_CORPORATION": "Personal service corporation",
    "OTHER_NONPROFIT_ORGANIZATION": "Other nonprofit organization (specify)",
    "ESTATE": "Estate (SSN of decedent)",
    "TRUST": "Trust (TIN of grantor)",
    "PLAN_ADMINISTRATOR": "Plan administrator (TIN)",
    "CHURCH_OR_CHURCH_CONTROLLED_ORGANIZATION": "Church or church-controlled organization",
    "REMIC": "REMIC",
    "STATE_LOCAL_GOVERNMENT": "State/local government",
    "FEDERAL_GOVERNMENT": "Federal government",
    "FARMERS_COOPERATIVE": "Farmers' cooperative",
    "INDIAN_TRIBAL_GOVERNMENTS_ENTERPRISES": "Indian tribal governments/enterprises",
    "OTHER_SPECIFY": "Other (specify)",
}

_EIN_REASONS = {
    "STARTED_NEW_BUSINESS",
    "HIRED_EMPLOYEES",
    "BANKING_PURPOSE",
    "CHANGED_TYPE_OF_ORGANIZATION",
    "PURCHASED_GOING_BUSINESS",
    "CREATED_A_TRUST",
    "CREATED_A_PENSION_PLAN",
    "COMPLIANCE_WITH_IRS_WITHHOLDING_REGULATIONS",
    "OTHER_SPECIFY",
}

_PRINCIPAL_ACTIVITIES = {
    "Construction",
    "Real estate",
    "Rental & leasing",
    "Manufacturing",
    "Transportation & warehousing",
    "Finance & insurance",
    "Health care & social assistance",
    "Accommodation & food service",
    "Wholesale—agent/broker",
    "Wholesale—other",
    "Retail",
    "Other (specify)",
}

_ENTITY_INDICATORS = [
    "LLC",
    "L.L.C.",
    "LIMITED LIABILITY",
    "INC",
    "INCORPORATED",
    "CORPORATION",
    "CORP",
    "COMPANY",
    "PARTNERSHIP",
    "LLP",
    "TRUST",
]

_SEARCH_NOTE = (
    "Search is capped at 150 entities (BE Public Search API). "
    "The Business Search is only a preliminary search and is not intended to "
    "serve as a formal name availability search."
)

_DISCLAIMER = (
    "This Business Search is only a preliminary search and is NOT a formal "
    "name availability search. Names are fully reviewed for compliance "
    "(distinguishable in the records; not likely to mislead the public) at the "
    "time the Articles of Organization are submitted for filing."
)

_RESERVATION_NOTE = (
    "A name can be reserved for 60 days; the reservation can be renewed to the "
    "same party but NOT for consecutive 60-day periods (at least 1 day between)."
)


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------


class Account(BaseModel):
    """A bizfile Online portal account."""

    account_id: str = Field(..., description="Portal account identifier (prefix 'acc_'); immutable.")
    email: str = Field(..., description="Login identifier; unique and a valid email format.")
    password: str = Field(..., description="Credential stored hashed; 8-128 characters.")
    first_name: str = Field(..., description="Submitter's given name; 1-50 characters.")
    last_name: str = Field(..., description="Submitter's surname; 1-50 characters.")
    phone: str = Field(..., description="Contact phone; exactly 10 digits.")
    created_at: str = Field(..., description="Account creation timestamp; ISO 8601; immutable.")


class FilingHistoryEntry(BaseModel):
    """One row in an entity's filing history."""

    filing_type: str = Field(..., description="Filing type label, e.g. ARTICLES OF ORGANIZATION.")
    file_date: str = Field(..., description="ISO date the filing was recorded.")


class StatementInfoEntry(BaseModel):
    """One filed Statement of Information document."""

    doc_type: str = Field(..., description="SOI document type, e.g. SI-COMPLETE.")
    file_date: str = Field(..., description="ISO date the SOI was filed.")


class EntityRecord(BaseModel):
    """An abstract of a business entity of record with the California SOS."""

    entity_number: str = Field(..., description="Identification number assigned at registration.")
    entity_name: str = Field(..., description="Registered legal name in uppercase; 1-200 characters.")
    entity_type: str = Field(..., description="Kind of entity, e.g. Limited Liability Company.")
    status: str = Field(..., description="Current status from the SOS picklist.")
    registration_date: str = Field(..., description="ISO date the entity registered in California.")
    jurisdiction: str = Field(default="California", description="State/country of organization.")
    agent_for_service_of_process: Optional[str] = Field(default=None, description="Individual or corporate agent name.")
    agent_address: Optional[str] = Field(default=None, description="Agent's physical California street address.")
    entity_address: str = Field(..., description="Executive office street address.")
    entity_mailing_address: Optional[str] = Field(default=None, description="Mailing address if different.")
    llc_management: Optional[str] = Field(default=None, description="LLC management structure; null for non-LLC.")
    filing_history: List[FilingHistoryEntry] = Field(default_factory=list, description="Timeline of filings.")
    statements_of_information: List[StatementInfoEntry] = Field(default_factory=list, description="Filed SOI documents.")
    is_payment_honored: bool = Field(default=True, description="Whether the registration payment was honored.")


class NameReservation(BaseModel):
    """A 60-day LLC name reservation ($10)."""

    reservation_id: str = Field(..., description="Reservation identifier (prefix 'res_').")
    account_id: Optional[str] = Field(default=None, description="Applicant's Account identifier.")
    applicant_name: str = Field(..., description="Name of the applicant or party for whose benefit the name is reserved.")
    proposed_names: List[str] = Field(default_factory=list, description="One to three proposed names in preference order.")
    granted_name: Optional[str] = Field(default=None, description="The single name granted by the SOS.")
    status: str = Field(default="ACTIVE", description="Lifecycle: ACTIVE, EXPIRED, or CANCELED.")
    reservation_date: str = Field(..., description="Filing date; ISO date.")
    expires_on: str = Field(..., description="reservation_date + 60 days.")
    renewal_blocked_until: str = Field(..., description="Earliest renewal date: reservation_date + 61 days.")
    fee_paid: float = Field(default=10.0, ge=0, description="Reservation fee; always 10.00.")


class LLC1Filing(BaseModel):
    """A Form LLC-1 Articles of Organization filing."""

    filing_id: str = Field(..., description="Filing identifier (prefix 'fil_').")
    account_id: str = Field(..., description="Submitter's Account identifier.")
    form_code: str = Field(default="LLC-1", description="Form type.")
    status: str = Field(default="DRAFT", description="Filing lifecycle status.")
    submitter_first_name: Optional[str] = Field(default=None, description="Submitter given name.")
    submitter_last_name: Optional[str] = Field(default=None, description="Submitter surname.")
    submitter_phone: Optional[str] = Field(default=None, description="Submitter phone.")
    submitter_email: Optional[str] = Field(default=None, description="Submitter email.")
    entity_name: Optional[str] = Field(default=None, description="Proposed LLC name (uppercase).")
    principal_street_address: Optional[str] = Field(default=None, description="Principal office street address; no P.O. Box.")
    principal_city: Optional[str] = Field(default=None, description="Principal office city.")
    principal_state: Optional[str] = Field(default=None, description="Principal office state; CA.")
    principal_zip: Optional[str] = Field(default=None, description="Principal office ZIP.")
    mailing_street_address: Optional[str] = Field(default=None, description="Mailing street address; optional.")
    mailing_city: Optional[str] = Field(default=None, description="Mailing city; optional.")
    mailing_state: Optional[str] = Field(default=None, description="Mailing state; optional.")
    mailing_zip: Optional[str] = Field(default=None, description="Mailing ZIP; optional.")
    agent_type: Optional[str] = Field(default=None, description="INDIVIDUAL or CORPORATION.")
    agent_first_name: Optional[str] = Field(default=None, description="Individual agent first name.")
    agent_middle_name: Optional[str] = Field(default=None, description="Individual agent middle name.")
    agent_last_name: Optional[str] = Field(default=None, description="Individual agent last name.")
    agent_suffix: Optional[str] = Field(default=None, description="Individual agent name suffix.")
    agent_street_address: Optional[str] = Field(default=None, description="Individual agent CA street address.")
    agent_city: Optional[str] = Field(default=None, description="Agent city.")
    agent_state: Optional[str] = Field(default=None, description="Agent state; CA.")
    agent_zip: Optional[str] = Field(default=None, description="Agent ZIP.")
    agent_corporate_name: Optional[str] = Field(default=None, description="Registered corporate agent name.")
    management: Optional[str] = Field(default=None, description="ONE_MANAGER, MORE_THAN_ONE_MANAGER, or ALL_MEMBERS.")
    purpose_statement: str = Field(default=PURPOSE_STATEMENT, description="Fixed statutory purpose text.")
    organizer_signature: bool = Field(default=False, description="Signature affirmation required to file.")
    fee_due: float = Field(default=70.0, ge=0, description="Filing fee plus optional certified copy fee.")
    certified_copy_requested: bool = Field(default=False, description="Optional +$5.00 certified copy.")
    online_expedite_requested: bool = Field(default=False, description="Optional online expedite service.")
    payment_method: Optional[str] = Field(default=None, description="CARD or ACH.")
    payment_honored: bool = Field(default=True, description="Whether the payment was honored by the financial institution.")
    rejection_reason: Optional[str] = Field(default=None, description="Set when REJECTED.")
    file_date: Optional[str] = Field(default=None, description="File/effective date of the Articles; nullable.")
    created_at: str = Field(..., description="Creation timestamp; ISO 8601.")


class MemberManager(BaseModel):
    """A manager or member listed on a Statement of Information."""

    name: str = Field(..., description="Manager or member name.")
    address: str = Field(..., description="Manager or member address.")


class StatementOfInformation(BaseModel):
    """A Form LLC-12 Statement of Information obligation or filing."""

    si_id: str = Field(..., description="SOI identifier (prefix 'si_').")
    entity_number: str = Field(..., description="The entity this SOI obligation belongs to.")
    filing_type: str = Field(..., description="INITIAL, PERIODIC, or AMENDMENT.")
    status: str = Field(default="DUE", description="Deadline tracking: DUE, ON_TIME, OVERDUE, or FILED.")
    due_date: str = Field(..., description="ISO due date.")
    fee_due: float = Field(default=20.0, ge=0, description="Filing fee; always 20.00.")
    members_managers: List[MemberManager] = Field(default_factory=list, description="Managers or members with addresses.")
    type_of_business: Optional[str] = Field(default=None, description="Short description of the business.")
    email_notification_preference: Optional[str] = Field(default=None, description="EMAIL or USPS.")
    labor_judgment: Optional[bool] = Field(default=None, description="Whether there are outstanding labor judgments.")
    filed_date: Optional[str] = Field(default=None, description="ISO date set when FILED; nullable.")


class ConfirmationNotice(BaseModel):
    """A CP 575-style EIN assignment notice."""

    title: str = Field(..., description="Notice title.")
    ein: str = Field(..., description="Assigned EIN.")
    legal_name: str = Field(..., description="Legal name on the notice.")
    responsible_party: str = Field(..., description="Responsible party display.")
    address: str = Field(..., description="Principal address.")
    note: str = Field(..., description="Notice text.")


class EinApplication(BaseModel):
    """An IRS Form SS-4 online EIN application."""

    ein_application_id: str = Field(..., description="Application identifier (prefix 'ein_').")
    entity_number: str = Field(..., description="The formed entity for which the EIN is requested.")
    legal_name: str = Field(..., description="Line 1 legal name; locked to the registered name.")
    trade_name: Optional[str] = Field(default=None, description="DBA if different; optional.")
    responsible_party_name: str = Field(..., description="The individual who owns/controls the entity.")
    responsible_party_tin: str = Field(..., description="Responsible party's SSN or ITIN.")
    llc_member_count: int = Field(default=1, ge=1, description="Number of LLC members.")
    llc_organized_in_us: bool = Field(default=True, description="Whether the LLC is organized in the U.S.")
    entity_type: str = Field(..., description="Line 9a entity type.")
    reason_for_applying: str = Field(..., description="Line 10 reason.")
    business_type: Optional[str] = Field(default=None, description="Type of business being started.")
    date_business_started: str = Field(..., description="Must equal the entity's registration date.")
    closing_month: str = Field(default="December", description="Closing month of the accounting year.")
    employees_agricultural: int = Field(default=0, ge=0, description="Agricultural employees expected.")
    employees_household: int = Field(default=0, ge=0, description="Household employees expected.")
    employees_other: int = Field(default=0, ge=0, description="Other employees expected.")
    first_wages_date: str = Field(default="N/A", description="Date first wages paid; N/A if no employees.")
    principal_activity: str = Field(..., description="Line 16 picklist choice.")
    principal_line_description: str = Field(..., description="Line 17 description of services/products.")
    previously_assigned_ein: bool = Field(default=False, description="Whether the entity has ever received an EIN.")
    status: str = Field(default="DRAFT", description="Application lifecycle: DRAFT, SUBMITTED, ASSIGNED, or REJECTED.")
    assigned_ein: Optional[str] = Field(default=None, description="9-digit EIN formatted XX-XXXXXXX; nullable.")
    confirmation_notice: Optional[ConfirmationNotice] = Field(default=None, description="CP 575-style notice; nullable.")
    session_active: bool = Field(default=True, description="Whether the online session is still active.")
    created_at: str = Field(..., description="Creation timestamp; ISO 8601.")


def _seed_entities() -> Dict[str, EntityRecord]:
    """Build the 15-entry seed registry used by the search index."""

    def ent(number, name, etype, status, reg_date, agent, agent_addr, addr, mgmt,
            hist=None, soi=None, honored=True, mailing=None):
        return EntityRecord(
            entity_number=number,
            entity_name=name,
            entity_type=etype,
            status=status,
            registration_date=reg_date,
            jurisdiction="California",
            agent_for_service_of_process=agent,
            agent_address=agent_addr,
            entity_address=addr,
            entity_mailing_address=mailing,
            llc_management=mgmt,
            filing_history=[FilingHistoryEntry(filing_type=t, file_date=d) for t, d in (hist or [])],
            statements_of_information=[StatementInfoEntry(doc_type=t, file_date=d) for t, d in (soi or [])],
            is_payment_honored=honored,
        )

    rows = [
        ent("201612345678", "SUMMIT CONSULTING LLC", "Limited Liability Company", "Active", "2016-03-14",
            "John R. Smith", "1200 Market Street, San Francisco, CA 94102", "1200 Market Street, San Francisco, CA 94102",
            "ALL_MEMBERS", [("ARTICLES OF ORGANIZATION", "2016-03-14")], [("SI-COMPLETE", "2016-03-14")]),
        ent("201812345678", "PACIFIC CREST CONSULTING, LLC", "Limited Liability Company", "Active", "2018-06-02",
            "Maria Lopez", "400 Broadway, San Diego, CA 92101", "400 Broadway, San Diego, CA 92101",
            "ALL_MEMBERS", [("ARTICLES OF ORGANIZATION", "2018-06-02")], [("SI-COMPLETE", "2018-06-02")]),
        ent("201912345678", "GOLDEN GATE CONSULTING GROUP LLC", "Limited Liability Company", "FTB Forfeited", "2019-11-21",
            "David Chen", "500 Montgomery St, San Francisco, CA 94111", "500 Montgomery St, San Francisco, CA 94111",
            "MULTIPLE_MANAGERS", [("ARTICLES OF ORGANIZATION", "2019-11-21")], []),
        ent("202012345678", "BAY AREA BUSINESS ADVISORS LLC", "Limited Liability Company", "SOS/FTB Suspended", "2020-02-10",
            "Sarah Kim", "900 Wilshire Blvd, Los Angeles, CA 90017", "900 Wilshire Blvd, Los Angeles, CA 90017",
            "ALL_MEMBERS", [("ARTICLES OF ORGANIZATION", "2020-02-10")], []),
        ent("202112345678", "REDWOOD STRATEGY LLC", "Limited Liability Company", "Dissolved", "2021-08-30",
            "James Brown", "1001 Broadway, Oakland, CA 94607", "1001 Broadway, Oakland, CA 94607",
            "ALL_MEMBERS", [("ARTICLES OF ORGANIZATION", "2021-08-30")], []),
        ent("202212345678", "COASTLINE CONSULTING LLC", "Limited Liability Company", "Active", "2022-01-19",
            "Emily Davis", "2200 State St, Santa Barbara, CA 93105", "2200 State St, Santa Barbara, CA 93105",
            "ALL_MEMBERS", [("ARTICLES OF ORGANIZATION", "2022-01-19")], [("SI-COMPLETE", "2022-01-19")]),
        ent("202312345678", "SIERRA ADVISORY GROUP LLC", "Limited Liability Company", "Active", "2023-05-08",
            "Robert Wilson", "300 Capitol Mall, Sacramento, CA 95814", "300 Capitol Mall, Sacramento, CA 95814",
            "ONE_MANAGER", [("ARTICLES OF ORGANIZATION", "2023-05-08")], [("SI-COMPLETE", "2023-05-08")]),
        ent("202412345678", "MISSION PEAK CONSULTING LLC", "Limited Liability Company", "Active", "2024-09-15",
            "Lisa Nguyen", "2001 Gateway Pl, San Jose, CA 95110", "2001 Gateway Pl, San Jose, CA 95110",
            "ALL_MEMBERS", [("ARTICLES OF ORGANIZATION", "2024-09-15")], [("SI-COMPLETE", "2024-09-15")]),
        ent("B12345678901", "BLUE SKY MANAGEMENT CONSULTING LLC", "Limited Liability Company", "Active", "2025-04-03",
            "Kevin Patel", "101 California St, San Francisco, CA 94111", "101 California St, San Francisco, CA 94111",
            "MULTIPLE_MANAGERS", [("ARTICLES OF ORGANIZATION", "2025-04-03")], [("SI-COMPLETE", "2025-04-03")]),
        ent("B12345678902", "INNOVATE CONSULTING SOLUTIONS LLC", "Limited Liability Company", "Active", "2025-12-11",
            "Angela Garcia", "601 S Figueroa St, Los Angeles, CA 90017", "601 S Figueroa St, Los Angeles, CA 90017",
            "ALL_MEMBERS", [("ARTICLES OF ORGANIZATION", "2025-12-11")], [("SI-COMPLETE", "2025-12-11")]),
        ent("201712345678", "LEGACY CONSULTING LLC", "Limited Liability Company", "SOS Canceled", "2017-07-25",
            "Michael Taylor", "700 Van Ness Ave, Fresno, CA 93721", "700 Van Ness Ave, Fresno, CA 93721",
            "ALL_MEMBERS", [("ARTICLES OF ORGANIZATION", "2017-07-25")], [], honored=False),
        ent("201512345678", "WEST COAST CONSULTING, LLC", "Limited Liability Company", "Suspended", "2015-10-05",
            "Jessica Martinez", "800 E Main St, Riverside, CA 92501", "800 E Main St, Riverside, CA 92501",
            "ALL_MEMBERS", [("ARTICLES OF ORGANIZATION", "2015-10-05")], []),
        ent("C1234567", "SUMMIT CONSULTING INC.", "Stock Corporation - CA", "Active", "2010-02-01",
            "CT Corporation System", "818 W Seventh St, Los Angeles, CA 90017", "818 W Seventh St, Los Angeles, CA 90017",
            None, [("ARTICLES OF INCORPORATION", "2010-02-01")], []),
        ent("RES-2026-0001", "NIMBUS CONSULTING LLC", "Reserved name", "Active", "2026-01-10",
            None, None, "N/A", None, [], []),
        ent("201414141414", "ACME CONSULTING LLC", "Foreign LLC", "Active", "2014-04-04",
            "William Moore", "1200 Main St, Irvine, CA 92614", "1200 Main St, Irvine, CA 92614",
            "ALL_MEMBERS", [("STATEMENT AND DESIGNATION BY FOREIGN CORPORATION", "2014-04-04")], []),
    ]
    return {r.entity_number: r for r in rows}


class SierraFilingsState(BaseModel):
    """Top-level scenario model holding the full SierraFilings state."""

    current_time: str = Field(default="2026-02-03T09:00:00Z", description="Current time; ISO 8601.")
    accounts: Dict[str, Account] = Field(default_factory=dict, description="Portal accounts keyed by account_id.")
    entities: Dict[str, EntityRecord] = Field(default_factory=_seed_entities, description="SOS registry keyed by entity_number.")
    reservations: Dict[str, NameReservation] = Field(default_factory=dict, description="Name reservations keyed by reservation_id.")
    filings: Dict[str, LLC1Filing] = Field(default_factory=dict, description="LLC-1 filings keyed by filing_id.")
    statements: Dict[str, StatementOfInformation] = Field(default_factory=dict, description="SOI obligations keyed by si_id.")
    ein_applications: Dict[str, EinApplication] = Field(default_factory=dict, description="EIN applications keyed by ein_application_id.")


DATABASE_SCHEMA = [
    Account,
    FilingHistoryEntry,
    StatementInfoEntry,
    EntityRecord,
    NameReservation,
    LLC1Filing,
    MemberManager,
    StatementOfInformation,
    ConfirmationNotice,
    EinApplication,
    SierraFilingsState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------


class SierraFilings:
    """SierraFilings — California SOS bizfile Online business-formation portal."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = SierraFilingsState(**config)

    # -- date / id helpers -------------------------------------------------

    def _today(self) -> str:
        """Current date part (ISO) of the environment clock."""
        return self.config.current_time[:10]

    def _time_part(self) -> str:
        """Time-of-day part of the environment clock."""
        if "T" in self.config.current_time:
            return self.config.current_time.split("T", 1)[1]
        return "00:00:00Z"

    def _add_days(self, iso_date: str, days: int) -> str:
        """Add a number of days to an ISO date and return the ISO date."""
        return (date.fromisoformat(iso_date) + timedelta(days=days)).isoformat()

    def _format_us_date(self, iso_date: str) -> str:
        """Format an ISO date as MM/DD/YYYY."""
        return date.fromisoformat(iso_date).strftime("%m/%d/%Y")

    def _next_id(self, attr: str, prefix: str, width: int = 4) -> str:
        """Deterministically allocate the next prefixed sequential id in a registry."""
        max_n = 0
        for key in sorted(getattr(self.config, attr)):
            if key.startswith(prefix):
                suffix = key[len(prefix):]
                if suffix.isdigit():
                    n = int(suffix)
                    if n > max_n:
                        max_n = n
        return f"{prefix}{max_n + 1:0{width}d}"

    def _next_entity_number(self) -> str:
        """Allocate the next 12-character 'B' entity number."""
        max_seq = 12345678902
        for num in sorted(self.config.entities):
            if num.startswith("B") and len(num) == 12 and num[1:].isdigit():
                seq = int(num[1:])
                if seq > max_seq:
                    max_seq = seq
        return "B" + f"{max_seq + 1:011d}"

    def _next_ein(self) -> str:
        """Allocate the next unique 9-digit EIN formatted XX-XXXXXXX."""
        max_n = 1234567
        for key in sorted(self.config.ein_applications):
            ein = self.config.ein_applications[key].assigned_ein
            if ein and "-" in ein:
                try:
                    n = int(ein.split("-")[1])
                    if n > max_n:
                        max_n = n
                except ValueError:
                    pass
        return f"26-{max_n + 1:07d}"

    # -- name helpers ------------------------------------------------------

    def _contains_llc_identifier(self, name: str) -> bool:
        """Whether an LLC name contains an acceptable LLC identifier."""
        upper = name.upper()
        for ident in _LLC_IDENTIFIERS:
            if ident in upper:
                return True
        return False

    def _restricted_words_found(self, upper_name: str) -> list:
        """List restricted words found in a name (deterministic order)."""
        found = []
        for word in _RESTRICTED_PATTERNS:
            if re.search(r"\b" + re.escape(word) + r"\b", upper_name, re.IGNORECASE):
                found.append(word.upper())
        return found

    def _canonical_name(self, name: str) -> str:
        """Normalize an entity name to a canonical distinguishability key."""
        s = name.upper()
        s = s.replace("&", " AND ")
        for designator in ["LIMITED LIABILITY COMPANY", "LIMITED LIABILITY CO",
                           "LTD LIABILITY COMPANY", "LTD LIABILITY CO",
                           "L.L.C.", "L.L.C", "LLC"]:
            s = s.replace(designator, " ")
        s = re.sub(r"[^A-Z0-9\s]", " ", s)
        tokens = [t for t in s.split() if t != "THE"]
        norm = []
        for token in tokens:
            if token.endswith("IES") and len(token) > 4:
                token = token[:-3] + "Y"
            elif token.endswith("S") and len(token) > 3 and not token.endswith("SS"):
                token = token[:-1]
            norm.append(token)
        return " ".join(norm)

    def _canonical_tokens(self, name: str) -> list:
        """Token list of the canonical name."""
        return self._canonical_name(name).split()

    def _is_like_entity_type(self, entity_type: Optional[str]) -> bool:
        """Whether an entity type counts as a 'like' LLC entity for name checks."""
        return entity_type in _LLC_TYPES

    def _like_entity_rows(self) -> list:
        """Sorted rows of like entities and active reservations for name checks."""
        rows = []
        for num in sorted(self.config.entities):
            ent = self.config.entities[num]
            if self._is_like_entity_type(ent.entity_type):
                rows.append({
                    "name": ent.entity_name,
                    "ref": ent.entity_number,
                    "status": ent.status,
                    "is_reservation": False,
                })
        for rid in sorted(self.config.reservations):
            res = self.config.reservations[rid]
            if res.status == "ACTIVE" and res.granted_name:
                rows.append({
                    "name": res.granted_name.upper(),
                    "ref": rid,
                    "status": "Reserved",
                    "is_reservation": True,
                })
        return rows

    def _find_exact_like(self, upper_name: str) -> Optional[dict]:
        """Find a like entity or active reservation whose name is not distinguishable."""
        canonical = self._canonical_name(upper_name)
        for row in self._like_entity_rows():
            if self._canonical_name(row["name"]) == canonical:
                return {
                    "entity_number": row["ref"],
                    "entity_name": row["name"],
                    "status": row["status"],
                }
        return None

    def _is_name_available(self, upper_name: str) -> bool:
        """Whether a proposed name is available (no indistinguishable like record)."""
        return self._find_exact_like(upper_name) is None

    def _is_reserved_name(self, upper_name: str) -> bool:
        """Whether a name is currently reserved (active reservation or reserved-name row)."""
        canonical = self._canonical_name(upper_name)
        for rid in sorted(self.config.reservations):
            res = self.config.reservations[rid]
            if res.status == "ACTIVE" and res.granted_name and self._canonical_name(res.granted_name) == canonical:
                return True
        for num in sorted(self.config.entities):
            ent = self.config.entities[num]
            if ent.entity_type == "Reserved name" and self._canonical_name(ent.entity_name) == canonical:
                return True
        return False

    def _similar_matches(self, upper_name: str, exact_ref: Optional[str] = None) -> list:
        """Similar (but not exact) registry names sharing meaningful tokens."""
        proposed_tokens = self._canonical_tokens(upper_name)
        canonical_proposed = self._canonical_name(upper_name)
        matches = []

        def consider(name, ref, status, is_like, reason):
            if ref == exact_ref:
                return
            if self._canonical_name(name) == canonical_proposed:
                return
            ent_tokens = self._canonical_tokens(name)
            shared = [t for t in proposed_tokens if t in ent_tokens]
            if not shared:
                return
            if len(proposed_tokens) >= 2 and len(shared) < 2:
                return
            matches.append({
                "entity_name": name,
                "entity_number": ref,
                "status": status,
                "conflicts": False,
                "reason": reason,
            })

        for num in sorted(self.config.entities):
            ent = self.config.entities[num]
            if self._is_like_entity_type(ent.entity_type):
                reason = "Similar but distinguishable in the records."
            else:
                reason = ("Names are checked only against like entities (LLC names are "
                          "checked against LLC names, not corporations).")
            consider(ent.entity_name, ent.entity_number, ent.status,
                     self._is_like_entity_type(ent.entity_type), reason)
        for rid in sorted(self.config.reservations):
            res = self.config.reservations[rid]
            if res.status == "ACTIVE" and res.granted_name:
                consider(res.granted_name.upper(), rid, "Reserved", True,
                         "Similar to a reserved name but distinguishable.")
        matches.sort(key=lambda m: (m["entity_number"], m["entity_name"]))
        return matches

    # -- address / agent helpers -------------------------------------------

    def _is_po_box(self, address: Optional[str]) -> bool:
        """Whether an address is a P.O. Box (not allowed for principal/agent street addresses)."""
        if not address:
            return False
        s = address.upper()
        return bool(re.search(r"\bP\.?\s*O\.?\s*BOX\b", s)) or "POST OFFICE BOX" in s

    def _agent_display(self, filing: LLC1Filing) -> Optional[str]:
        """Agent display name for a filing."""
        if filing.agent_type == "INDIVIDUAL":
            parts = [p for p in [filing.agent_first_name, filing.agent_middle_name,
                                 filing.agent_last_name, filing.agent_suffix] if p]
            return " ".join(parts) if parts else None
        if filing.agent_type == "CORPORATION":
            return filing.agent_corporate_name
        return None

    def _agent_address(self, filing: LLC1Filing) -> Optional[str]:
        """Agent display address for a filing."""
        if filing.agent_type == "INDIVIDUAL" and filing.agent_street_address:
            return f"{filing.agent_street_address}, {filing.agent_city}, {filing.agent_state} {filing.agent_zip}"
        return None

    def _mailing_display(self, filing: LLC1Filing) -> Optional[str]:
        """Mailing address display for a filing."""
        if filing.mailing_street_address:
            return f"{filing.mailing_street_address}, {filing.mailing_city}, {filing.mailing_state} {filing.mailing_zip}"
        return None

    def _agent_error(self, filing: LLC1Filing) -> Optional[tuple]:
        """Validate agent fields; returns (error, detail) or None."""
        if filing.agent_type not in ("INDIVIDUAL", "CORPORATION"):
            return ("MISSING_AGENT",
                    "An agent for service of process must be provided: either an individual or a registered corporate agent.")
        if filing.agent_type == "INDIVIDUAL":
            if not (filing.agent_first_name and filing.agent_last_name and filing.agent_street_address
                    and filing.agent_city and filing.agent_state and filing.agent_zip):
                return ("MISSING_AGENT",
                        "An individual agent requires first name, last name, street address, city, state, and ZIP.")
            if filing.agent_corporate_name:
                return ("AGENT_ADDRESS_INVALID", "Provide either an individual agent or a corporate agent, not both.")
            if self._is_po_box(filing.agent_street_address):
                return ("AGENT_ADDRESS_INVALID", "The agent's California street address cannot be a P.O. Box.")
            if filing.agent_state != "CA":
                return ("AGENT_ADDRESS_INVALID", "The individual agent must have a California street address (state CA).")
            return None
        if not filing.agent_corporate_name:
            return ("MISSING_AGENT", "A corporate agent requires the registered corporate agent name.")
        if filing.agent_first_name or filing.agent_last_name or filing.agent_street_address \
                or filing.agent_city or filing.agent_state or filing.agent_zip:
            return ("AGENT_ADDRESS_INVALID", "Provide either a corporate agent or an individual agent, not both.")
        return None

    def _missing_fields(self, filing: LLC1Filing) -> list:
        """List of missing required LLC-1 fields."""
        required = ["submitter_first_name", "submitter_last_name", "submitter_phone", "submitter_email",
                    "entity_name", "principal_street_address", "principal_city", "principal_state",
                    "principal_zip", "agent_type", "management"]
        missing = []
        for field_name in required:
            value = getattr(filing, field_name)
            if value is None or (isinstance(value, str) and value.strip() == ""):
                missing.append(field_name)
        if filing.agent_type == "INDIVIDUAL":
            for field_name in ["agent_first_name", "agent_last_name", "agent_street_address",
                               "agent_city", "agent_state", "agent_zip"]:
                if not getattr(filing, field_name):
                    missing.append(field_name)
        elif filing.agent_type == "CORPORATION":
            if not filing.agent_corporate_name:
                missing.append("agent_corporate_name")
        return missing

    # -- entity / SOI / EIN helpers ----------------------------------------

    def _entity_number_for_filing(self, filing: LLC1Filing) -> Optional[str]:
        """Find the registry entity number for a filed LLC-1."""
        for num in sorted(self.config.entities):
            ent = self.config.entities[num]
            if ent.entity_name == filing.entity_name:
                return num
        return None

    def _open_soi(self, entity_number: str) -> Optional[StatementOfInformation]:
        """The earliest unfiled Statement of Information for an entity, if any."""
        candidates = []
        for sid in sorted(self.config.statements):
            soi = self.config.statements[sid]
            if soi.entity_number == entity_number and soi.status != "FILED":
                candidates.append(soi)
        candidates.sort(key=lambda s: (s.due_date, s.si_id))
        return candidates[0] if candidates else None

    def _si_eligible(self, status: str) -> bool:
        """Whether an entity may file an LLC-12 (Active or Suspended/Forfeited)."""
        if status == "Active":
            return True
        return "Suspended" in status or "Forfeited" in status

    def _periodic_due_date(self, ent: EntityRecord) -> str:
        """Compute a biennial Statement of Information due date for a seed entity."""
        reg = date.fromisoformat(ent.registration_date)
        today = date.fromisoformat(self._today())
        year = today.year
        for _ in range(4):
            try:
                candidate = date(year, reg.month, reg.day)
            except ValueError:
                candidate = date(year, reg.month, 28)
            if (year - reg.year) % 2 == 0 and candidate > today:
                return candidate.isoformat()
            year += 1
        try:
            fallback = date(year + 2, reg.month, reg.day)
        except ValueError:
            fallback = date(year + 2, reg.month, 28)
        return fallback.isoformat()

    def _standing(self, ent: EntityRecord) -> dict:
        """Derive SOS/FTB/agent/VCFCF standing from the entity status."""
        status = ent.status
        sos = "Good"
        ftb = "Good"
        if "SOS" in status or "Canceled" in status or "Dissolved" in status \
                or status in ("Suspended", "Forfeited", "Surrender"):
            sos = "Bad"
        if "FTB" in status or status in ("Suspended", "Forfeited"):
            ftb = "Bad"
        agent = "Good" if ent.agent_for_service_of_process else "Missing"
        return {"sos": sos, "ftb": ftb, "agent": agent, "vcfcf": "Good"}

    def _search_row(self, ent: EntityRecord) -> dict:
        """A Business Search result row."""
        return {
            "entity_number": ent.entity_number,
            "entity_name": ent.entity_name,
            "entity_type": ent.entity_type,
            "status": ent.status,
            "registration_date": ent.registration_date,
            "jurisdiction": ent.jurisdiction,
            "agent_for_service_of_process": ent.agent_for_service_of_process,
            "entity_address": ent.entity_address,
        }

    def _valid_tin(self, tin: str) -> bool:
        """Validate a 9-digit SSN/ITIN."""
        if len(tin) != 9 or not tin.isdigit():
            return False
        if tin[0] == "0":
            return False
        if tin[0] == "9":
            return tin[1] != "9"
        return True

    def _looks_like_entity(self, name: str) -> bool:
        """Whether a responsible-party name looks like an entity rather than a natural person."""
        upper = name.upper()
        for indicator in _ENTITY_INDICATORS:
            if indicator in upper:
                return True
        return False

    def _is_registry_entity_name(self, name: str) -> bool:
        """Whether a name matches a registry entity name."""
        upper = name.upper()
        for num in sorted(self.config.entities):
            if self.config.entities[num].entity_name == upper:
                return True
        return False

    def _ein_window_open(self) -> bool:
        """Whether the current clock falls inside the online EIN availability window."""
        if "T" not in self.config.current_time:
            return True
        date_part, time_part = self.config.current_time.split("T", 1)
        try:
            d = date.fromisoformat(date_part)
            hour = int(time_part[:2])
        except ValueError:
            return True
        weekday = d.weekday()
        if weekday < 5:
            return hour >= 6 or hour < 1
        if weekday == 5:
            return 6 <= hour < 21
        return 18 <= hour < 24

    def _reason_display(self, reason: str, business_type: Optional[str]) -> str:
        """Human-readable SS-4 line 10 reason."""
        if reason == "STARTED_NEW_BUSINESS":
            if business_type:
                return f"Started new business (specify type): {business_type}"
            return "Started new business (specify type)"
        mapping = {
            "HIRED_EMPLOYEES": "Hired employees",
            "BANKING_PURPOSE": "Banking purpose (specify purpose)",
            "CHANGED_TYPE_OF_ORGANIZATION": "Changed type of organization (specify new type)",
            "PURCHASED_GOING_BUSINESS": "Purchased going business",
            "CREATED_A_TRUST": "Created a trust (specify type)",
            "CREATED_A_PENSION_PLAN": "Created a pension plan (specify type)",
            "COMPLIANCE_WITH_IRS_WITHHOLDING_REGULATIONS": "Compliance with IRS withholding regulations",
            "OTHER_SPECIFY": "Other (specify)",
        }
        return mapping.get(reason, reason)

    # -- tools -------------------------------------------------------------

    @tool
    def create_account(self, email: str, password: str, first_name: str, last_name: str, phone: str) -> dict:
        """Register a bizfile Online account.

        Args:
            email: Login identifier; must be unique and a valid email format.
            password: Credential; 8-128 characters.
            first_name: Submitter's given name.
            last_name: Submitter's surname.
            phone: Contact phone; exactly 10 digits.

        Returns:
            The created Account object, or a refusal dict with error/detail.
        """
        email = email.strip().lower()
        if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
            return {"error": "INVALID_EMAIL", "detail": "The email address is not a valid email format."}
        for account_id in sorted(self.config.accounts):
            if self.config.accounts[account_id].email == email:
                return {"error": "EMAIL_TAKEN", "detail": "An account with this email already exists."}
        if not (8 <= len(password) <= 128):
            return {"error": "WEAK_PASSWORD", "detail": "Password must be between 8 and 128 characters."}
        if not re.match(r"^\d{10}$", phone):
            return {"error": "INVALID_PHONE", "detail": "Phone must be exactly 10 digits."}
        if not first_name or not (1 <= len(first_name) <= 50) or not last_name or not (1 <= len(last_name) <= 50):
            return {"error": "INVALID_NAME", "detail": "First and last names must each be 1-50 characters."}
        account_id = self._next_id("accounts", "acc_")
        account = Account(
            account_id=account_id,
            email=email,
            password=hashlib.sha256(password.encode("utf-8")).hexdigest(),
            first_name=first_name,
            last_name=last_name,
            phone=phone,
            created_at=self.config.current_time,
        )
        self.config.accounts[account_id] = account
        return {
            "account_id": account_id,
            "email": email,
            "first_name": first_name,
            "last_name": last_name,
            "phone": phone,
            "created_at": account.created_at,
        }

    @tool
    def search_business_entities(self, search_term: Optional[str] = None,
                                 entity_number: Optional[str] = None,
                                 begins_with: bool = False,
                                 max_results: Optional[int] = None) -> dict:
        """Run a read-only Business Search against the SOS registry.

        Args:
            search_term: Name fragment to match against entity names.
            entity_number: Exact entity number to look up.
            begins_with: When true, match names that start with the term.
            max_results: Maximum results to return; hard cap is 150.

        Returns:
            The search envelope with search_term, begins_with, result_count,
            results, and the preliminary-search disclaimer note.
        """
        if entity_number is None and (search_term is None or search_term.strip() == ""):
            return {"error": "INVALID_QUERY", "detail": "Provide a search_term or an entity_number."}
        if entity_number is not None:
            ent = self.config.entities.get(entity_number)
            results = [self._search_row(ent)] if ent is not None else []
            return {
                "search_term": entity_number,
                "begins_with": False,
                "result_count": len(results),
                "results": results,
                "note": _SEARCH_NOTE,
            }
        term = search_term.strip().upper()
        cap = min(max_results, 150) if max_results is not None else 150
        matches = []
        for num in sorted(self.config.entities):
            ent = self.config.entities[num]
            name = ent.entity_name.upper()
            if begins_with:
                ok = name.startswith(term)
            else:
                ok = term in name
            if ok:
                matches.append(ent)
        results = [self._search_row(ent) for ent in matches[:cap]]
        return {
            "search_term": search_term.strip(),
            "begins_with": begins_with,
            "result_count": len(results),
            "results": results,
            "note": _SEARCH_NOTE,
        }

    @tool
    def get_entity_details(self, entity_number: str) -> dict:
        """Return the full EntityRecord for an entity number.

        Args:
            entity_number: Registry entity number.

        Returns:
            The full entity record including filing_history and statements_of_information.
        """
        ent = self.config.entities.get(entity_number)
        if ent is None:
            return {"error": "ENTITY_NOT_FOUND", "detail": "No entity record with that number."}
        return ent.model_dump()

    @tool
    def check_name_availability(self, entity_name: str) -> dict:
        """Run a free, preliminary name-availability check.

        Args:
            entity_name: Proposed LLC name to check.

        Returns:
            The availability envelope with identifier/restricted-word findings,
            exact and similar matches, preliminary verdict, and disclaimer.
        """
        name = entity_name.strip()
        if not name:
            return {"error": "INVALID_NAME_FORMAT", "detail": "The proposed entity name is empty or malformed."}
        upper = name.upper()
        exact = self._find_exact_like(upper)
        similar = self._similar_matches(upper, exact["entity_number"] if exact else None)
        if exact is not None:
            verdict = "UNAVAILABLE - EXACT MATCH"
        elif any(m["conflicts"] for m in similar):
            verdict = "UNAVAILABLE - SIMILAR MATCH"
        else:
            verdict = "AVAILABLE"
        return {
            "proposed_name": name,
            "has_valid_llc_identifier": self._contains_llc_identifier(upper),
            "restricted_words_found": self._restricted_words_found(upper),
            "exact_match": exact,
            "similar_matches": similar,
            "preliminary_verdict": verdict,
            "disclaimer": _DISCLAIMER,
        }

    @tool
    def reserve_name(self, applicant_name: str, proposed_names: list) -> dict:
        """File a Name Reservation Request ($10, 60 days).

        Args:
            applicant_name: Name of the applicant or party for whose benefit the name is reserved.
            proposed_names: One to three proposed names in order of preference.

        Returns:
            The NameReservation body, or a refusal dict with error/detail.
        """
        if not applicant_name or not (1 <= len(applicant_name) <= 100):
            return {"error": "INVALID_NAMES", "detail": "Applicant name must be 1-100 characters."}
        if not isinstance(proposed_names, list) or not (1 <= len(proposed_names) <= 3):
            return {"error": "INVALID_NAMES", "detail": "Provide one to three proposed names."}
        cleaned = []
        for raw in proposed_names:
            value = str(raw).strip()
            if not value:
                return {"error": "INVALID_NAMES", "detail": "Each proposed name must be a non-empty string."}
            cleaned.append(value)
        for value in cleaned:
            if not self._contains_llc_identifier(value.upper()):
                return {"error": "INVALID_NAMES", "detail": f"Proposed name '{value}' must contain an LLC identifier."}
        today = self._today()
        for rid in sorted(self.config.reservations):
            res = self.config.reservations[rid]
            if res.applicant_name == applicant_name and res.renewal_blocked_until > today:
                return {"error": "CONSECUTIVE_RESERVATION",
                        "detail": "A name cannot be renewed for consecutive 60-day periods; wait until the reservation window clears."}
        granted = None
        for value in cleaned:
            if self._is_name_available(value.upper()):
                granted = value
                break
        if granted is None:
            return {"error": "ALL_NAMES_UNAVAILABLE", "detail": "None of the proposed names is available for reservation."}
        reservation_id = self._next_id("reservations", "res_")
        reservation = NameReservation(
            reservation_id=reservation_id,
            account_id=None,
            applicant_name=applicant_name,
            proposed_names=cleaned,
            granted_name=granted,
            status="ACTIVE",
            reservation_date=today,
            expires_on=self._add_days(today, 60),
            renewal_blocked_until=self._add_days(today, 61),
            fee_paid=10.0,
        )
        self.config.reservations[reservation_id] = reservation
        return {
            "reservation_id": reservation_id,
            "applicant_name": applicant_name,
            "proposed_names": cleaned,
            "granted_name": granted,
            "status": "ACTIVE",
            "reservation_date": today,
            "expires_on": reservation.expires_on,
            "renewal_blocked_until": reservation.renewal_blocked_until,
            "fee_paid": 10.0,
            "note": _RESERVATION_NOTE,
        }

    @tool
    def create_llc1_draft(self, account_id: str, submitter_first_name: str, submitter_last_name: str,
                          submitter_phone: str, submitter_email: str, entity_name: str,
                          principal_street_address: str, principal_city: str, principal_state: str,
                          principal_zip: str, mailing_street_address: Optional[str] = None,
                          mailing_city: Optional[str] = None, mailing_state: Optional[str] = None,
                          mailing_zip: Optional[str] = None, agent_type: Optional[str] = None,
                          agent_first_name: Optional[str] = None, agent_middle_name: Optional[str] = None,
                          agent_last_name: Optional[str] = None, agent_suffix: Optional[str] = None,
                          agent_street_address: Optional[str] = None, agent_city: Optional[str] = None,
                          agent_state: Optional[str] = None, agent_zip: Optional[str] = None,
                          agent_corporate_name: Optional[str] = None, management: Optional[str] = None) -> dict:
        """Start a Form LLC-1 filing in DRAFT status.

        Args:
            account_id: Submitter's account.
            submitter_first_name: Submitter's given name.
            submitter_last_name: Submitter's surname.
            submitter_phone: Submitter's phone.
            submitter_email: Submitter's email.
            entity_name: Proposed LLC name.
            principal_street_address: Principal office street address; no P.O. Box.
            principal_city: Principal office city.
            principal_state: Principal office state; CA.
            principal_zip: Principal office ZIP.
            mailing_street_address: Mailing street address; optional.
            mailing_city: Mailing city; optional.
            mailing_state: Mailing state; optional.
            mailing_zip: Mailing ZIP; optional.
            agent_type: INDIVIDUAL or CORPORATION.
            agent_first_name: Individual agent first name.
            agent_middle_name: Individual agent middle name.
            agent_last_name: Individual agent last name.
            agent_suffix: Individual agent suffix.
            agent_street_address: Individual agent CA street address.
            agent_city: Agent city.
            agent_state: Agent state; CA.
            agent_zip: Agent ZIP.
            agent_corporate_name: Registered corporate agent name.
            management: ONE_MANAGER, MORE_THAN_ONE_MANAGER, or ALL_MEMBERS.

        Returns:
            The DRAFT LLC1Filing object, or a refusal dict with error/detail.
        """
        if account_id not in self.config.accounts:
            return {"error": "ACCOUNT_NOT_FOUND", "detail": "No account with that id."}
        name = entity_name.strip().upper()
        if not name:
            return {"error": "INVALID_NAME", "detail": "The entity name is required."}
        if not self._contains_llc_identifier(name):
            return {"error": "INVALID_NAME",
                    "detail": "The name must contain an LLC identifier (e.g. LLC, L.L.C., Limited Liability Company)."}
        restricted = self._restricted_words_found(name)
        if restricted:
            return {"error": "RESTRICTED_WORD",
                    "detail": "The name contains a restricted word: " + ", ".join(restricted) + "."}
        if self._is_po_box(principal_street_address):
            return {"error": "P_O_BOX_PRINCIPAL_ADDRESS",
                    "detail": "The principal office street address cannot be a P.O. Box."}
        if management not in _MANAGEMENT_OPTIONS:
            return {"error": "INVALID_MANAGEMENT",
                    "detail": "Management must be ONE_MANAGER, MORE_THAN_ONE_MANAGER, or ALL_MEMBERS."}
        if self._is_reserved_name(name):
            return {"error": "NAME_RESERVED",
                    "detail": "The proposed name is currently reserved by another party and cannot be filed."}
        filing = LLC1Filing(
            filing_id=self._next_id("filings", "fil_"),
            account_id=account_id,
            submitter_first_name=submitter_first_name,
            submitter_last_name=submitter_last_name,
            submitter_phone=submitter_phone,
            submitter_email=submitter_email,
            entity_name=name,
            principal_street_address=principal_street_address,
            principal_city=principal_city,
            principal_state=principal_state,
            principal_zip=principal_zip,
            mailing_street_address=mailing_street_address,
            mailing_city=mailing_city,
            mailing_state=mailing_state,
            mailing_zip=mailing_zip,
            agent_type=agent_type,
            agent_first_name=agent_first_name,
            agent_middle_name=agent_middle_name,
            agent_last_name=agent_last_name,
            agent_suffix=agent_suffix,
            agent_street_address=agent_street_address,
            agent_city=agent_city,
            agent_state=agent_state,
            agent_zip=agent_zip,
            agent_corporate_name=agent_corporate_name,
            management=management,
            purpose_statement=PURPOSE_STATEMENT,
            fee_due=70.0,
            payment_honored=True,
            rejection_reason=None,
            file_date=None,
            created_at=self.config.current_time,
        )
        agent_error = self._agent_error(filing)
        if agent_error is not None:
            return {"error": agent_error[0], "detail": agent_error[1]}
        self.config.filings[filing.filing_id] = filing
        return {
            "filing_id": filing.filing_id,
            "account_id": account_id,
            "form_code": "LLC-1",
            "status": "DRAFT",
            "entity_name": filing.entity_name,
            "management": filing.management,
            "fee_due": filing.fee_due,
            "payment_honored": filing.payment_honored,
            "rejection_reason": filing.rejection_reason,
            "file_date": filing.file_date,
            "created_at": filing.created_at,
        }

    @tool
    def preview_filing(self, filing_id: str) -> dict:
        """Render the Filing Preview and report any Missing Fields.

        Args:
            filing_id: The LLC-1 filing to preview.

        Returns:
            The filing preview and a missing_fields list.
        """
        filing = self.config.filings.get(filing_id)
        if filing is None:
            return {"error": "FILING_NOT_FOUND", "detail": "No filing with that id."}
        missing = self._missing_fields(filing)
        return {
            "filing_id": filing_id,
            "form_code": "LLC-1",
            "status": filing.status,
            "missing_fields": missing,
            "preview": {
                "entity_name": filing.entity_name,
                "management": filing.management,
                "agent_for_service_of_process": self._agent_display(filing),
                "agent_address": self._agent_address(filing),
                "fee_due": filing.fee_due,
            },
        }

    @tool
    def submit_llc1_filing(self, filing_id: str, organizer_signature: bool, payment_method: str,
                           payment_authorized: bool, certified_copy_requested: bool = False,
                           online_expedite_requested: bool = False) -> dict:
        """Submit the Articles and pay the $70 filing fee.

        Args:
            filing_id: The LLC-1 filing to submit.
            organizer_signature: Signature affirmation required to file.
            payment_method: CARD or ACH.
            payment_authorized: Whether the fee payment is authorized.
            certified_copy_requested: Adds a $5.00 certified copy fee.
            online_expedite_requested: Requests the online expedite service option.

        Returns:
            The Business Entity Filing Acknowledgment on success, or a
            rejection/refusal body.
        """
        filing = self.config.filings.get(filing_id)
        if filing is None:
            return {"error": "FILING_NOT_FOUND", "detail": "No filing with that id."}
        if filing.status in ("FILED", "CANCELED"):
            return {"error": "INVALID_STATUS", "detail": "The filing has already been finalized."}
        if not organizer_signature:
            return {"error": "SIGNATURE_REQUIRED", "detail": "The organizer must affirm the signature before filing."}
        if payment_method not in ("CARD", "ACH"):
            return {"error": "INVALID_PAYMENT", "detail": "Payment method must be CARD or ACH."}
        missing = self._missing_fields(filing)
        if missing:
            return {"error": "MISSING_FIELDS", "detail": "Missing required fields: " + ", ".join(missing)}
        if not payment_authorized:
            filing.status = "SUBMITTED"
            return {"error": "PAYMENT_DECLINED", "detail": "The payment was declined; the filing was not processed."}
        restricted = self._restricted_words_found(filing.entity_name.upper())
        if restricted:
            filing.status = "REJECTED"
            filing.rejection_reason = "RESTRICTED_WORD"
            return {
                "filing_id": filing_id,
                "status": "REJECTED",
                "rejection_reason": "RESTRICTED_WORD",
                "detail": "The proposed name contains a restricted word: " + ", ".join(restricted) + ".",
                "suggestion": "Remove the restricted word and file again.",
            }
        like = self._find_exact_like(filing.entity_name.upper())
        if like is not None:
            filing.status = "REJECTED"
            filing.rejection_reason = "NAME_NOT_DISTINGUISHABLE"
            return {
                "filing_id": filing_id,
                "status": "REJECTED",
                "rejection_reason": "NAME_NOT_DISTINGUISHABLE",
                "detail": (f"The proposed name '{filing.entity_name}' is not distinguishable in the records from "
                           f"'{like['entity_name']}' ({like['entity_number']}, {like['status']}). Names are reviewed "
                           "for compliance at the time documents are submitted for filing; a preliminary search does "
                           "not guarantee acceptance."),
                "suggestion": ("Consider a name with a genuinely distinctive element; adding or removing 'the', "
                               "changing 'and' to '&', or merely changing punctuation does not make a name "
                               "distinguishable."),
            }
        if not filing.payment_honored:
            filing.status = "CANCELED"
            for num in sorted(self.config.entities):
                ent = self.config.entities[num]
                if ent.entity_name == filing.entity_name:
                    ent.status = "SOS Canceled"
                    ent.is_payment_honored = False
            return {
                "filing_id": filing_id,
                "form_code": "LLC-1",
                "status": "CANCELED",
                "detail": "The payment for the filing fee was not honored by the financial institution; the filing was canceled.",
            }
        today = self._today()
        filing.status = "FILED"
        filing.organizer_signature = True
        filing.payment_method = payment_method
        filing.certified_copy_requested = certified_copy_requested
        filing.online_expedite_requested = online_expedite_requested
        filing.file_date = today
        filing.rejection_reason = None
        total_fee = 70.0 + (5.0 if certified_copy_requested else 0.0)
        filing.fee_due = total_fee
        entity_number = self._next_entity_number()
        agent_name = self._agent_display(filing)
        agent_addr = self._agent_address(filing)
        management_map = {
            "ONE_MANAGER": "MANAGER",
            "MORE_THAN_ONE_MANAGER": "MULTIPLE_MANAGERS",
            "ALL_MEMBERS": "ALL_MEMBERS",
        }
        entity = EntityRecord(
            entity_number=entity_number,
            entity_name=filing.entity_name,
            entity_type="Limited Liability Company",
            status="Active",
            registration_date=today,
            jurisdiction="California",
            agent_for_service_of_process=agent_name,
            agent_address=agent_addr,
            entity_address=f"{filing.principal_street_address}, {filing.principal_city}, {filing.principal_state} {filing.principal_zip}",
            entity_mailing_address=self._mailing_display(filing),
            llc_management=management_map.get(filing.management),
            filing_history=[FilingHistoryEntry(filing_type="ARTICLES OF ORGANIZATION", file_date=today)],
            statements_of_information=[],
            is_payment_honored=True,
        )
        self.config.entities[entity_number] = entity
        si_id = self._next_id("statements", "si_")
        soi = StatementOfInformation(
            si_id=si_id,
            entity_number=entity_number,
            filing_type="INITIAL",
            status="DUE",
            due_date=self._add_days(today, 90),
            fee_due=20.0,
            members_managers=[],
            type_of_business=None,
            email_notification_preference=None,
            labor_judgment=None,
            filed_date=None,
        )
        self.config.statements[si_id] = soi
        return {
            "filing_id": filing_id,
            "form_code": "LLC-1",
            "status": "FILED",
            "entity_number": entity_number,
            "entity_name": filing.entity_name,
            "file_date": today,
            "registration_date": today,
            "management": filing.management,
            "agent_for_service_of_process": agent_name,
            "agent_address": agent_addr,
            "fees": {
                "filing_fee": 70.0,
                "certified_copy_fee": 5.0 if certified_copy_requested else 0.0,
                "online_expedite_fee": 0.0,
                "total": total_fee,
            },
            "acknowledgment": {
                "type": "Business Entity Filing Acknowledgment",
                "message": (f"The Articles of Organization for {filing.entity_name} were FILED on "
                            f"{self._format_us_date(today)}. Newly registered LLCs receive a 12-character entity "
                            "number beginning with 'B'. The entity's status is Active. Note: LLCs may have to pay a "
                            "minimum $800 tax to the California Franchise Tax Board each year."),
                "initial_soi_due": soi.due_date,
            },
        }

    @tool
    def get_filing_status(self, filing_id: str) -> dict:
        """Return the current status of a single LLC-1 filing.

        Args:
            filing_id: The filing to inspect.

        Returns:
            The filing status summary.
        """
        filing = self.config.filings.get(filing_id)
        if filing is None:
            return {"error": "FILING_NOT_FOUND", "detail": "No filing with that id."}
        return {
            "filing_id": filing_id,
            "form_code": "LLC-1",
            "status": filing.status,
            "entity_number": self._entity_number_for_filing(filing),
            "file_date": filing.file_date,
            "rejection_reason": filing.rejection_reason,
        }

    @tool
    def list_filings(self, account_id: str) -> dict:
        """Return the My Work Queue of LLC-1 filings for an account.

        Args:
            account_id: The account whose filings to list.

        Returns:
            The filing queue for the account.
        """
        if account_id not in self.config.accounts:
            return {"error": "ACCOUNT_NOT_FOUND", "detail": "No account with that id."}
        rows = []
        for fid in sorted(self.config.filings):
            filing = self.config.filings[fid]
            if filing.account_id == account_id:
                rows.append({
                    "filing_id": fid,
                    "form_code": "LLC-1",
                    "status": filing.status,
                    "entity_name": filing.entity_name,
                    "created_at": filing.created_at,
                })
        rows.sort(key=lambda r: (r["created_at"], r["filing_id"]))
        return {"account_id": account_id, "filings": rows}

    @tool
    def file_statement_of_information(self, entity_number: str, members_managers: list,
                                      type_of_business: str, email_notification_preference: str,
                                      labor_judgment: bool, payment_authorized: bool) -> dict:
        """File the LLC-12 Statement of Information and pay the $20 fee.

        Args:
            entity_number: The entity filing the SOI.
            members_managers: Managers or members with addresses.
            type_of_business: Short description of the business.
            email_notification_preference: EMAIL or USPS.
            labor_judgment: Whether there are outstanding labor judgments.
            payment_authorized: Whether the $20 fee payment is authorized.

        Returns:
            An SI confirmation body, or a refusal dict with error/detail.
        """
        ent = self.config.entities.get(entity_number)
        if ent is None or not self._si_eligible(ent.status):
            return {"error": "ENTITY_NOT_ELIGIBLE",
                    "detail": "The entity status must be Active or Suspended/Forfeited to file Form LLC-12."}
        if not isinstance(members_managers, list) or not members_managers:
            return {"error": "MISSING_FIELDS", "detail": "At least one manager or member with an address is required."}
        mm = []
        for item in members_managers:
            if not isinstance(item, dict) or not item.get("name") or not item.get("address"):
                return {"error": "MISSING_FIELDS", "detail": "Each manager/member must include a name and an address."}
            mm.append(MemberManager(name=str(item["name"]), address=str(item["address"])))
        if not type_of_business or not type_of_business.strip():
            return {"error": "MISSING_FIELDS", "detail": "A type of business is required."}
        if email_notification_preference not in ("EMAIL", "USPS"):
            return {"error": "MISSING_FIELDS", "detail": "Email notification preference must be EMAIL or USPS."}
        if not payment_authorized:
            return {"error": "PAYMENT_DECLINED", "detail": "The $20 payment was declined."}
        soi = self._open_soi(entity_number)
        if soi is None:
            soi = StatementOfInformation(
                si_id=self._next_id("statements", "si_"),
                entity_number=entity_number,
                filing_type="PERIODIC",
                status="DUE",
                due_date=self._periodic_due_date(ent),
                fee_due=20.0,
                members_managers=[],
                type_of_business=None,
                email_notification_preference=None,
                labor_judgment=None,
                filed_date=None,
            )
            self.config.statements[soi.si_id] = soi
        soi.members_managers = mm
        soi.type_of_business = type_of_business
        soi.email_notification_preference = email_notification_preference
        soi.labor_judgment = labor_judgment
        soi.status = "FILED"
        soi.filed_date = self._today()
        ent.statements_of_information.append(
            StatementInfoEntry(doc_type="SI-COMPLETE", file_date=self._today())
        )
        if ent.status == "SOS Suspended":
            ent.status = "Active"
        return {
            "si_id": soi.si_id,
            "entity_number": entity_number,
            "filing_type": soi.filing_type,
            "status": "FILED",
            "filed_date": self._today(),
            "fee": 20.0,
            "confirmation": f"The Statement of Information for {entity_number} was filed and the $20 fee was paid.",
        }

    @tool
    def get_compliance_summary(self, entity_number: str) -> dict:
        """Return a read-only compliance dashboard for an entity.

        Args:
            entity_number: The entity to summarize.

        Returns:
            The compliance summary with standing, SOI, EIN, and next obligations.
        """
        ent = self.config.entities.get(entity_number)
        if ent is None:
            return {"error": "ENTITY_NOT_FOUND", "detail": "No entity record with that number."}
        today = self._today()
        open_si = self._open_soi(entity_number)
        if open_si is not None:
            if today > open_si.due_date:
                si_status = "OVERDUE"
            elif today == open_si.due_date:
                si_status = "DUE"
            else:
                si_status = "ON_TIME"
            statement = {
                "status": si_status,
                "due_date": open_si.due_date,
                "fee": 20.0,
                "note": "Initial Statement of Information (LLC-12) due within 90 days of registration; biennial thereafter.",
            }
        else:
            filed = [sid for sid in sorted(self.config.statements)
                     if self.config.statements[sid].entity_number == entity_number
                     and self.config.statements[sid].status == "FILED"]
            if filed:
                statement = {"status": "FILED", "due_date": None, "fee": 20.0,
                             "note": "Statement of Information on file."}
            else:
                statement = {"status": "NONE", "due_date": None, "fee": 20.0,
                             "note": "No Statement of Information obligation on file."}
        apps = [self.config.ein_applications[k] for k in sorted(self.config.ein_applications)
                if self.config.ein_applications[k].entity_number == entity_number]
        assigned = [a for a in apps if a.status == "ASSIGNED"]
        if assigned:
            ein = {"status": "ASSIGNED", "ein": assigned[0].assigned_ein}
        elif apps:
            ein = {"status": apps[0].status}
        else:
            ein = {"status": "NOT_APPLIED"}
        obligations = []
        if open_si is not None:
            obligations.append(f"File LLC-12 Statement of Information by {open_si.due_date} ($20).")
        if ent.status == "SOS Suspended":
            obligations.append("File the overdue Statement of Information to revive the entity from SOS Suspended.")
        if not assigned:
            obligations.append("Apply for an EIN at irs.gov (Form SS-4) once the entity is Active.")
        obligations.append("Note: minimum $800 annual franchise tax is due to the California Franchise Tax Board by "
                           "the 15th day of the 4th month after formation (not a Secretary of State filing).")
        return {
            "entity_number": ent.entity_number,
            "entity_name": ent.entity_name,
            "status": ent.status,
            "standing": self._standing(ent),
            "statement_of_information": statement,
            "ein": ein,
            "next_obligations": obligations,
        }

    @tool
    def apply_for_ein(self, entity_number: str, responsible_party_name: str, responsible_party_tin: str,
                      llc_member_count: int = 1, llc_organized_in_us: bool = True,
                      entity_type: Optional[str] = None, reason_for_applying: Optional[str] = None,
                      business_type: Optional[str] = None, date_business_started: Optional[str] = None,
                      closing_month: str = "December", employees: Optional[list] = None,
                      first_wages_date: str = "N/A", principal_activity: Optional[str] = None,
                      principal_line_description: Optional[str] = None,
                      previously_assigned_ein: bool = False) -> dict:
        """Complete the IRS online EIN application (Form SS-4).

        Args:
            entity_number: The formed entity for which the EIN is requested.
            responsible_party_name: The individual who owns/controls the entity.
            responsible_party_tin: Responsible party's SSN or ITIN.
            llc_member_count: Number of LLC members.
            llc_organized_in_us: Whether the LLC is organized in the U.S.
            entity_type: Line 9a entity type; single-member LLC defaults to disregarded entity.
            reason_for_applying: Line 10 reason.
            business_type: Type of business being started.
            date_business_started: Must equal the entity's registration date.
            closing_month: Closing month of the accounting year.
            employees: Highest number of employees expected, as [agricultural, household, other].
            first_wages_date: Date first wages paid; N/A if no employees.
            principal_activity: Line 16 picklist choice.
            principal_line_description: Line 17 description of services/products.
            previously_assigned_ein: Whether the entity has ever received an EIN.

        Returns:
            The assigned EIN application body, or a refusal dict with error/detail.
        """
        ent = self.config.entities.get(entity_number)
        if ent is None:
            return {"error": "ENTITY_NOT_FORMED", "detail": "Register the entity with the state before applying for an EIN."}
        if ent.status != "Active":
            return {"error": "ENTITY_NOT_ACTIVE", "detail": "The entity must be formed and Active before applying for an EIN."}
        tin = re.sub(r"[^0-9]", "", responsible_party_tin)
        if not self._valid_tin(tin):
            return {"error": "TIN_INVALID", "detail": "The responsible party's SSN/ITIN is invalid."}
        name = responsible_party_name.strip()
        if not name:
            return {"error": "TIN_INVALID", "detail": "The responsible party name is required."}
        if self._looks_like_entity(name) or self._is_registry_entity_name(name):
            return {"error": "RESPONSIBLE_PARTY_NOT_INDIVIDUAL",
                    "detail": "The responsible party must be an individual (natural person), not an entity."}
        if date_business_started is None or date_business_started != ent.registration_date:
            return {"error": "INVALID_START_DATE",
                    "detail": "Date business started must equal the entity's registration date."}
        if employees is None:
            emp = [0, 0, 0]
        else:
            if not isinstance(employees, list) or len(employees) != 3:
                return {"error": "INVALID_FIELD",
                        "detail": "employees must be a list of three integers [agricultural, household, other]."}
            try:
                emp = [int(e) for e in employees]
            except (TypeError, ValueError):
                return {"error": "INVALID_FIELD",
                        "detail": "employees must be a list of three integers [agricultural, household, other]."}
            if any(e < 0 for e in emp):
                return {"error": "INVALID_FIELD", "detail": "Employee counts must be non-negative."}
        existing_assigned = [self.config.ein_applications[k] for k in sorted(self.config.ein_applications)
                             if self.config.ein_applications[k].entity_number == entity_number
                             and self.config.ein_applications[k].status == "ASSIGNED"]
        if previously_assigned_ein and existing_assigned:
            return {"error": "DUPLICATE_EIN", "detail": "This entity has already been assigned an EIN."}
        for key in sorted(self.config.ein_applications):
            app = self.config.ein_applications[key]
            if app.responsible_party_tin == tin and app.status == "ASSIGNED" and app.created_at[:10] == self._today():
                return {"error": "EIN_LIMIT_REACHED", "detail": "Only one EIN may be obtained per responsible party per day."}
        for key in sorted(self.config.ein_applications):
            app = self.config.ein_applications[key]
            if app.entity_number == entity_number and app.status in ("DRAFT", "SUBMITTED") and not app.session_active:
                return {"error": "SESSION_EXPIRED",
                        "detail": "The online application session expired after 15 minutes of inactivity."}
        if not self._ein_window_open():
            return {"error": "APPLICATION_OUTSIDE_HOURS",
                    "detail": "The online EIN application is available Mon-Fri 6 a.m.-1 a.m. ET, Sat 6 a.m.-9 p.m. ET, Sun 6 p.m.-12 a.m. ET."}
        resolved_type = entity_type if entity_type is not None else (
            "OTHER_DISREGARDED_ENTITY" if llc_member_count <= 1 else "PARTNERSHIP")
        if resolved_type not in _EIN_ENTITY_TYPES:
            return {"error": "INVALID_FIELD", "detail": "Invalid entity type for line 9a."}
        resolved_reason = reason_for_applying if reason_for_applying is not None else "STARTED_NEW_BUSINESS"
        if resolved_reason not in _EIN_REASONS:
            return {"error": "INVALID_FIELD", "detail": "Invalid reason for applying (line 10)."}
        if principal_activity is None or principal_activity not in _PRINCIPAL_ACTIVITIES:
            return {"error": "INVALID_FIELD", "detail": "Invalid principal activity (line 16)."}
        if not principal_line_description or not (1 <= len(principal_line_description) <= 200):
            return {"error": "INVALID_FIELD", "detail": "Principal line description (line 17) is required, 1-200 characters."}
        ein_id = self._next_id("ein_applications", "ein_")
        ein = self._next_ein()
        display_type = _EIN_ENTITY_TYPE_DISPLAY.get(resolved_type, resolved_type)
        reason_display = self._reason_display(resolved_reason, business_type)
        notice = ConfirmationNotice(
            title="EIN Confirmation Notice (CP 575)",
            ein=ein,
            legal_name=ent.entity_name,
            responsible_party=f"{name} (SOLE MBR)" if llc_member_count <= 1 else name,
            address=ent.entity_address,
            note="Your Employer Identification Number (EIN) is assigned for tax filing and reporting purposes. "
                 "The EIN may be used immediately. Keep this notice for your records; it is often required to open "
                 "a business bank account.",
        )
        app = EinApplication(
            ein_application_id=ein_id,
            entity_number=entity_number,
            legal_name=ent.entity_name,
            trade_name=None,
            responsible_party_name=name,
            responsible_party_tin=tin,
            llc_member_count=llc_member_count,
            llc_organized_in_us=llc_organized_in_us,
            entity_type=resolved_type,
            reason_for_applying=resolved_reason,
            business_type=business_type,
            date_business_started=date_business_started,
            closing_month=closing_month,
            employees_agricultural=emp[0],
            employees_household=emp[1],
            employees_other=emp[2],
            first_wages_date=first_wages_date,
            principal_activity=principal_activity,
            principal_line_description=principal_line_description,
            previously_assigned_ein=previously_assigned_ein,
            status="ASSIGNED",
            assigned_ein=ein,
            confirmation_notice=notice,
            session_active=True,
            created_at=self.config.current_time,
        )
        self.config.ein_applications[ein_id] = app
        return {
            "ein_application_id": ein_id,
            "entity_number": entity_number,
            "legal_name": ent.entity_name,
            "responsible_party_name": name,
            "llc_member_count": llc_member_count,
            "entity_type": display_type,
            "reason_for_applying": reason_display,
            "date_business_started": date_business_started,
            "status": "ASSIGNED",
            "assigned_ein": ein,
            "confirmation_notice": notice.model_dump(),
        }

    @tool
    def get_ein_status(self, ein_application_id: str) -> dict:
        """Return the EIN application status.

        Args:
            ein_application_id: The EIN application to inspect.

        Returns:
            The application status, and once ASSIGNED the assigned EIN and notice.
        """
        app = self.config.ein_applications.get(ein_application_id)
        if app is None:
            return {"error": "APPLICATION_NOT_FOUND", "detail": "No EIN application with that id."}
        return {
            "ein_application_id": ein_application_id,
            "status": app.status,
            "assigned_ein": app.assigned_ein,
            "confirmation_notice": app.confirmation_notice.model_dump() if app.confirmation_notice else None,
        }

    @tool
    def advance_time(self, days: int) -> dict:
        """Advance the environment day-clock by 1-90 days.

        Args:
            days: Number of days to advance, 1-90.

        Returns:
            {date, events[]} with reservation-expiry, SOI-due, suspension, and
            reservation-renewal events.
        """
        if not isinstance(days, int) or isinstance(days, bool) or not (1 <= days <= 90):
            return {"error": "INVALID_DAYS", "detail": "days must be between 1 and 90."}
        old_date = self._today()
        new_date = self._add_days(old_date, days)
        events = []
        for rid in sorted(self.config.reservations):
            res = self.config.reservations[rid]
            if res.status == "ACTIVE" and old_date < res.expires_on <= new_date:
                res.status = "EXPIRED"
                events.append({
                    "type": "NAME_RESERVATION_EXPIRED",
                    "reservation_id": rid,
                    "name": res.granted_name or (res.proposed_names[0] if res.proposed_names else None),
                })
            if old_date < res.renewal_blocked_until <= new_date:
                events.append({"type": "RESERVATION_RENEWABLE", "reservation_id": rid})
        for sid in sorted(self.config.statements):
            soi = self.config.statements[sid]
            if soi.status == "FILED":
                continue
            if old_date < soi.due_date <= new_date:
                soi.status = "OVERDUE"
                events.append({
                    "type": "SOI_DUE",
                    "entity_number": soi.entity_number,
                    "due_date": soi.due_date,
                })
            suspension_date = self._add_days(soi.due_date, 60)
            if old_date < suspension_date <= new_date and soi.status != "FILED":
                ent = self.config.entities.get(soi.entity_number)
                if ent is not None and ent.status != "SOS Suspended":
                    ent.status = "SOS Suspended"
                    events.append({
                        "type": "SOS_SUSPENDED",
                        "entity_number": soi.entity_number,
                        "due_date": soi.due_date,
                    })
        self.config.current_time = new_date + "T" + self._time_part()
        return {"date": new_date, "events": events}


TOOL_CLASS = SierraFilings
