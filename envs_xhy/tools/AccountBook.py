"""AccountBook — Marlow Equipment's sales operations account-and-opportunity master.

Mirrors the qualification LeadDesk reports, converts a surviving qualified lead into an
organization, contact and opportunity idempotently, keeps a numbered stage/estimate/owner
version chain, and records or withdraws closes.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Annotated, Dict, List, Literal, Optional
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

CURRENT_TIME_DEFAULT = "2026-07-20T16:00:00+00:00"

STAGE_CODES: List[str] = [
    "QUALIFIED",
    "DEMO_SCHEDULED",
    "DEMO_COMPLETED",
    "TERMS_SUBMITTED",
    "CLOSED_WON",
    "CLOSED_LOST",
]

OPEN_STAGES: List[str] = [
    "QUALIFIED",
    "DEMO_SCHEDULED",
    "DEMO_COMPLETED",
    "TERMS_SUBMITTED",
]

CLOSED_STAGES: List[str] = ["CLOSED_WON", "CLOSED_LOST"]

CHANGE_REASON_CODES: List[str] = [
    "NEW_CONVERSION",
    "ESTIMATE_UPDATED",
    "OWNER_CHANGED",
    "EXPECTED_CLOSE_UPDATED",
    "STAGE_ADVANCED",
    "STAGE_REGRESSED",
    "CORRECTION",
    "QUALIFICATION_REBOUND",
    "CLOSE_RECORDED",
    "CLOSE_WITHDRAWN",
]

REVISE_REASON_CODES: List[str] = [
    "ESTIMATE_UPDATED",
    "OWNER_CHANGED",
    "EXPECTED_CLOSE_UPDATED",
    "STAGE_ADVANCED",
    "STAGE_REGRESSED",
    "CORRECTION",
]

INDUSTRY_CODES: List[str] = [
    "RESTAURANT",
    "HOTEL",
    "CATERING",
    "BAKERY",
    "GROCERY",
    "SENIOR_LIVING",
    "HEALTHCARE",
    "EDUCATION",
    "OTHER",
]

CONTACT_ROLE_CODES: List[str] = [
    "OWNER",
    "GENERAL_MANAGER",
    "OPERATIONS_MANAGER",
    "PURCHASING_MANAGER",
    "FACILITIES_MANAGER",
    "EXECUTIVE_CHEF",
    "OTHER",
]

CORRECTION_REASON_CODES: List[str] = [
    "DATA_ENTRY_ERROR",
    "DUPLICATE_MERGE",
    "CUSTOMER_REQUEST",
    "SOURCE_CORRECTION",
]

WITHDRAWAL_REASON_CODES: List[str] = [
    "APPROVAL_WITHDRAWN",
    "TERMS_SUPERSEDED",
    "CLOSE_CORRECTED",
]

DECISIONS: List[str] = ["QUALIFIED", "DISQUALIFIED"]
CASE_STATES: List[str] = ["CURRENT", "SUPERSEDED", "REOPENED", "VOIDED"]
LEAD_STATES: List[str] = ["ACTIVE", "INACTIVE"]
CLOSE_OUTCOMES: List[str] = ["CLOSED_WON", "CLOSED_LOST"]

EVENT_TYPES: List[str] = [
    "STANDING_MIRRORED",
    "CONVERTED",
    "REPLAY_RETURNED",
    "CONVERSION_MARKED_STALE",
    "CONVERSION_REBOUND",
    "OPPORTUNITY_VERSIONED",
    "CLOSE_RECORDED",
    "CLOSE_WITHDRAWN",
    "ORGANIZATION_CORRECTED",
    "CONTACT_CORRECTED",
]

ELIGIBILITY_REASONS: List[str] = [
    "ELIGIBLE",
    "QUALIFICATION_NOT_CURRENT",
    "NOT_QUALIFIED",
    "LEAD_MERGED",
    "LEAD_NOT_ACTIVE",
    "NO_STANDING",
]

OWNERS: List[Dict[str, str]] = [
    {
        "owner_user_reference": "USR-SR-01",
        "full_name": "Dana Whitfield",
        "role": "SALES_REP",
        "active": "true",
    },
    {
        "owner_user_reference": "USR-SR-02",
        "full_name": "Marco Ruiz",
        "role": "SALES_REP",
        "active": "true",
    },
    {
        "owner_user_reference": "USR-SR-03",
        "full_name": "Elena Petrov",
        "role": "SALES_REP",
        "active": "true",
    },
    {
        "owner_user_reference": "USR-SM-01",
        "full_name": "Priya Raman",
        "role": "SALES_MANAGER",
        "active": "true",
    },
]

ACTIVE_OWNER_REFS: List[str] = ["USR-SR-01", "USR-SR-02", "USR-SR-03", "USR-SM-01"]

SELLING_PERIOD: Dict[str, str] = {
    "code": "Q3_2026",
    "starts_on": "2026-07-01",
    "ends_on": "2026-09-30",
    "time_zone": "America/Los_Angeles",
}

STAGE_NEXT: Dict[str, List[str]] = {
    "QUALIFIED": list(OPEN_STAGES),
    "DEMO_SCHEDULED": list(OPEN_STAGES),
    "DEMO_COMPLETED": list(OPEN_STAGES),
    "TERMS_SUBMITTED": list(OPEN_STAGES),
    "CLOSED_WON": [],
    "CLOSED_LOST": [],
}

STAGE_ORDER: Dict[str, int] = {
    "QUALIFIED": 1,
    "DEMO_SCHEDULED": 2,
    "DEMO_COMPLETED": 3,
    "TERMS_SUBMITTED": 4,
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _now(state: "MainModel") -> str:
    return state.current_time


def _parse_instant(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _parse_calendar_date(value: str) -> Optional[date]:
    text = value.strip()
    try:
        parsed = date.fromisoformat(text)
    except (ValueError, TypeError):
        return None
    if parsed.isoformat() != text:
        return None
    return parsed


def _business_date(instant_str: str) -> date:
    return _parse_instant(instant_str).astimezone(ZoneInfo("America/Los_Angeles")).date()


def _normalize_domain(value: str) -> Optional[str]:
    text = (value or "").strip()
    if not text:
        return None
    candidate = text if "//" in text else "//" + text
    try:
        parts = urlsplit(candidate)
        host = parts.hostname or ""
    except ValueError:
        return None
    host = host.strip().lower().rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    if not host or "." not in host or " " in host:
        return None
    return host


def _name_key(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (value or "").lower())


def _email_key(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    text = value.strip().lower()
    return text or None


def _money(value: float) -> float:
    return float(Decimal(str(value)).quantize(Decimal("0.01")))


def _error(code: str, message: str, field: Optional[str] = None) -> Dict[str, object]:
    payload: Dict[str, object] = {"code": code, "message": message}
    if field is not None:
        payload["field"] = field
    return {"error": payload}


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _valid_estimate(value: object) -> Optional[Decimal]:
    if not _is_number(value):
        return None
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if not amount.is_finite() or amount <= 0:
        return None
    if amount != amount.quantize(Decimal("0.01")):
        return None
    return amount.quantize(Decimal("0.01"))


def _stage_entry(stage_code: str) -> Dict[str, object]:
    return {
        "stage_code": stage_code,
        "is_closed": stage_code in CLOSED_STAGES,
        "is_won": stage_code == "CLOSED_WON",
        "permitted_next_stages": list(STAGE_NEXT.get(stage_code, [])),
    }


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------

class MirroredQualificationStanding(BaseModel):
    lead_reference: str = Field(description="Surviving lead reference this read describes.")
    mirror_status: Literal["CURRENT", "SUPERSEDED"] = Field(
        description="CURRENT for the lead's newest mirror, SUPERSEDED for earlier reads."
    )
    qualification_reference: str = Field(description="LeadDesk qualification case reference.")
    qualification_version_number: int = Field(description="LeadDesk case version number.")
    decision: Literal["QUALIFIED", "DISQUALIFIED"] = Field(description="LeadDesk decision.")
    case_state: Literal["CURRENT", "SUPERSEDED", "REOPENED", "VOIDED"] = Field(
        description="Case state as reported by LeadDesk."
    )
    lead_state: Literal["ACTIVE", "INACTIVE"] = Field(description="Lead state as reported.")
    merged_into_lead_reference: Optional[str] = Field(
        default=None, description="Surviving lead reference when this lead merged away."
    )
    lead_lineage_version: int = Field(description="Monotonic lineage counter from LeadInbox.")
    source_campaign_code: str = Field(description="Campaign code captured at intake.")
    company_name: str = Field(description="Company name as stated on the inquiry.")
    contact_first_name: str = Field(description="Stated contact first name.")
    contact_last_name: str = Field(description="Stated contact last name.")
    contact_title: Optional[str] = Field(default=None, description="Stated contact title.")
    email: Optional[str] = Field(default=None, description="Stated contact email.")
    phone: Optional[str] = Field(default=None, description="Stated contact phone.")
    website: Optional[str] = Field(default=None, description="Stated company website.")
    city: Optional[str] = Field(default=None, description="Company city.")
    state: Optional[str] = Field(default=None, description="Company state code.")
    postal_code: Optional[str] = Field(default=None, description="Company postal code.")
    site_count: Optional[int] = Field(default=None, description="Number of sites reported.")
    replacement_timeframe_code: Optional[str] = Field(
        default=None, description="Replacement timeline code carried verbatim."
    )
    budget_band_code: Optional[str] = Field(
        default=None, description="Budget band code carried verbatim; never an estimate."
    )
    decided_at: str = Field(description="LeadDesk decision timestamp.")
    source_read_at: Optional[str] = Field(default=None, description="Timestamp of the source read.")
    mirrored_at: str = Field(description="Server timestamp of the mirror.")


class Organization(BaseModel):
    organization_reference: str = Field(description="Stable organization reference.")
    legal_name: str = Field(description="Legal name.")
    display_name: str = Field(description="Display name.")
    domain_key: Optional[str] = Field(default=None, description="Normalized website host match key.")
    website: Optional[str] = Field(default=None, description="Website as recorded.")
    industry_code: str = Field(description="Industry code from the catalog.")
    phone: Optional[str] = Field(default=None, description="Main phone.")
    billing_city: Optional[str] = Field(default=None, description="Billing city.")
    billing_state: Optional[str] = Field(default=None, description="Billing state code.")
    billing_postal_code: Optional[str] = Field(default=None, description="Billing postal code.")
    source_lead_reference: Optional[str] = Field(default=None, description="Lead that produced it.")
    source_conversion_reference: Optional[str] = Field(
        default=None, description="Conversion that produced it."
    )
    created_at: str = Field(description="Creation timestamp.")
    updated_at: str = Field(description="Last update timestamp.")


class Contact(BaseModel):
    contact_reference: str = Field(description="Stable contact reference.")
    organization_reference: str = Field(description="Owning organization reference.")
    first_name: str = Field(description="First name.")
    last_name: str = Field(description="Last name.")
    title: Optional[str] = Field(default=None, description="Job title.")
    email: Optional[str] = Field(default=None, description="Email as recorded.")
    email_key: Optional[str] = Field(default=None, description="Trimmed lower-cased email match key.")
    phone: Optional[str] = Field(default=None, description="Direct phone.")
    role_code: str = Field(description="Contact role code from the catalog.")
    is_primary: bool = Field(default=False, description="Whether this is the account's primary contact.")
    source_lead_reference: Optional[str] = Field(default=None, description="Lead that produced it.")
    created_at: str = Field(description="Creation timestamp.")
    updated_at: str = Field(description="Last update timestamp.")


class Opportunity(BaseModel):
    opportunity_reference: str = Field(description="Stable opportunity reference.")
    organization_reference: str = Field(description="Owning organization reference.")
    primary_contact_reference: Optional[str] = Field(
        default=None, description="Primary contact reference."
    )
    owner_user_reference: str = Field(description="Owning user reference.")
    name: str = Field(description="Deal name.")
    stage_code: str = Field(description="Current stage code.")
    estimated_value_usd: float = Field(description="USD estimate with two decimals.")
    currency_code: Literal["USD"] = Field(default="USD", description="Currency, always USD.")
    expected_close_date: str = Field(description="Expected close calendar date YYYY-MM-DD.")
    state: Literal["OPEN", "CLOSED"] = Field(description="Lifecycle state.")
    current_version_number: int = Field(description="Newest version number.")
    lead_reference: Optional[str] = Field(default=None, description="Lead currently bound.")
    qualification_reference: Optional[str] = Field(
        default=None, description="Qualification case the conversion rested on."
    )
    qualification_version_number: Optional[int] = Field(
        default=None, description="Qualification version the conversion rested on."
    )
    opened_at: str = Field(description="Creation timestamp.")
    stage_entered_at: str = Field(description="When the current stage was entered.")
    close_reference: Optional[str] = Field(default=None, description="Standing close reference.")
    closed_at: Optional[str] = Field(default=None, description="Close timestamp.")


class OpportunityVersion(BaseModel):
    opportunity_reference: str = Field(description="Owning opportunity reference.")
    version_number: int = Field(description="Sequential version number.")
    stage_code: str = Field(description="Stage at this version.")
    estimated_value_usd: float = Field(description="USD estimate at this version.")
    owner_user_reference: str = Field(description="Owner at this version.")
    expected_close_date: str = Field(description="Expected close date at this version.")
    version_status: Literal["CURRENT", "SUPERSEDED"] = Field(description="Version status.")
    change_reason_code: str = Field(description="Reason code for this version.")
    evidence_reference: Optional[str] = Field(default=None, description="Cited evidence.")
    recorded_at: str = Field(description="Server timestamp.")
    recorded_by: str = Field(description="Recording user reference.")
    supersedes_version_number: Optional[int] = Field(
        default=None, description="Version this one superseded."
    )


class LeadConversion(BaseModel):
    conversion_reference: str = Field(description="Stable conversion reference.")
    lead_reference: str = Field(description="Lead this conversion is bound to; unique.")
    rebound_from_lead_reference: Optional[str] = Field(
        default=None, description="Earlier lead reference when the conversion was re-bound."
    )
    qualification_reference: str = Field(description="Qualification case reference.")
    qualification_version_number: int = Field(description="Qualification version cited.")
    lead_lineage_version: int = Field(description="Lead lineage version cited.")
    organization_reference: str = Field(description="Organization produced.")
    contact_reference: str = Field(description="Contact produced.")
    opportunity_reference: str = Field(description="Opportunity produced.")
    conversion_status: Literal["CURRENT", "STALE_QUALIFICATION"] = Field(
        description="Whether the conversion still stands."
    )
    stale_reason_code: Optional[str] = Field(default=None, description="Why it went stale.")
    converted_at: str = Field(description="Conversion timestamp.")
    last_standing_check_at: str = Field(description="Last standing re-evaluation timestamp.")


class CloseStanding(BaseModel):
    close_reference: str = Field(description="Close reference reported by DealDesk.")
    opportunity_reference: str = Field(description="Closed opportunity reference.")
    opportunity_version_cited: int = Field(description="Opportunity version cited.")
    outcome: Literal["CLOSED_WON", "CLOSED_LOST"] = Field(description="Close outcome.")
    terms_version_reference: Optional[str] = Field(
        default=None, description="Approved terms version (won only)."
    )
    attended_appointment_reference: Optional[str] = Field(
        default=None, description="Attended appointment reference (won only)."
    )
    status: Literal["STANDING", "WITHDRAWN"] = Field(description="Close standing status.")
    closed_at: str = Field(description="Close timestamp.")
    note: Optional[str] = Field(default=None, description="Short note.")
    withdrawal_reason_code: Optional[str] = Field(
        default=None, description="Why the close was withdrawn."
    )
    withdrawn_at: Optional[str] = Field(default=None, description="Withdrawal timestamp.")
    reopened_stage_code: Optional[str] = Field(
        default=None, description="Open stage the deal returned to."
    )


class ConversionEvent(BaseModel):
    event_id: str = Field(description="Sequential event identifier.")
    event_type: str = Field(description="Event type from the catalog.")
    occurred_at: str = Field(description="Event timestamp.")
    lead_reference: Optional[str] = Field(default=None, description="Lead involved.")
    conversion_reference: Optional[str] = Field(default=None, description="Conversion involved.")
    opportunity_reference: Optional[str] = Field(default=None, description="Opportunity involved.")
    version_number_after: Optional[int] = Field(
        default=None, description="Opportunity version after the event."
    )
    details: Optional[str] = Field(default=None, description="Human readable detail.")


class MainModel(BaseModel):
    current_time: str = Field(
        default=CURRENT_TIME_DEFAULT, description="Authoritative ISO-8601 clock."
    )
    organizations: Dict[str, Organization] = Field(
        default_factory=dict, description="Organizations keyed by reference."
    )
    contacts: Dict[str, Contact] = Field(
        default_factory=dict, description="Contacts keyed by reference."
    )
    opportunities: Dict[str, Opportunity] = Field(
        default_factory=dict, description="Opportunities keyed by reference."
    )
    opportunity_versions: Dict[str, OpportunityVersion] = Field(
        default_factory=dict,
        description="Immutable opportunity versions keyed by '<opportunity>#<version>'.",
    )
    conversions: Dict[str, LeadConversion] = Field(
        default_factory=dict, description="Lead conversions keyed by conversion reference."
    )
    conversion_by_lead: Dict[str, str] = Field(
        default_factory=dict, description="Lead reference to conversion reference index."
    )
    standings: Dict[str, MirroredQualificationStanding] = Field(
        default_factory=dict,
        description="Mirrored standings keyed by '<lead>#<sequence>'.",
    )
    current_standing_by_lead: Dict[str, str] = Field(
        default_factory=dict, description="Lead reference to current standing key."
    )
    standing_seq: int = Field(default=0, description="Standing row counter.")
    close_standings: Dict[str, CloseStanding] = Field(
        default_factory=dict, description="Close standings keyed by '<opportunity>#<close>'."
    )
    events: Dict[str, ConversionEvent] = Field(
        default_factory=dict, description="Conversion events keyed by event id."
    )
    organization_seq: int = Field(default=1000, description="Organization id counter.")
    contact_seq: int = Field(default=2000, description="Contact id counter.")
    conversion_seq: int = Field(default=3000, description="Conversion id counter.")
    opportunity_seq: int = Field(default=4000, description="Opportunity id counter.")
    event_seq: int = Field(default=0, description="Event id counter.")


DATABASE_SCHEMA = [
    MirroredQualificationStanding,
    Organization,
    Contact,
    Opportunity,
    OpportunityVersion,
    LeadConversion,
    CloseStanding,
    ConversionEvent,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": [
        "/current_time",
        "/standings",
        "/current_standing_by_lead",
        "/standing_seq",
        "/organizations",
        "/contacts",
        "/opportunities",
        "/opportunity_versions",
        "/conversions",
        "/conversion_by_lead",
        "/close_standings",
        "/events",
        "/event_seq",
    ],
    "advance": [],
    "protected": [
        "/organizations/*/organization_reference",
        "/contacts/*/contact_reference",
        "/opportunities/*/opportunity_reference",
        "/opportunity_versions/*/version_number",
        "/opportunity_versions/*/opportunity_reference",
        "/conversions/*/conversion_reference",
        "/conversions/*/lead_reference",
        "/events/*/event_id",
    ],
    "collections": {
        "/organizations": {
            "key": "organization_reference",
            "counter": "/organization_seq",
            "counter_prefix": "ORG-",
            "counter_offset": 0,
        },
        "/contacts": {
            "key": "contact_reference",
            "counter": "/contact_seq",
            "counter_prefix": "CON-",
            "counter_offset": 0,
        },
        "/opportunities": {
            "key": "opportunity_reference",
            "counter": "/opportunity_seq",
            "counter_prefix": "OPP-",
            "counter_offset": 0,
        },
        "/conversions": {
            "key": "conversion_reference",
            "counter": "/conversion_seq",
            "counter_prefix": "CNV-",
            "counter_offset": 0,
        },
        "/events": {
            "key": "event_id",
            "counter": "/event_seq",
            "counter_prefix": "EVT-",
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants the host cannot check on Seed/Advance edits."""
    after = after or {}
    before = before or {}

    organizations = after.get("organizations", {}) or {}
    contacts = after.get("contacts", {}) or {}
    opportunities = after.get("opportunities", {}) or {}
    conversions = after.get("conversions", {}) or {}
    versions = after.get("opportunity_versions", {}) or {}

    domains: Dict[str, str] = {}
    for ref, org in organizations.items():
        if org.get("organization_reference") != ref:
            raise ValueError(
                f"organization {ref}: organization_reference must equal its key "
                f"{org.get('organization_reference')!r}."
            )
        domain = org.get("domain_key")
        if domain:
            other = domains.get(domain)
            if other is not None and other != ref:
                raise ValueError(
                    f"organization {ref}: domain_key {domain!r} already belongs to {other}; "
                    "give each organization a distinct domain_key or null."
                )
            domains[domain] = ref
        if org.get("industry_code") not in INDUSTRY_CODES:
            raise ValueError(
                f"organization {ref}: industry_code {org.get('industry_code')!r} is not in "
                f"{INDUSTRY_CODES}."
            )

    email_keys: Dict[str, str] = {}
    for ref, contact in contacts.items():
        if contact.get("contact_reference") != ref:
            raise ValueError(
                f"contact {ref}: contact_reference must equal its key "
                f"{contact.get('contact_reference')!r}."
            )
        org_ref = contact.get("organization_reference")
        if org_ref not in organizations:
            raise ValueError(
                f"contact {ref}: organization_reference {org_ref!r} does not exist; use one of "
                f"{sorted(organizations)}."
            )
        if contact.get("role_code") not in CONTACT_ROLE_CODES:
            raise ValueError(
                f"contact {ref}: role_code {contact.get('role_code')!r} is not in "
                f"{CONTACT_ROLE_CODES}."
            )
        key = contact.get("email_key")
        if key:
            composite = f"{org_ref}|{key}"
            other = email_keys.get(composite)
            if other is not None and other != ref:
                raise ValueError(
                    f"contact {ref}: email_key {key!r} is already used by contact {other} in "
                    f"organization {org_ref}; use a distinct email_key or null."
                )
            email_keys[composite] = ref

    for ref, opp in opportunities.items():
        if opp.get("opportunity_reference") != ref:
            raise ValueError(
                f"opportunity {ref}: opportunity_reference must equal its key "
                f"{opp.get('opportunity_reference')!r}."
            )
        if opp.get("organization_reference") not in organizations:
            raise ValueError(
                f"opportunity {ref}: organization_reference "
                f"{opp.get('organization_reference')!r} does not exist."
            )
        contact_ref = opp.get("primary_contact_reference")
        if contact_ref is not None:
            contact = contacts.get(contact_ref)
            if contact is None:
                raise ValueError(
                    f"opportunity {ref}: primary_contact_reference {contact_ref!r} does not exist."
                )
            if contact.get("organization_reference") != opp.get("organization_reference"):
                raise ValueError(
                    f"opportunity {ref}: primary_contact_reference {contact_ref} belongs to "
                    f"organization {contact.get('organization_reference')!r}, not "
                    f"{opp.get('organization_reference')!r}."
                )
        if opp.get("stage_code") not in STAGE_CODES:
            raise ValueError(
                f"opportunity {ref}: stage_code {opp.get('stage_code')!r} is not in {STAGE_CODES}."
            )
        if opp.get("owner_user_reference") not in ACTIVE_OWNER_REFS:
            raise ValueError(
                f"opportunity {ref}: owner_user_reference "
                f"{opp.get('owner_user_reference')!r} is not an active owner "
                f"{ACTIVE_OWNER_REFS}."
            )
        version = versions.get(f"{ref}#{opp.get('current_version_number')}")
        if version is None:
            raise ValueError(
                f"opportunity {ref}: current_version_number "
                f"{opp.get('current_version_number')!r} has no opportunity_versions row "
                f"'{ref}#<version>'; add that version row."
            )
        if version.get("stage_code") != opp.get("stage_code"):
            raise ValueError(
                f"opportunity {ref}: stage_code {opp.get('stage_code')!r} disagrees with its "
                f"current version stage {version.get('stage_code')!r}."
            )

    for ref, conversion in conversions.items():
        if conversion.get("conversion_reference") != ref:
            raise ValueError(
                f"conversion {ref}: conversion_reference must equal its key "
                f"{conversion.get('conversion_reference')!r}."
            )
        if conversion.get("organization_reference") not in organizations:
            raise ValueError(
                f"conversion {ref}: organization_reference "
                f"{conversion.get('organization_reference')!r} does not exist."
            )
        if conversion.get("contact_reference") not in contacts:
            raise ValueError(
                f"conversion {ref}: contact_reference "
                f"{conversion.get('contact_reference')!r} does not exist."
            )
        if conversion.get("opportunity_reference") not in opportunities:
            raise ValueError(
                f"conversion {ref}: opportunity_reference "
                f"{conversion.get('opportunity_reference')!r} does not exist."
            )

    index = after.get("conversion_by_lead", {}) or {}
    seen_leads: Dict[str, str] = {}
    for lead, conv_ref in index.items():
        if conv_ref not in conversions:
            raise ValueError(
                f"conversion_by_lead[{lead!r}] -> {conv_ref!r} does not exist in conversions."
            )
        bound = conversions[conv_ref].get("lead_reference")
        if bound != lead:
            raise ValueError(
                f"conversion_by_lead[{lead!r}] -> {conv_ref} but that conversion is bound to "
                f"lead {bound!r}; keep the index in step with conversions."
            )
        if lead in seen_leads:
            raise ValueError(f"lead {lead!r} is bound to two conversions; one per lead.")
        seen_leads[lead] = conv_ref


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------

class AccountBook:
    """Account-and-opportunity master for Marlow Equipment's inside-sales office."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------

    def _next_org_id(self) -> str:
        self.config.organization_seq += 1
        while f"ORG-{self.config.organization_seq}" in self.config.organizations:
            self.config.organization_seq += 1
        return f"ORG-{self.config.organization_seq}"

    def _next_contact_id(self) -> str:
        self.config.contact_seq += 1
        while f"CON-{self.config.contact_seq}" in self.config.contacts:
            self.config.contact_seq += 1
        return f"CON-{self.config.contact_seq}"

    def _next_conversion_id(self) -> str:
        self.config.conversion_seq += 1
        while f"CNV-{self.config.conversion_seq}" in self.config.conversions:
            self.config.conversion_seq += 1
        return f"CNV-{self.config.conversion_seq}"

    def _next_opportunity_id(self) -> str:
        self.config.opportunity_seq += 1
        while f"OPP-{self.config.opportunity_seq}" in self.config.opportunities:
            self.config.opportunity_seq += 1
        return f"OPP-{self.config.opportunity_seq}"

    def _append_event(
        self,
        event_type: str,
        lead_reference: Optional[str] = None,
        conversion_reference: Optional[str] = None,
        opportunity_reference: Optional[str] = None,
        version_number_after: Optional[int] = None,
        details: Optional[str] = None,
    ) -> ConversionEvent:
        self.config.event_seq += 1
        event_id = f"EVT-{self.config.event_seq:05d}"
        event = ConversionEvent(
            event_id=event_id,
            event_type=event_type,
            occurred_at=self.config.current_time,
            lead_reference=lead_reference,
            conversion_reference=conversion_reference,
            opportunity_reference=opportunity_reference,
            version_number_after=version_number_after,
            details=details,
        )
        self.config.events[event_id] = event
        return event

    def _current_standing(self, lead_reference: str) -> Optional[MirroredQualificationStanding]:
        key = self.config.current_standing_by_lead.get(lead_reference)
        if key is None:
            return None
        return self.config.standings.get(key)

    def _eligibility(self, standing: Optional[MirroredQualificationStanding]) -> Dict[str, object]:
        if standing is None:
            return {"eligible": False, "reason_code": "NO_STANDING"}
        if standing.mirror_status != "CURRENT":
            return {"eligible": False, "reason_code": "QUALIFICATION_NOT_CURRENT"}
        if standing.decision != "QUALIFIED":
            return {"eligible": False, "reason_code": "NOT_QUALIFIED"}
        if standing.case_state != "CURRENT":
            return {"eligible": False, "reason_code": "QUALIFICATION_NOT_CURRENT"}
        if standing.lead_state != "ACTIVE":
            return {"eligible": False, "reason_code": "LEAD_NOT_ACTIVE"}
        if standing.merged_into_lead_reference:
            return {"eligible": False, "reason_code": "LEAD_MERGED"}
        return {"eligible": True, "reason_code": "ELIGIBLE"}

    def _conversion_for_lead(self, lead_reference: str) -> Optional[LeadConversion]:
        ref = self.config.conversion_by_lead.get(lead_reference)
        if ref is None:
            return None
        return self.config.conversions.get(ref)

    def _versions_of(self, opportunity_reference: str) -> List[OpportunityVersion]:
        rows = [
            v
            for v in self.config.opportunity_versions.values()
            if v.opportunity_reference == opportunity_reference
        ]
        rows.sort(key=lambda v: v.version_number, reverse=True)
        return rows

    def _current_version(self, opportunity: Opportunity) -> OpportunityVersion:
        key = f"{opportunity.opportunity_reference}#{opportunity.current_version_number}"
        return self.config.opportunity_versions[key]

    def _write_version(
        self,
        opportunity: Opportunity,
        stage_code: str,
        estimated_value_usd: float,
        owner_user_reference: str,
        expected_close_date: str,
        change_reason_code: str,
        evidence_reference: Optional[str],
        recorded_by: str,
    ) -> OpportunityVersion:
        previous_number = opportunity.current_version_number
        if previous_number > 0:
            previous = self._current_version(opportunity)
            previous.version_status = "SUPERSEDED"
            self.config.opportunity_versions[
                f"{opportunity.opportunity_reference}#{previous_number}"
            ] = previous
        new_number = previous_number + 1
        version = OpportunityVersion(
            opportunity_reference=opportunity.opportunity_reference,
            version_number=new_number,
            stage_code=stage_code,
            estimated_value_usd=estimated_value_usd,
            owner_user_reference=owner_user_reference,
            expected_close_date=expected_close_date,
            version_status="CURRENT",
            change_reason_code=change_reason_code,
            evidence_reference=evidence_reference,
            recorded_at=self.config.current_time,
            recorded_by=recorded_by,
            supersedes_version_number=previous_number if previous_number > 0 else None,
        )
        self.config.opportunity_versions[
            f"{opportunity.opportunity_reference}#{new_number}"
        ] = version
        opportunity.current_version_number = new_number
        opportunity.stage_code = stage_code
        opportunity.estimated_value_usd = estimated_value_usd
        opportunity.owner_user_reference = owner_user_reference
        opportunity.expected_close_date = expected_close_date
        self.config.opportunities[opportunity.opportunity_reference] = opportunity
        return version

    def _standing_payload(self, standing: MirroredQualificationStanding) -> Dict[str, object]:
        return standing.model_dump()

    def _organization_payload(self, org: Organization) -> Dict[str, object]:
        return org.model_dump()

    def _contact_payload(self, contact: Contact) -> Dict[str, object]:
        return contact.model_dump()

    def _opportunity_payload(self, opp: Opportunity) -> Dict[str, object]:
        return opp.model_dump()

    def _version_payload(self, version: OpportunityVersion) -> Dict[str, object]:
        data = version.model_dump()
        data.pop("opportunity_reference", None)
        data.pop("recorded_by", None)
        return data

    def _conversion_payload(self, conversion: LeadConversion) -> Dict[str, object]:
        return conversion.model_dump()

    def _close_payload(self, close: CloseStanding) -> Dict[str, object]:
        data = close.model_dump()
        data.pop("opportunity_reference", None)
        return data

    def _conversion_status_of(self, opportunity_reference: str) -> Dict[str, Optional[str]]:
        for conversion in self.config.conversions.values():
            if conversion.opportunity_reference == opportunity_reference:
                return {
                    "conversion_reference": conversion.conversion_reference,
                    "conversion_status": conversion.conversion_status,
                    "stale_reason_code": conversion.stale_reason_code,
                }
        return {
            "conversion_reference": None,
            "conversion_status": None,
            "stale_reason_code": None,
        }

    # -- reference data -----------------------------------------------------

    @tool
    def get_reference_data(self) -> dict:
        """Returns the closed catalogs every AccountBook write must cite.

        Supplies stage codes with their open/closed and won flags plus permitted next
        stages, the change reason codes, industry codes, contact role codes, the active
        owner users and the current selling period. Takes no input and changes nothing.

        Returns:
            dict: stage_codes, change_reason_codes, industry_codes, contact_role_codes,
            owners (owner_user_reference, full_name, role, active) and selling_period.
        """
        owners = [
            {
                "owner_user_reference": row["owner_user_reference"],
                "full_name": row["full_name"],
                "role": row["role"],
                "active": row["active"] == "true",
            }
            for row in OWNERS
        ]
        return {
            "stage_codes": [_stage_entry(code) for code in STAGE_CODES],
            "change_reason_codes": list(CHANGE_REASON_CODES),
            "industry_codes": list(INDUSTRY_CODES),
            "contact_role_codes": list(CONTACT_ROLE_CODES),
            "owners": owners,
            "selling_period": dict(SELLING_PERIOD),
        }

    @tool
    def match_organization(
        self,
        website: Optional[str] = None,
        domain_key: Optional[str] = None,
        company_name: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> dict:
        """Duplicate check run before converting: matches a company domain or name on file.

        Args:
            website: Website to normalize into a domain_key, e.g.
                "https://www.harborandvine.com/locations".
            domain_key: Already-normalized match key, e.g. "harborandvine.com".
            company_name: Company name for advisory normalized-name candidates only.
            limit: Maximum matches to return, 1-50; defaults to 10.

        Returns:
            dict: total plus matches, each with organization_reference, legal_name,
            domain_key, matched_on (DOMAIN_EXACT or NAME_NORMALIZED),
            open_opportunity_count and the contacts on file.
        """
        if limit is None:
            limit = 10
        if not _is_int(limit) or limit < 1 or limit > 50:
            return _error("INVALID_SEARCH", "limit must be an integer from 1 to 50.", "limit")

        wanted_domain: Optional[str] = None
        if domain_key is not None and isinstance(domain_key, str) and domain_key.strip():
            wanted_domain = _normalize_domain(domain_key) or domain_key.strip().lower()
        elif website is not None and isinstance(website, str) and website.strip():
            wanted_domain = _normalize_domain(website)
            if wanted_domain is None:
                return _error(
                    "INVALID_SEARCH",
                    f"website {website!r} has no usable host to normalize into a domain_key.",
                    "website",
                )
        wanted_name = (
            _name_key(company_name)
            if isinstance(company_name, str) and company_name.strip()
            else None
        )
        if wanted_domain is None and wanted_name is None:
            return _error(
                "INVALID_SEARCH",
                "Supply at least one of website, domain_key or company_name.",
                "website",
            )

        matches: List[Dict[str, object]] = []
        for org in self.config.organizations.values():
            matched_on: Optional[str] = None
            if wanted_domain is not None and org.domain_key == wanted_domain:
                matched_on = "DOMAIN_EXACT"
            elif wanted_name is not None and _name_key(org.legal_name) == wanted_name:
                matched_on = "NAME_NORMALIZED"
            if matched_on is None:
                continue
            open_count = sum(
                1
                for opp in self.config.opportunities.values()
                if opp.organization_reference == org.organization_reference and opp.state == "OPEN"
            )
            contacts = [
                {
                    "contact_reference": c.contact_reference,
                    "first_name": c.first_name,
                    "last_name": c.last_name,
                    "email": c.email,
                    "role_code": c.role_code,
                }
                for c in sorted(
                    self.config.contacts.values(), key=lambda c: c.contact_reference
                )
                if c.organization_reference == org.organization_reference
            ]
            matches.append(
                {
                    "organization_reference": org.organization_reference,
                    "legal_name": org.legal_name,
                    "domain_key": org.domain_key,
                    "matched_on": matched_on,
                    "open_opportunity_count": open_count,
                    "contacts": contacts,
                }
            )

        matches.sort(key=lambda m: (0 if m["matched_on"] == "DOMAIN_EXACT" else 1, m["legal_name"]))
        return {"total": len(matches), "matches": matches[:limit]}

    # -- standing mirror ----------------------------------------------------

    @tool
    def record_qualification_standing(
        self,
        lead_reference: str,
        qualification_reference: str,
        qualification_version_number: int,
        decision: str,
        case_state: str,
        lead_state: str,
        lead_lineage_version: int,
        source_campaign_code: str,
        company_name: str,
        contact_first_name: str,
        contact_last_name: str,
        decided_at: str,
        merged_into_lead_reference: Optional[str] = None,
        contact_title: Optional[str] = None,
        email: Optional[str] = None,
        phone: Optional[str] = None,
        website: Optional[str] = None,
        city: Optional[str] = None,
        state: Optional[str] = None,
        postal_code: Optional[str] = None,
        site_count: Optional[int] = None,
        replacement_timeframe_code: Optional[str] = None,
        budget_band_code: Optional[str] = None,
    ) -> dict:
        """Mirrors the standing LeadDesk reports for a lead and re-evaluates its conversion.

        Appends a new standing row, supersedes the lead's earlier rows and appends a
        STANDING_MIRRORED event. A bound conversion whose lead is no longer eligible is
        marked STALE_QUALIFICATION; a stale one that is eligible again returns to CURRENT
        with its qualification basis refreshed. Peer codes are stored exactly as supplied.

        Args:
            lead_reference: Surviving LeadInbox lead reference, e.g. "LEAD-4471".
            qualification_reference: LeadDesk qualification case reference, e.g. "QUAL-8821".
            qualification_version_number: LeadDesk version number for that case; convert_lead
                must cite this exact number.
            decision: QUALIFIED or DISQUALIFIED.
            case_state: CURRENT, SUPERSEDED, REOPENED or VOIDED as reported by LeadDesk.
            lead_state: ACTIVE or INACTIVE as reported by LeadDesk.
            lead_lineage_version: Monotonic lineage counter from LeadInbox; must not be lower
                than the value already mirrored for this lead.
            source_campaign_code: Campaign code captured at intake, stored verbatim.
            company_name: Company name as stated on the inquiry.
            contact_first_name: Stated contact first name.
            contact_last_name: Stated contact last name.
            decided_at: LeadDesk decision timestamp, ISO-8601 UTC, not later than current_time.
            merged_into_lead_reference: Surviving lead reference when LeadDesk reports this lead
                merged away; omit or null otherwise.
            contact_title: Stated contact title, or null.
            email: Stated contact email, or null.
            phone: Stated contact phone, or null.
            website: Stated company website, or null.
            city: Company city, or null.
            state: Company state code, or null.
            postal_code: Company postal code, or null.
            site_count: Number of sites reported, stored verbatim, or null.
            replacement_timeframe_code: Replacement timeline code carried verbatim, or null.
            budget_band_code: Budget band code carried verbatim, or null; never an estimate.

        Returns:
            dict: standing, eligibility (eligible, reason_code) and conversions_reevaluated,
            each with conversion_reference, conversion_status and stale_reason_code.
        """
        text_fields = {
            "lead_reference": lead_reference,
            "qualification_reference": qualification_reference,
            "source_campaign_code": source_campaign_code,
            "company_name": company_name,
            "contact_first_name": contact_first_name,
            "contact_last_name": contact_last_name,
            "decided_at": decided_at,
        }
        for name, value in text_fields.items():
            if not isinstance(value, str) or not value.strip():
                return _error("INVALID_STANDING", f"{name} is required and must be text.", name)
        for name, value in (
            ("qualification_version_number", qualification_version_number),
            ("lead_lineage_version", lead_lineage_version),
        ):
            if not _is_int(value) or value < 1:
                return _error(
                    "INVALID_STANDING", f"{name} must be a positive integer.", name
                )
        if decision not in DECISIONS:
            return _error(
                "INVALID_DECISION",
                f"decision {decision!r} is not one of {DECISIONS}.",
                "decision",
            )
        if case_state not in CASE_STATES:
            return _error(
                "INVALID_CASE_STATE",
                f"case_state {case_state!r} is not one of {CASE_STATES}.",
                "case_state",
            )
        if lead_state not in LEAD_STATES:
            return _error(
                "INVALID_LEAD_STATE",
                f"lead_state {lead_state!r} is not one of {LEAD_STATES}.",
                "lead_state",
            )
        if merged_into_lead_reference is not None and not isinstance(
            merged_into_lead_reference, str
        ):
            return _error(
                "INVALID_STANDING",
                "merged_into_lead_reference must be text or null.",
                "merged_into_lead_reference",
            )
        if merged_into_lead_reference is not None and not merged_into_lead_reference.strip():
            merged_into_lead_reference = None
        if site_count is not None:
            if not _is_int(site_count) or site_count < 0:
                return _error(
                    "INVALID_STANDING", "site_count must be a non-negative integer or null.",
                    "site_count",
                )
        for name, value in (
            ("contact_title", contact_title),
            ("email", email),
            ("phone", phone),
            ("website", website),
            ("city", city),
            ("state", state),
            ("postal_code", postal_code),
            ("replacement_timeframe_code", replacement_timeframe_code),
            ("budget_band_code", budget_band_code),
        ):
            if value is not None and not isinstance(value, str):
                return _error("INVALID_STANDING", f"{name} must be text or null.", name)

        try:
            decided_instant = _parse_instant(decided_at)
        except (ValueError, TypeError):
            return _error(
                "INVALID_DECIDED_AT",
                f"decided_at {decided_at!r} is not an ISO-8601 instant.",
                "decided_at",
            )
        try:
            now_instant = _parse_instant(self.config.current_time)
        except (ValueError, TypeError):
            return _error("INVALID_CLOCK", "current_time is not an ISO-8601 instant.")
        if decided_instant > now_instant:
            return _error(
                "INVALID_DECIDED_AT",
                f"decided_at {decided_at} is later than the current time "
                f"{self.config.current_time}.",
                "decided_at",
            )

        previous_rows = [
            row
            for row in self.config.standings.values()
            if row.lead_reference == lead_reference
        ]
        previous_rows.sort(key=lambda r: r.mirrored_at)
        prior = self._current_standing(lead_reference)
        if prior is not None and lead_lineage_version < prior.lead_lineage_version:
            return _error(
                "STALE_SOURCE_READ",
                f"lead_lineage_version {lead_lineage_version} is lower than the lineage "
                f"version {prior.lead_lineage_version} already mirrored for this lead.",
                "lead_lineage_version",
            )
        for row in previous_rows:
            if row.qualification_reference != qualification_reference:
                continue
            if qualification_version_number < row.qualification_version_number:
                return _error(
                    "STALE_SOURCE_READ",
                    f"qualification_version_number {qualification_version_number} is lower "
                    f"than version {row.qualification_version_number} already mirrored for "
                    f"case {qualification_reference}.",
                    "qualification_version_number",
                )
            try:
                row_instant = _parse_instant(row.decided_at)
            except (ValueError, TypeError):
                row_instant = None
            if row_instant is not None and decided_instant < row_instant:
                return _error(
                    "STALE_SOURCE_READ",
                    f"decided_at {decided_at} precedes {row.decided_at} already mirrored for "
                    f"case {qualification_reference}.",
                    "decided_at",
                )

        standing = MirroredQualificationStanding(
            lead_reference=lead_reference,
            mirror_status="CURRENT",
            qualification_reference=qualification_reference,
            qualification_version_number=qualification_version_number,
            decision=decision,
            case_state=case_state,
            lead_state=lead_state,
            merged_into_lead_reference=merged_into_lead_reference,
            lead_lineage_version=lead_lineage_version,
            source_campaign_code=source_campaign_code,
            company_name=company_name,
            contact_first_name=contact_first_name,
            contact_last_name=contact_last_name,
            contact_title=contact_title,
            email=email,
            phone=phone,
            website=website,
            city=city,
            state=state,
            postal_code=postal_code,
            site_count=site_count,
            replacement_timeframe_code=replacement_timeframe_code,
            budget_band_code=budget_band_code,
            decided_at=decided_at,
            source_read_at=decided_at,
            mirrored_at=self.config.current_time,
        )
        for row in previous_rows:
            row.mirror_status = "SUPERSEDED"
        self.config.standing_seq += 1
        key = f"{lead_reference}#{self.config.standing_seq}"
        self.config.standings[key] = standing
        self.config.current_standing_by_lead[lead_reference] = key

        eligibility = self._eligibility(standing)
        reevaluated: List[Dict[str, object]] = []
        conversion = self._conversion_for_lead(lead_reference)
        if conversion is not None:
            before_status = conversion.conversion_status
            before_reason = conversion.stale_reason_code
            if eligibility["eligible"]:
                conversion.conversion_status = "CURRENT"
                conversion.stale_reason_code = None
                conversion.qualification_reference = standing.qualification_reference
                conversion.qualification_version_number = standing.qualification_version_number
                conversion.lead_lineage_version = standing.lead_lineage_version
                conversion.last_standing_check_at = self.config.current_time
                self.config.conversions[conversion.conversion_reference] = conversion
                opportunity = self.config.opportunities.get(conversion.opportunity_reference)
                if opportunity is not None:
                    opportunity.qualification_reference = standing.qualification_reference
                    opportunity.qualification_version_number = (
                        standing.qualification_version_number
                    )
                    self.config.opportunities[opportunity.opportunity_reference] = opportunity
            else:
                reason = str(eligibility["reason_code"])
                conversion.conversion_status = "STALE_QUALIFICATION"
                conversion.stale_reason_code = reason
                conversion.last_standing_check_at = self.config.current_time
                self.config.conversions[conversion.conversion_reference] = conversion
            if (
                conversion.conversion_status != before_status
                or conversion.stale_reason_code != before_reason
            ):
                reevaluated.append(
                    {
                        "conversion_reference": conversion.conversion_reference,
                        "conversion_status": conversion.conversion_status,
                        "stale_reason_code": conversion.stale_reason_code,
                    }
                )
                if conversion.conversion_status == "STALE_QUALIFICATION":
                    self._append_event(
                        "CONVERSION_MARKED_STALE",
                        lead_reference=lead_reference,
                        conversion_reference=conversion.conversion_reference,
                        opportunity_reference=conversion.opportunity_reference,
                        details=f"Standing read no longer eligible: {conversion.stale_reason_code}.",
                    )

        self._append_event(
            "STANDING_MIRRORED",
            lead_reference=lead_reference,
            conversion_reference=conversion.conversion_reference if conversion else None,
            details=(
                f"Mirrored {qualification_reference} v{qualification_version_number} "
                f"({decision}, case {case_state}, lead {lead_state})."
            ),
        )
        return {
            "standing": self._standing_payload(standing),
            "eligibility": eligibility,
            "conversions_reevaluated": reevaluated,
        }

    @tool
    def get_qualification_standing(self, lead_reference: str) -> dict:
        """Shows the mirrored LeadDesk standing for a lead plus AccountBook's own verdict.

        Args:
            lead_reference: Surviving LeadInbox lead reference, e.g. "LEAD-4471", as reported
                by LeadDesk's standing read.

        Returns:
            dict: lead_reference, standing (null when none was ever mirrored), eligibility
            with eligible and reason_code, and any conversion already bound to that lead.
        """
        if not isinstance(lead_reference, str) or not lead_reference.strip():
            return _error(
                "INVALID_LOOKUP", "lead_reference is required and must be text.",
                "lead_reference",
            )
        standing = self._current_standing(lead_reference)
        eligibility = self._eligibility(standing)
        conversion = self._conversion_for_lead(lead_reference)
        return {
            "lead_reference": lead_reference,
            "standing": self._standing_payload(standing) if standing is not None else None,
            "eligibility": eligibility,
            "conversion": self._conversion_payload(conversion) if conversion else None,
        }

    # -- conversion ---------------------------------------------------------

    @tool
    def convert_lead(
        self,
        lead_reference: str,
        qualification_reference: str,
        qualification_version_number: int,
        contact_role_code: str,
        opportunity_name: str,
        owner_user_reference: str,
        estimated_value_usd: float,
        expected_close_date: str,
        organization_reference: Optional[str] = None,
        legal_name: Optional[str] = None,
        industry_code: Optional[str] = None,
        organization_phone: Optional[str] = None,
        stage_code: Optional[str] = None,
    ) -> dict:
        """Converts a standing qualified lead into one organization, contact and opportunity.

        The lead's newest mirrored standing must be eligible and the cited qualification
        reference and version must match it. An existing conversion for the lead replays
        the same three references and writes no version; different values are refused so
        the caller uses revise_opportunity. Otherwise the organization is reused on an exact
        domain_key match or created, the contact is reused on email_key within that
        organization or created, and opportunity version 1 is written.

        Args:
            lead_reference: Surviving lead reference from LeadInbox; the conversion is unique
                on it.
            qualification_reference: Qualification case reference from
                get_qualification_standing.
            qualification_version_number: Qualification version from
                get_qualification_standing; must equal the standing's current version.
            contact_role_code: OWNER, GENERAL_MANAGER, OPERATIONS_MANAGER,
                PURCHASING_MANAGER, FACILITIES_MANAGER, EXECUTIVE_CHEF or OTHER.
            opportunity_name: Deal name, e.g. "Harbor & Vine - kitchen replacement".
            owner_user_reference: Active sales rep or sales manager from get_reference_data.
            estimated_value_usd: Rep's USD estimate, positive with at most two decimals.
            expected_close_date: Expected close date YYYY-MM-DD in America/Los_Angeles, not
                before the conversion date.
            organization_reference: Explicit organization to reuse when the domain match is
                ambiguous or deliberately chosen.
            legal_name: Legal name for a newly created organization; defaults to the
                standing's company name.
            industry_code: Industry code for a newly created organization; defaults to OTHER.
            organization_phone: Main phone for a newly created organization; defaults to the
                standing's phone.
            stage_code: Open starting stage; defaults to QUALIFIED.

        Returns:
            dict: conversion_reference, result (CREATED, REPLAYED or REBOUND), replayed,
            rebound, the organization, contact and opportunity references, the opportunity
            version number and the opportunity summary.
        """
        for name, value in (
            ("lead_reference", lead_reference),
            ("qualification_reference", qualification_reference),
            ("opportunity_name", opportunity_name),
            ("owner_user_reference", owner_user_reference),
            ("expected_close_date", expected_close_date),
        ):
            if not isinstance(value, str) or not value.strip():
                return _error("INVALID_CONVERSION", f"{name} is required and must be text.", name)
        if not _is_int(qualification_version_number) or qualification_version_number < 1:
            return _error(
                "INVALID_CONVERSION",
                "qualification_version_number must be a positive integer.",
                "qualification_version_number",
            )
        if contact_role_code not in CONTACT_ROLE_CODES:
            return _error(
                "INVALID_CONTACT_ROLE",
                f"contact_role_code {contact_role_code!r} is not in {CONTACT_ROLE_CODES}.",
                "contact_role_code",
            )
        industry = industry_code if industry_code is not None else "OTHER"
        if industry not in INDUSTRY_CODES:
            return _error(
                "INVALID_INDUSTRY",
                f"industry_code {industry!r} is not in {INDUSTRY_CODES}.",
                "industry_code",
            )
        amount = _valid_estimate(estimated_value_usd)
        if amount is None:
            return _error(
                "INVALID_ESTIMATE",
                "estimated_value_usd must be a positive USD amount with at most two decimals.",
                "estimated_value_usd",
            )
        close_date = _parse_calendar_date(expected_close_date)
        if close_date is None:
            return _error(
                "INVALID_EXPECTED_CLOSE_DATE",
                f"expected_close_date {expected_close_date!r} is not a YYYY-MM-DD calendar date.",
                "expected_close_date",
            )
        today = _business_date(self.config.current_time)
        if close_date < today:
            return _error(
                "INVALID_EXPECTED_CLOSE_DATE",
                f"expected_close_date {expected_close_date} precedes the conversion date "
                f"{today.isoformat()}.",
                "expected_close_date",
            )
        stage_supplied = stage_code is not None
        stage = stage_code if stage_supplied else "QUALIFIED"
        if not isinstance(stage, str) or stage not in OPEN_STAGES:
            return _error(
                "INVALID_STAGE",
                f"stage_code {stage!r} is not an open stage {OPEN_STAGES}.",
                "stage_code",
            )
        if owner_user_reference not in ACTIVE_OWNER_REFS:
            return _error(
                "INVALID_OWNER",
                f"owner_user_reference {owner_user_reference!r} is not an active owner "
                f"{ACTIVE_OWNER_REFS}.",
                "owner_user_reference",
            )
        for name, value in (
            ("legal_name", legal_name),
            ("organization_phone", organization_phone),
            ("organization_reference", organization_reference),
        ):
            if value is not None and not isinstance(value, str):
                return _error("INVALID_CONVERSION", f"{name} must be text.", name)

        standing = self._current_standing(lead_reference)
        if standing is None:
            return _error(
                "NO_STANDING",
                f"No qualification standing has been mirrored for lead {lead_reference}.",
                "lead_reference",
            )
        eligibility = self._eligibility(standing)
        if not eligibility["eligible"]:
            reason = str(eligibility["reason_code"])
            return _error(
                reason,
                f"Lead {lead_reference} is not convertible: {reason}.",
                "lead_reference",
            )
        if (
            standing.qualification_reference != qualification_reference
            or standing.qualification_version_number != qualification_version_number
        ):
            return _error(
                "QUALIFICATION_VERSION_MISMATCH",
                f"Standing for {lead_reference} is {standing.qualification_reference} "
                f"v{standing.qualification_version_number}; cite that reference and version.",
                "qualification_version_number",
            )

        now = self.config.current_time
        existing = self._conversion_for_lead(lead_reference)
        if existing is not None:
            opportunity = self.config.opportunities[existing.opportunity_reference]
            differing: List[str] = []
            if organization_reference is not None and (
                organization_reference != opportunity.organization_reference
            ):
                differing.append("organization_reference")
            if opportunity_name != opportunity.name:
                differing.append("opportunity_name")
            if owner_user_reference != opportunity.owner_user_reference:
                differing.append("owner_user_reference")
            if _money(float(amount)) != opportunity.estimated_value_usd:
                differing.append("estimated_value_usd")
            if expected_close_date != opportunity.expected_close_date:
                differing.append("expected_close_date")
            if stage_supplied and stage != opportunity.stage_code:
                differing.append("stage_code")
            if differing:
                return _error(
                    "CONVERSION_ALREADY_EXISTS",
                    f"Lead {lead_reference} is already converted to "
                    f"{existing.conversion_reference} with different "
                    f"{', '.join(differing)}; use revise_opportunity for those changes.",
                    differing[0],
                )
            if existing.conversion_status != "CURRENT":
                existing.conversion_status = "CURRENT"
                existing.stale_reason_code = None
                existing.qualification_reference = standing.qualification_reference
                existing.qualification_version_number = standing.qualification_version_number
                existing.lead_lineage_version = standing.lead_lineage_version
                existing.last_standing_check_at = now
                self.config.conversions[existing.conversion_reference] = existing
            self._append_event(
                "REPLAY_RETURNED",
                lead_reference=lead_reference,
                conversion_reference=existing.conversion_reference,
                opportunity_reference=existing.opportunity_reference,
                version_number_after=opportunity.current_version_number,
                details=f"Replay returned conversion {existing.conversion_reference}.",
            )
            return {
                "conversion_reference": existing.conversion_reference,
                "result": "REPLAYED",
                "replayed": True,
                "rebound": False,
                "lead_reference": lead_reference,
                "organization_reference": opportunity.organization_reference,
                "organization_created": False,
                "contact_reference": existing.contact_reference,
                "contact_created": False,
                "opportunity_reference": opportunity.opportunity_reference,
                "opportunity_version_number": opportunity.current_version_number,
                "opportunity": {
                    "stage_code": opportunity.stage_code,
                    "estimated_value_usd": opportunity.estimated_value_usd,
                    "currency_code": opportunity.currency_code,
                    "owner_user_reference": opportunity.owner_user_reference,
                    "expected_close_date": opportunity.expected_close_date,
                    "state": opportunity.state,
                },
                "converted_at": existing.converted_at,
            }

        domain = _normalize_domain(standing.website) if standing.website else None
        email_key = _email_key(standing.email)

        # Re-bind an existing stale conversion for the same account and person.
        if domain is not None and email_key is not None:
            candidates: List[LeadConversion] = []
            for conversion in self.config.conversions.values():
                if conversion.conversion_status != "STALE_QUALIFICATION":
                    continue
                if conversion.lead_reference == lead_reference:
                    continue
                org = self.config.organizations.get(conversion.organization_reference)
                person = self.config.contacts.get(conversion.contact_reference)
                if org is None or person is None:
                    continue
                if org.domain_key == domain and person.email_key == email_key:
                    candidates.append(conversion)
            if len(candidates) > 1:
                return _error(
                    "AMBIGUOUS_ORGANIZATION_MATCH",
                    f"{len(candidates)} stale conversions match domain_key {domain} and email "
                    f"{email_key}; correct the duplicate accounts before converting.",
                    "organization_reference",
                )
            if len(candidates) == 1:
                conversion = candidates[0]
                old_lead = conversion.lead_reference
                self.config.conversion_by_lead.pop(old_lead, None)
                self.config.conversion_by_lead[lead_reference] = conversion.conversion_reference
                conversion.lead_reference = lead_reference
                conversion.rebound_from_lead_reference = old_lead
                conversion.qualification_reference = standing.qualification_reference
                conversion.qualification_version_number = standing.qualification_version_number
                conversion.lead_lineage_version = standing.lead_lineage_version
                conversion.conversion_status = "CURRENT"
                conversion.stale_reason_code = None
                conversion.last_standing_check_at = now
                self.config.conversions[conversion.conversion_reference] = conversion
                opportunity = self.config.opportunities[conversion.opportunity_reference]
                opportunity.lead_reference = lead_reference
                opportunity.qualification_reference = standing.qualification_reference
                opportunity.qualification_version_number = standing.qualification_version_number
                if opportunity_name != opportunity.name:
                    opportunity.name = opportunity_name
                self.config.opportunities[opportunity.opportunity_reference] = opportunity
                version = self._write_version(
                    opportunity,
                    stage_code=stage,
                    estimated_value_usd=_money(float(amount)),
                    owner_user_reference=owner_user_reference,
                    expected_close_date=expected_close_date,
                    change_reason_code="QUALIFICATION_REBOUND",
                    evidence_reference=standing.qualification_reference,
                    recorded_by=owner_user_reference,
                )
                self._append_event(
                    "CONVERSION_REBOUND",
                    lead_reference=lead_reference,
                    conversion_reference=conversion.conversion_reference,
                    opportunity_reference=opportunity.opportunity_reference,
                    version_number_after=version.version_number,
                    details=(
                        f"Re-bound from {old_lead} to {lead_reference} on "
                        f"{standing.qualification_reference} "
                        f"v{standing.qualification_version_number}."
                    ),
                )
                return {
                    "conversion_reference": conversion.conversion_reference,
                    "result": "REBOUND",
                    "replayed": False,
                    "rebound": True,
                    "lead_reference": lead_reference,
                    "organization_reference": conversion.organization_reference,
                    "organization_created": False,
                    "contact_reference": conversion.contact_reference,
                    "contact_created": False,
                    "opportunity_reference": opportunity.opportunity_reference,
                    "opportunity_version_number": version.version_number,
                    "opportunity": {
                        "stage_code": opportunity.stage_code,
                        "estimated_value_usd": opportunity.estimated_value_usd,
                        "currency_code": opportunity.currency_code,
                        "owner_user_reference": opportunity.owner_user_reference,
                        "expected_close_date": opportunity.expected_close_date,
                        "state": opportunity.state,
                    },
                    "converted_at": conversion.converted_at,
                }

        organization: Optional[Organization] = None
        if organization_reference is not None:
            organization = self.config.organizations.get(organization_reference)
            if organization is None:
                return _error(
                    "ORGANIZATION_NOT_FOUND",
                    f"No organization matches {organization_reference}.",
                    "organization_reference",
                )
            if domain is not None and organization.domain_key != domain:
                return _error(
                    "ORGANIZATION_DOMAIN_MISMATCH",
                    f"organization {organization_reference} has domain_key "
                    f"{organization.domain_key!r}, not {domain!r}.",
                    "organization_reference",
                )
        else:
            domain_matches = [
                org
                for org in sorted(
                    self.config.organizations.values(),
                    key=lambda o: o.organization_reference,
                )
                if domain is not None and org.domain_key == domain
            ]
            if len(domain_matches) > 1:
                return _error(
                    "AMBIGUOUS_ORGANIZATION_MATCH",
                    f"{len(domain_matches)} organizations match domain_key {domain}; name "
                    "organization_reference to convert.",
                    "organization_reference",
                )
            if len(domain_matches) == 1:
                organization = domain_matches[0]

        conversion_reference = self._next_conversion_id()
        organization_created = False
        if organization is None:
            organization_reference_new = self._next_org_id()
            chosen_name = (
                legal_name.strip()
                if isinstance(legal_name, str) and legal_name.strip()
                else standing.company_name
            )
            organization = Organization(
                organization_reference=organization_reference_new,
                legal_name=chosen_name,
                display_name=chosen_name,
                domain_key=domain,
                website=standing.website,
                industry_code=industry,
                phone=(
                    organization_phone
                    if organization_phone is not None
                    else standing.phone
                ),
                billing_city=standing.city,
                billing_state=standing.state,
                billing_postal_code=standing.postal_code,
                source_lead_reference=lead_reference,
                source_conversion_reference=conversion_reference,
                created_at=now,
                updated_at=now,
            )
            self.config.organizations[organization.organization_reference] = organization
            organization_created = True

        contact: Optional[Contact] = None
        if email_key is not None:
            for candidate in sorted(
                self.config.contacts.values(), key=lambda c: c.contact_reference
            ):
                if (
                    candidate.organization_reference == organization.organization_reference
                    and candidate.email_key == email_key
                ):
                    contact = candidate
                    break
        contact_created = False
        if contact is None:
            contact_reference_new = self._next_contact_id()
            contact = Contact(
                contact_reference=contact_reference_new,
                organization_reference=organization.organization_reference,
                first_name=standing.contact_first_name,
                last_name=standing.contact_last_name,
                title=standing.contact_title,
                email=standing.email,
                email_key=email_key,
                phone=standing.phone,
                role_code=contact_role_code,
                is_primary=True,
                source_lead_reference=lead_reference,
                created_at=now,
                updated_at=now,
            )
            self.config.contacts[contact.contact_reference] = contact
            contact_created = True

        opportunity_reference = self._next_opportunity_id()
        opportunity = Opportunity(
            opportunity_reference=opportunity_reference,
            organization_reference=organization.organization_reference,
            primary_contact_reference=contact.contact_reference,
            owner_user_reference=owner_user_reference,
            name=opportunity_name,
            stage_code=stage,
            estimated_value_usd=_money(float(amount)),
            currency_code="USD",
            expected_close_date=expected_close_date,
            state="OPEN",
            current_version_number=0,
            lead_reference=lead_reference,
            qualification_reference=standing.qualification_reference,
            qualification_version_number=standing.qualification_version_number,
            opened_at=now,
            stage_entered_at=now,
            close_reference=None,
            closed_at=None,
        )
        self.config.opportunities[opportunity_reference] = opportunity
        version = self._write_version(
            opportunity,
            stage_code=stage,
            estimated_value_usd=_money(float(amount)),
            owner_user_reference=owner_user_reference,
            expected_close_date=expected_close_date,
            change_reason_code="NEW_CONVERSION",
            evidence_reference=conversion_reference,
            recorded_by=owner_user_reference,
        )

        conversion = LeadConversion(
            conversion_reference=conversion_reference,
            lead_reference=lead_reference,
            rebound_from_lead_reference=None,
            qualification_reference=standing.qualification_reference,
            qualification_version_number=standing.qualification_version_number,
            lead_lineage_version=standing.lead_lineage_version,
            organization_reference=organization.organization_reference,
            contact_reference=contact.contact_reference,
            opportunity_reference=opportunity_reference,
            conversion_status="CURRENT",
            stale_reason_code=None,
            converted_at=now,
            last_standing_check_at=now,
        )
        self.config.conversions[conversion_reference] = conversion
        self.config.conversion_by_lead[lead_reference] = conversion_reference
        self._append_event(
            "CONVERTED",
            lead_reference=lead_reference,
            conversion_reference=conversion_reference,
            opportunity_reference=opportunity_reference,
            version_number_after=version.version_number,
            details=(
                f"Converted {lead_reference} to {organization.organization_reference} / "
                f"{contact.contact_reference} / {opportunity_reference}."
            ),
        )
        return {
            "conversion_reference": conversion_reference,
            "result": "CREATED",
            "replayed": False,
            "rebound": False,
            "lead_reference": lead_reference,
            "organization_reference": organization.organization_reference,
            "organization_created": organization_created,
            "contact_reference": contact.contact_reference,
            "contact_created": contact_created,
            "opportunity_reference": opportunity_reference,
            "opportunity_version_number": version.version_number,
            "opportunity": {
                "stage_code": opportunity.stage_code,
                "estimated_value_usd": opportunity.estimated_value_usd,
                "currency_code": opportunity.currency_code,
                "owner_user_reference": opportunity.owner_user_reference,
                "expected_close_date": opportunity.expected_close_date,
                "state": opportunity.state,
            },
            "converted_at": now,
        }

    @tool
    def revise_opportunity(
        self,
        opportunity_reference: str,
        base_version_number: int,
        change_reason_code: str,
        stage_code: Optional[str] = None,
        estimated_value_usd: Optional[float] = None,
        owner_user_reference: Optional[str] = None,
        expected_close_date: Optional[str] = None,
        evidence_reference: Optional[str] = None,
    ) -> dict:
        """Writes a stage, estimate, owner or expected-close change as the next version.

        The base version must equal the opportunity's current version, the opportunity must
        be OPEN and its bound conversion CURRENT. The previous version is marked SUPERSEDED
        and never edited; closing happens only through record_close_standing.

        Args:
            opportunity_reference: Opportunity to revise, from convert_lead or
                list_opportunities.
            base_version_number: Version the operator believes is current; must equal
                current_version_number or the call is refused.
            change_reason_code: ESTIMATE_UPDATED, OWNER_CHANGED, EXPECTED_CLOSE_UPDATED,
                STAGE_ADVANCED, STAGE_REGRESSED or CORRECTION.
            stage_code: New open stage: QUALIFIED, DEMO_SCHEDULED, DEMO_COMPLETED or
                TERMS_SUBMITTED; omit to leave unchanged.
            estimated_value_usd: Replacement USD estimate, positive with at most two
                decimals; omit to leave unchanged.
            owner_user_reference: Replacement active sales rep or sales manager; omit to
                leave unchanged.
            expected_close_date: Replacement expected close date YYYY-MM-DD in
                America/Los_Angeles; omit to leave unchanged.
            evidence_reference: Reference justifying the change, e.g. an appointment or
                LeadDesk case reference; stored on the version.

        Returns:
            dict: opportunity_reference, the new version (version_number,
            supersedes_version_number, stage, estimate, owner, expected close date, status,
            reason, evidence, recorded_at), previous_version_status and
            current_version_number.
        """
        if not isinstance(opportunity_reference, str) or not opportunity_reference.strip():
            return _error(
                "INVALID_LOOKUP",
                "opportunity_reference is required and must be text.",
                "opportunity_reference",
            )
        if not _is_int(base_version_number) or base_version_number < 1:
            return _error(
                "INVALID_VERSION",
                "base_version_number must be a positive integer.",
                "base_version_number",
            )
        if change_reason_code not in REVISE_REASON_CODES:
            return _error(
                "INVALID_CHANGE_REASON",
                f"change_reason_code {change_reason_code!r} is not one of "
                f"{REVISE_REASON_CODES}.",
                "change_reason_code",
            )
        if evidence_reference is not None and not isinstance(evidence_reference, str):
            return _error(
                "INVALID_CHANGE_REASON",
                "evidence_reference must be text.",
                "evidence_reference",
            )
        opportunity = self.config.opportunities.get(opportunity_reference)
        if opportunity is None:
            return _error(
                "OPPORTUNITY_NOT_FOUND",
                f"No opportunity matches {opportunity_reference}.",
                "opportunity_reference",
            )
        if base_version_number != opportunity.current_version_number:
            return _error(
                "SUPERSEDED_OPPORTUNITY_VERSION",
                f"base_version_number {base_version_number} is not current; the opportunity "
                f"is at version {opportunity.current_version_number}.",
                "base_version_number",
            )
        if opportunity.state == "CLOSED":
            return _error(
                "OPPORTUNITY_CLOSED",
                f"Opportunity {opportunity_reference} is closed; withdraw the close standing "
                "before revising it.",
                "opportunity_reference",
            )
        bound = self._conversion_status_of(opportunity_reference)
        if bound.get("conversion_status") == "STALE_QUALIFICATION":
            return _error(
                "STALE_QUALIFICATION",
                f"The conversion bound to {opportunity_reference} is stale "
                f"({bound.get('stale_reason_code')}); mirror an eligible standing first.",
                "opportunity_reference",
            )

        new_stage = stage_code if stage_code is not None else opportunity.stage_code
        if not isinstance(new_stage, str):
            return _error("INVALID_STAGE", "stage_code must be text.", "stage_code")
        if new_stage not in STAGE_CODES:
            return _error(
                "INVALID_STAGE", f"stage_code {new_stage!r} is not in {STAGE_CODES}.", "stage_code"
            )
        if new_stage in CLOSED_STAGES:
            return _error(
                "STAGE_CLOSED",
                f"stage_code {new_stage} is terminal; record a close through "
                "record_close_standing instead.",
                "stage_code",
            )
        if opportunity.stage_code not in OPEN_STAGES:
            return _error(
                "ILLEGAL_STAGE_MOVE",
                f"Opportunity {opportunity_reference} sits at closed stage "
                f"{opportunity.stage_code}; only an open stage can be revised.",
                "stage_code",
            )
        if new_stage not in STAGE_NEXT.get(opportunity.stage_code, []):
            return _error(
                "ILLEGAL_STAGE_MOVE",
                f"{opportunity.stage_code} may not move to {new_stage}; permitted next stages "
                f"are {STAGE_NEXT.get(opportunity.stage_code, [])}.",
                "stage_code",
            )

        new_amount = opportunity.estimated_value_usd
        if estimated_value_usd is not None:
            parsed = _valid_estimate(estimated_value_usd)
            if parsed is None:
                return _error(
                    "INVALID_ESTIMATE",
                    "estimated_value_usd must be a positive USD amount with at most two "
                    "decimals.",
                    "estimated_value_usd",
                )
            new_amount = _money(float(parsed))
        new_owner = owner_user_reference if owner_user_reference is not None else (
            opportunity.owner_user_reference
        )
        if not isinstance(new_owner, str):
            return _error(
                "INVALID_OWNER", "owner_user_reference must be text.", "owner_user_reference"
            )
        if new_owner not in ACTIVE_OWNER_REFS:
            return _error(
                "INVALID_OWNER",
                f"owner_user_reference {new_owner!r} is not an active owner "
                f"{ACTIVE_OWNER_REFS}.",
                "owner_user_reference",
            )
        new_close_date = (
            expected_close_date
            if expected_close_date is not None
            else opportunity.expected_close_date
        )
        parsed_date = _parse_calendar_date(new_close_date) if isinstance(new_close_date, str) else None
        if parsed_date is None:
            return _error(
                "INVALID_EXPECTED_CLOSE_DATE",
                f"expected_close_date {new_close_date!r} is not a YYYY-MM-DD calendar date.",
                "expected_close_date",
            )
        conversion_date = _business_date(opportunity.opened_at)
        if parsed_date < conversion_date:
            return _error(
                "INVALID_EXPECTED_CLOSE_DATE",
                f"expected_close_date {new_close_date} precedes the conversion date "
                f"{conversion_date.isoformat()}.",
                "expected_close_date",
            )

        stage_changed = new_stage != opportunity.stage_code
        changed = (
            stage_changed
            or new_amount != opportunity.estimated_value_usd
            or new_owner != opportunity.owner_user_reference
            or new_close_date != opportunity.expected_close_date
        )
        if not changed:
            return _error(
                "NO_CHANGE",
                "No supplied field differs from the opportunity's current version.",
                "opportunity_reference",
            )
        forward = (
            stage_changed
            and STAGE_ORDER.get(new_stage, 0) > STAGE_ORDER.get(opportunity.stage_code, 0)
        )
        backward = (
            stage_changed
            and STAGE_ORDER.get(new_stage, 0) < STAGE_ORDER.get(opportunity.stage_code, 0)
        )
        if change_reason_code == "STAGE_ADVANCED" and not forward:
            return _error(
                "INVALID_CHANGE_REASON",
                "STAGE_ADVANCED requires a forward move among open stages.",
                "change_reason_code",
            )
        if change_reason_code == "STAGE_REGRESSED" and not backward:
            return _error(
                "INVALID_CHANGE_REASON",
                "STAGE_REGRESSED requires a backward move among open stages.",
                "change_reason_code",
            )

        version = self._write_version(
            opportunity,
            stage_code=new_stage,
            estimated_value_usd=new_amount,
            owner_user_reference=new_owner,
            expected_close_date=new_close_date,
            change_reason_code=change_reason_code,
            evidence_reference=evidence_reference,
            recorded_by=new_owner,
        )
        if stage_changed:
            opportunity.stage_entered_at = self.config.current_time
            self.config.opportunities[opportunity.opportunity_reference] = opportunity
        self._append_event(
            "OPPORTUNITY_VERSIONED",
            lead_reference=opportunity.lead_reference,
            conversion_reference=bound.get("conversion_reference"),
            opportunity_reference=opportunity.opportunity_reference,
            version_number_after=version.version_number,
            details=(
                f"Version {version.version_number} ({change_reason_code}): stage "
                f"{version.stage_code}, USD {version.estimated_value_usd:.2f}, owner "
                f"{version.owner_user_reference}, close {version.expected_close_date}."
            ),
        )
        return {
            "opportunity_reference": opportunity.opportunity_reference,
            "version": self._version_payload(version),
            "previous_version_status": "SUPERSEDED",
            "current_version_number": opportunity.current_version_number,
        }

    @tool
    def record_close_standing(
        self,
        opportunity_reference: str,
        opportunity_version_cited: int,
        outcome: str,
        close_reference: str,
        closed_at: str,
        terms_version_reference: Optional[str] = None,
        attended_appointment_reference: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Records the close DealDesk reported as the opportunity's terminal version.

        The opportunity must be OPEN with a CURRENT conversion and the cited version must be
        current. A CLOSED_WON close must cite both an approved terms version and an attended
        appointment; a CLOSED_LOST close must cite neither. The previous version is marked
        SUPERSEDED and the close standing is stored as STANDING.

        Args:
            opportunity_reference: Open opportunity being closed.
            opportunity_version_cited: Opportunity version the close cites; must be the
                current version.
            outcome: CLOSED_WON or CLOSED_LOST.
            close_reference: DealDesk close reference, e.g. "CLS-9001"; reusable on this
                opportunity only after that close was withdrawn.
            closed_at: Close timestamp ISO-8601 UTC; not before the opportunity's opened_at
                and not after current_time.
            terms_version_reference: Approved DealDesk terms version; required for
                CLOSED_WON.
            attended_appointment_reference: DemoCalendar appointment recorded as attended;
                required for CLOSED_WON.
            note: Short note stored on the close standing and readable in get_opportunity.

        Returns:
            dict: opportunity_reference, close (reference, outcome, cited version, terms,
            attended appointment, status, closed_at, note), the new terminal version, state
            and current_version_number.
        """
        for name, value in (
            ("opportunity_reference", opportunity_reference),
            ("close_reference", close_reference),
            ("closed_at", closed_at),
        ):
            if not isinstance(value, str) or not value.strip():
                return _error(
                    "INVALID_CLOSE", f"{name} is required and must be text.", name
                )
        if not _is_int(opportunity_version_cited) or opportunity_version_cited < 1:
            return _error(
                "INVALID_VERSION",
                "opportunity_version_cited must be a positive integer.",
                "opportunity_version_cited",
            )
        if outcome not in CLOSE_OUTCOMES:
            return _error(
                "INVALID_OUTCOME",
                f"outcome {outcome!r} is not one of {CLOSE_OUTCOMES}.",
                "outcome",
            )
        for name, value in (
            ("terms_version_reference", terms_version_reference),
            ("attended_appointment_reference", attended_appointment_reference),
            ("note", note),
        ):
            if value is not None and not isinstance(value, str):
                return _error("INVALID_CLOSE", f"{name} must be text or null.", name)
        opportunity = self.config.opportunities.get(opportunity_reference)
        if opportunity is None:
            return _error(
                "OPPORTUNITY_NOT_FOUND",
                f"No opportunity matches {opportunity_reference}.",
                "opportunity_reference",
            )
        if opportunity.state == "CLOSED":
            return _error(
                "OPPORTUNITY_CLOSED",
                f"Opportunity {opportunity_reference} is already closed with close "
                f"{opportunity.close_reference}; withdraw it before closing again.",
                "opportunity_reference",
            )
        bound = self._conversion_status_of(opportunity_reference)
        if bound.get("conversion_status") == "STALE_QUALIFICATION":
            return _error(
                "STALE_QUALIFICATION",
                f"The conversion bound to {opportunity_reference} is stale "
                f"({bound.get('stale_reason_code')}); mirror an eligible standing first.",
                "opportunity_reference",
            )
        if opportunity_version_cited != opportunity.current_version_number:
            return _error(
                "SUPERSEDED_OPPORTUNITY_VERSION",
                f"opportunity_version_cited {opportunity_version_cited} is not current; the "
                f"opportunity is at version {opportunity.current_version_number}.",
                "opportunity_version_cited",
            )
        has_terms = isinstance(terms_version_reference, str) and bool(
            terms_version_reference.strip()
        )
        has_appointment = isinstance(attended_appointment_reference, str) and bool(
            attended_appointment_reference.strip()
        )
        if outcome == "CLOSED_WON":
            if not has_terms:
                return _error(
                    "MISSING_TERMS_VERSION",
                    "A CLOSED_WON close must cite the approved terms version reference.",
                    "terms_version_reference",
                )
            if not has_appointment:
                return _error(
                    "MISSING_ATTENDED_APPOINTMENT",
                    "A CLOSED_WON close must cite the attended appointment reference.",
                    "attended_appointment_reference",
                )
        else:
            if has_terms or has_appointment:
                return _error(
                    "UNEXPECTED_CLOSE_EVIDENCE",
                    "A CLOSED_LOST close must not cite a terms version or an attended "
                    "appointment.",
                    "terms_version_reference" if has_terms else "attended_appointment_reference",
                )
        for existing in self.config.close_standings.values():
            if (
                existing.opportunity_reference == opportunity_reference
                and existing.close_reference == close_reference
                and existing.status == "STANDING"
            ):
                return _error(
                    "CLOSE_REFERENCE_IN_USE",
                    f"Close {close_reference} is already the standing close on "
                    f"{opportunity_reference}; withdraw it before reusing the reference.",
                    "close_reference",
                )
        try:
            closed_instant = _parse_instant(closed_at)
        except (ValueError, TypeError):
            return _error(
                "INVALID_CLOSE_DATE",
                f"closed_at {closed_at!r} is not an ISO-8601 instant.",
                "closed_at",
            )
        try:
            opened_instant = _parse_instant(opportunity.opened_at)
            now_instant = _parse_instant(self.config.current_time)
        except (ValueError, TypeError):
            return _error("INVALID_CLOCK", "Stored timestamps are not ISO-8601 instants.")
        if closed_instant < opened_instant:
            return _error(
                "CLOSE_DATE_BEFORE_OPEN",
                f"closed_at {closed_at} precedes the opportunity's opened_at "
                f"{opportunity.opened_at}.",
                "closed_at",
            )
        if closed_instant > now_instant:
            return _error(
                "CLOSE_DATE_IN_FUTURE",
                f"closed_at {closed_at} is later than the current time "
                f"{self.config.current_time}.",
                "closed_at",
            )

        stage = "CLOSED_WON" if outcome == "CLOSED_WON" else "CLOSED_LOST"
        version = self._write_version(
            opportunity,
            stage_code=stage,
            estimated_value_usd=opportunity.estimated_value_usd,
            owner_user_reference=opportunity.owner_user_reference,
            expected_close_date=opportunity.expected_close_date,
            change_reason_code="CLOSE_RECORDED",
            evidence_reference=close_reference,
            recorded_by=opportunity.owner_user_reference,
        )
        opportunity.state = "CLOSED"
        opportunity.close_reference = close_reference
        opportunity.closed_at = closed_at
        opportunity.stage_entered_at = closed_at
        self.config.opportunities[opportunity.opportunity_reference] = opportunity
        close = CloseStanding(
            close_reference=close_reference,
            opportunity_reference=opportunity.opportunity_reference,
            opportunity_version_cited=opportunity_version_cited,
            outcome=outcome,
            terms_version_reference=(
                terms_version_reference if outcome == "CLOSED_WON" else None
            ),
            attended_appointment_reference=(
                attended_appointment_reference if outcome == "CLOSED_WON" else None
            ),
            status="STANDING",
            closed_at=closed_at,
            note=note,
        )
        close_key = f"{opportunity.opportunity_reference}#{close_reference}"
        suffix = 1
        while close_key in self.config.close_standings:
            suffix += 1
            close_key = f"{opportunity.opportunity_reference}#{close_reference}#{suffix}"
        self.config.close_standings[close_key] = close
        self._append_event(
            "CLOSE_RECORDED",
            lead_reference=opportunity.lead_reference,
            conversion_reference=bound.get("conversion_reference"),
            opportunity_reference=opportunity.opportunity_reference,
            version_number_after=version.version_number,
            details=(
                f"{outcome} via {close_reference} citing version "
                f"{opportunity_version_cited}"
                + (
                    f", terms {terms_version_reference} and attended appointment "
                    f"{attended_appointment_reference}."
                    if outcome == "CLOSED_WON"
                    else "."
                )
            ),
        )
        return {
            "opportunity_reference": opportunity.opportunity_reference,
            "close": self._close_payload(close),
            "version": self._version_payload(version),
            "state": opportunity.state,
            "current_version_number": opportunity.current_version_number,
        }

    @tool
    def withdraw_close_standing(
        self,
        opportunity_reference: str,
        close_reference: str,
        reopen_stage_code: str,
        reason_code: str,
        note: Optional[str] = None,
    ) -> dict:
        """Retires a standing close and reopens the opportunity at an open stage.

        The close standing stays readable as WITHDRAWN and the opportunity returns to OPEN
        with a new version carrying reason CLOSE_WITHDRAWN, so the deal can be revised and
        re-closed against a current terms version.

        Args:
            opportunity_reference: Closed opportunity whose close standing is being
                withdrawn.
            close_reference: The STANDING close reference to withdraw, as returned by
                record_close_standing.
            reopen_stage_code: Open stage to return the deal to: QUALIFIED,
                DEMO_SCHEDULED, DEMO_COMPLETED or TERMS_SUBMITTED.
            reason_code: APPROVAL_WITHDRAWN, TERMS_SUPERSEDED or CLOSE_CORRECTED.
            note: Short note stored on the withdrawn close standing and readable in
                get_opportunity.

        Returns:
            dict: opportunity_reference, withdrawn_close (reference, outcome, cited version,
            terms, status, withdrawal reason, reopened stage, withdrawn_at), the new version,
            state and current_version_number.
        """
        for name, value in (
            ("opportunity_reference", opportunity_reference),
            ("close_reference", close_reference),
            ("reopen_stage_code", reopen_stage_code),
            ("reason_code", reason_code),
        ):
            if not isinstance(value, str) or not value.strip():
                return _error(
                    "INVALID_WITHDRAWAL", f"{name} is required and must be text.", name
                )
        if note is not None and not isinstance(note, str):
            return _error("INVALID_WITHDRAWAL", "note must be text or null.", "note")
        opportunity = self.config.opportunities.get(opportunity_reference)
        if opportunity is None:
            return _error(
                "OPPORTUNITY_NOT_FOUND",
                f"No opportunity matches {opportunity_reference}.",
                "opportunity_reference",
            )
        key: Optional[str] = None
        close: Optional[CloseStanding] = None
        withdrawn_row: Optional[CloseStanding] = None
        for candidate_key in sorted(self.config.close_standings):
            row = self.config.close_standings[candidate_key]
            if row.opportunity_reference != opportunity_reference:
                continue
            if row.close_reference != close_reference:
                continue
            if row.status == "STANDING":
                key = candidate_key
                close = row
                break
            withdrawn_row = row
        if close is None:
            if withdrawn_row is not None:
                return _error(
                    "CLOSE_ALREADY_WITHDRAWN",
                    f"Close {close_reference} on {opportunity_reference} was already withdrawn "
                    f"at {withdrawn_row.withdrawn_at}.",
                    "close_reference",
                )
            return _error(
                "NOT_CLOSED",
                f"Opportunity {opportunity_reference} is not closed by close "
                f"{close_reference}.",
                "close_reference",
            )
        if opportunity.state != "CLOSED":
            return _error(
                "NOT_CLOSED",
                f"Opportunity {opportunity_reference} is open, not closed by "
                f"{close_reference}.",
                "close_reference",
            )
        if opportunity.close_reference != close_reference:
            return _error(
                "CLOSE_NOT_STANDING",
                f"Close {close_reference} is not the standing close on opportunity "
                f"{opportunity_reference}.",
                "close_reference",
            )
        if reopen_stage_code not in OPEN_STAGES:
            return _error(
                "INVALID_STAGE",
                f"reopen_stage_code {reopen_stage_code!r} is not an open stage "
                f"{OPEN_STAGES}.",
                "reopen_stage_code",
            )
        if reason_code not in WITHDRAWAL_REASON_CODES:
            return _error(
                "INVALID_WITHDRAWAL_REASON",
                f"reason_code {reason_code!r} is not one of {WITHDRAWAL_REASON_CODES}.",
                "reason_code",
            )

        close.status = "WITHDRAWN"
        close.withdrawal_reason_code = reason_code
        close.withdrawn_at = self.config.current_time
        close.reopened_stage_code = reopen_stage_code
        if note is not None:
            close.note = note
        self.config.close_standings[str(key)] = close

        version = self._write_version(
            opportunity,
            stage_code=reopen_stage_code,
            estimated_value_usd=opportunity.estimated_value_usd,
            owner_user_reference=opportunity.owner_user_reference,
            expected_close_date=opportunity.expected_close_date,
            change_reason_code="CLOSE_WITHDRAWN",
            evidence_reference=close_reference,
            recorded_by=opportunity.owner_user_reference,
        )
        opportunity.state = "OPEN"
        opportunity.close_reference = None
        opportunity.closed_at = None
        opportunity.stage_entered_at = self.config.current_time
        self.config.opportunities[opportunity.opportunity_reference] = opportunity
        bound = self._conversion_status_of(opportunity_reference)
        self._append_event(
            "CLOSE_WITHDRAWN",
            lead_reference=opportunity.lead_reference,
            conversion_reference=bound.get("conversion_reference"),
            opportunity_reference=opportunity.opportunity_reference,
            version_number_after=version.version_number,
            details=(
                f"Close {close_reference} withdrawn ({reason_code}); reopened at "
                f"{reopen_stage_code}."
            ),
        )
        return {
            "opportunity_reference": opportunity.opportunity_reference,
            "withdrawn_close": self._close_payload(close),
            "version": self._version_payload(version),
            "state": opportunity.state,
            "current_version_number": opportunity.current_version_number,
        }

    # -- detail corrections -------------------------------------------------

    @tool
    def correct_organization(
        self,
        organization_reference: str,
        reason_code: str,
        legal_name: Optional[str] = None,
        website: Optional[str] = None,
        industry_code: Optional[str] = None,
        phone: Optional[str] = None,
        billing_city: Optional[str] = None,
        billing_state: Optional[str] = None,
        billing_postal_code: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Repairs an organization's detail fields in place without writing a new version.

        Recomputes domain_key from a supplied website and refuses a domain already used by
        another organization. Contacts and opportunities keep their references, and no
        opportunity version is written or superseded.

        Args:
            organization_reference: Organization to correct, from convert_lead,
                match_organization or get_organization.
            reason_code: DATA_ENTRY_ERROR, DUPLICATE_MERGE, CUSTOMER_REQUEST or
                SOURCE_CORRECTION.
            legal_name: Corrected legal name; omit to leave unchanged.
            website: Corrected website, e.g. "https://harborandvine.com"; domain_key is
                recomputed from it.
            industry_code: Corrected industry code from the catalog; omit to leave
                unchanged.
            phone: Corrected main phone; omit to leave unchanged.
            billing_city: Corrected billing city; omit to leave unchanged.
            billing_state: Corrected billing state code; omit to leave unchanged.
            billing_postal_code: Corrected billing postal code; omit to leave unchanged.
            note: Short explanation stored on the correction event and readable in
                list_conversion_events.

        Returns:
            dict: the full corrected organization record plus correction (reason_code,
            note).
        """
        if not isinstance(organization_reference, str) or not organization_reference.strip():
            return _error(
                "INVALID_LOOKUP",
                "organization_reference is required and must be text.",
                "organization_reference",
            )
        if reason_code not in CORRECTION_REASON_CODES:
            return _error(
                "INVALID_CORRECTION_REASON",
                f"reason_code {reason_code!r} is not one of {CORRECTION_REASON_CODES}.",
                "reason_code",
            )
        organization = self.config.organizations.get(organization_reference)
        if organization is None:
            return _error(
                "ORGANIZATION_NOT_FOUND",
                f"No organization matches {organization_reference}.",
                "organization_reference",
            )
        supplied = {
            "legal_name": legal_name,
            "website": website,
            "industry_code": industry_code,
            "phone": phone,
            "billing_city": billing_city,
            "billing_state": billing_state,
            "billing_postal_code": billing_postal_code,
            "note": note,
        }
        for name, value in supplied.items():
            if value is not None and not isinstance(value, str):
                return _error("INVALID_CORRECTION", f"{name} must be text or null.", name)
        if all(value is None for value in supplied.values()):
            return _error(
                "NO_CHANGE",
                "Supply at least one organization field to correct.",
                "organization_reference",
            )
        new_domain: Optional[str] = None
        if website is not None:
            new_domain = _normalize_domain(website)
            if new_domain is None:
                return _error(
                    "INVALID_WEBSITE",
                    f"website {website!r} has no usable host to normalize into a domain_key.",
                    "website",
                )
            for other in self.config.organizations.values():
                if (
                    other.organization_reference != organization.organization_reference
                    and other.domain_key == new_domain
                ):
                    return _error(
                        "DOMAIN_IN_USE",
                        f"domain_key {new_domain} already belongs to organization "
                        f"{other.organization_reference}.",
                        "website",
                    )
        if industry_code is not None and industry_code not in INDUSTRY_CODES:
            return _error(
                "INVALID_INDUSTRY",
                f"industry_code {industry_code!r} is not in {INDUSTRY_CODES}.",
                "industry_code",
            )
        if legal_name is not None:
            if not legal_name.strip():
                return _error(
                    "INVALID_CORRECTION", "legal_name must not be blank.", "legal_name"
                )
            organization.legal_name = legal_name.strip()
            organization.display_name = legal_name.strip()
        if website is not None:
            organization.website = website
            organization.domain_key = new_domain
        if industry_code is not None:
            organization.industry_code = industry_code
        if phone is not None:
            organization.phone = phone
        if billing_city is not None:
            organization.billing_city = billing_city
        if billing_state is not None:
            organization.billing_state = billing_state
        if billing_postal_code is not None:
            organization.billing_postal_code = billing_postal_code
        organization.updated_at = self.config.current_time
        self.config.organizations[organization.organization_reference] = organization
        self._append_event(
            "ORGANIZATION_CORRECTED",
            lead_reference=organization.source_lead_reference,
            conversion_reference=organization.source_conversion_reference,
            details=(
                f"Organization {organization.organization_reference} corrected "
                f"({reason_code})." + (f" {note}" if note else "")
            ),
        )
        payload = self._organization_payload(organization)
        payload["correction"] = {"reason_code": reason_code, "note": note}
        return payload

    @tool
    def correct_contact(
        self,
        contact_reference: str,
        reason_code: str,
        first_name: Optional[str] = None,
        last_name: Optional[str] = None,
        title: Optional[str] = None,
        email: Optional[str] = None,
        phone: Optional[str] = None,
        role_code: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Repairs a contact's detail fields in place without writing a new version.

        A supplied email recomputes email_key and must be unique within the contact's
        organization. The contact's organization never changes and no opportunity version is
        written or superseded.

        Args:
            contact_reference: Contact to correct, from convert_lead or get_organization.
            reason_code: DATA_ENTRY_ERROR, DUPLICATE_MERGE, CUSTOMER_REQUEST or
                SOURCE_CORRECTION.
            first_name: Corrected first name; omit to leave unchanged.
            last_name: Corrected last name; omit to leave unchanged.
            title: Corrected job title; omit to leave unchanged.
            email: Corrected email; email_key is recomputed and must be unique within the
                organization.
            phone: Corrected direct phone; omit to leave unchanged.
            role_code: Corrected role code from the catalog; omit to leave unchanged.
            note: Short explanation stored on the correction event and readable in
                list_conversion_events.

        Returns:
            dict: the full corrected contact record plus correction (reason_code, note).
        """
        if not isinstance(contact_reference, str) or not contact_reference.strip():
            return _error(
                "INVALID_LOOKUP",
                "contact_reference is required and must be text.",
                "contact_reference",
            )
        if reason_code not in CORRECTION_REASON_CODES:
            return _error(
                "INVALID_CORRECTION_REASON",
                f"reason_code {reason_code!r} is not one of {CORRECTION_REASON_CODES}.",
                "reason_code",
            )
        contact = self.config.contacts.get(contact_reference)
        if contact is None:
            return _error(
                "CONTACT_NOT_FOUND",
                f"No contact matches {contact_reference}.",
                "contact_reference",
            )
        supplied = {
            "first_name": first_name,
            "last_name": last_name,
            "title": title,
            "email": email,
            "phone": phone,
            "role_code": role_code,
            "note": note,
        }
        for name, value in supplied.items():
            if value is not None and not isinstance(value, str):
                return _error("INVALID_CORRECTION", f"{name} must be text or null.", name)
        if all(value is None for value in supplied.values()):
            return _error(
                "NO_CHANGE",
                "Supply at least one contact field to correct.",
                "contact_reference",
            )
        for name in ("first_name", "last_name"):
            value = supplied[name]
            if value is not None and not value.strip():
                return _error(
                    "INVALID_CONTACT_NAME", f"{name} must not be blank.", name
                )
        if role_code is not None and role_code not in CONTACT_ROLE_CODES:
            return _error(
                "INVALID_CONTACT_ROLE",
                f"role_code {role_code!r} is not in {CONTACT_ROLE_CODES}.",
                "role_code",
            )
        new_email_key: Optional[str] = None
        if email is not None:
            new_email_key = _email_key(email)
            if new_email_key is not None:
                for other in self.config.contacts.values():
                    if (
                        other.contact_reference != contact.contact_reference
                        and other.organization_reference == contact.organization_reference
                        and other.email_key == new_email_key
                    ):
                        return _error(
                            "EMAIL_IN_USE",
                            f"email {email} is already used by contact "
                            f"{other.contact_reference} in organization "
                            f"{contact.organization_reference}.",
                            "email",
                        )
        if first_name is not None:
            contact.first_name = first_name.strip()
        if last_name is not None:
            contact.last_name = last_name.strip()
        if title is not None:
            contact.title = title
        if email is not None:
            contact.email = email
            contact.email_key = new_email_key
        if phone is not None:
            contact.phone = phone
        if role_code is not None:
            contact.role_code = role_code
        contact.updated_at = self.config.current_time
        self.config.contacts[contact.contact_reference] = contact
        self._append_event(
            "CONTACT_CORRECTED",
            lead_reference=contact.source_lead_reference,
            details=(
                f"Contact {contact.contact_reference} corrected ({reason_code})."
                + (f" {note}" if note else "")
            ),
        )
        payload = self._contact_payload(contact)
        payload["correction"] = {"reason_code": reason_code, "note": note}
        return payload

    # -- reads --------------------------------------------------------------

    @tool
    def get_organization(self, organization_reference: str) -> dict:
        """Reads one organization with its contacts and opportunity counts.

        Args:
            organization_reference: Organization reference, e.g. "ORG-1001".

        Returns:
            dict: organization, contacts ordered primary role first then by last name, and
            opportunity_counts with open and closed totals.
        """
        if not isinstance(organization_reference, str) or not organization_reference.strip():
            return _error(
                "INVALID_LOOKUP",
                "organization_reference is required and must be text.",
                "organization_reference",
            )
        organization = self.config.organizations.get(organization_reference)
        if organization is None:
            return _error(
                "ORGANIZATION_NOT_FOUND",
                f"No organization matches {organization_reference}.",
                "organization_reference",
            )
        people = [
            c
            for c in self.config.contacts.values()
            if c.organization_reference == organization.organization_reference
        ]
        people.sort(key=lambda c: (0 if c.is_primary else 1, c.last_name, c.contact_reference))
        contacts = [
            {
                "contact_reference": c.contact_reference,
                "first_name": c.first_name,
                "last_name": c.last_name,
                "email": c.email,
                "role_code": c.role_code,
                "title": c.title,
            }
            for c in people
        ]
        open_count = 0
        closed_count = 0
        for opp in self.config.opportunities.values():
            if opp.organization_reference != organization.organization_reference:
                continue
            if opp.state == "OPEN":
                open_count += 1
            else:
                closed_count += 1
        return {
            "organization": self._organization_payload(organization),
            "contacts": contacts,
            "opportunity_counts": {"open": open_count, "closed": closed_count},
        }

    @tool
    def get_contact(self, contact_reference: str) -> dict:
        """Reads one contact with a compact summary of its organization.

        Args:
            contact_reference: Contact reference, e.g. "CON-2001".

        Returns:
            dict: contact (all recorded fields) and organization (reference, legal_name,
            domain_key).
        """
        if not isinstance(contact_reference, str) or not contact_reference.strip():
            return _error(
                "INVALID_LOOKUP",
                "contact_reference is required and must be text.",
                "contact_reference",
            )
        contact = self.config.contacts.get(contact_reference)
        if contact is None:
            return _error(
                "CONTACT_NOT_FOUND",
                f"No contact matches {contact_reference}.",
                "contact_reference",
            )
        organization = self.config.organizations.get(contact.organization_reference)
        return {
            "contact": self._contact_payload(contact),
            "organization": {
                "organization_reference": contact.organization_reference,
                "legal_name": organization.legal_name if organization else None,
                "domain_key": organization.domain_key if organization else None,
            },
        }

    @tool
    def get_opportunity(self, opportunity_reference: str) -> dict:
        """Reads one opportunity with its full version chain and close standings.

        Args:
            opportunity_reference: Opportunity reference, e.g. "OPP-4001".

        Returns:
            dict: opportunity header, versions newest first with version_status, and all
            close_standings including WITHDRAWN ones.
        """
        if not isinstance(opportunity_reference, str) or not opportunity_reference.strip():
            return _error(
                "INVALID_LOOKUP",
                "opportunity_reference is required and must be text.",
                "opportunity_reference",
            )
        opportunity = self.config.opportunities.get(opportunity_reference)
        if opportunity is None:
            return _error(
                "OPPORTUNITY_NOT_FOUND",
                f"No opportunity matches {opportunity_reference}.",
                "opportunity_reference",
            )
        versions = [self._version_payload(v) for v in self._versions_of(opportunity_reference)]
        closes = [
            self._close_payload(c)
            for c in sorted(
                self.config.close_standings.values(), key=lambda c: c.closed_at
            )
            if c.opportunity_reference == opportunity_reference
        ]
        return {
            "opportunity": self._opportunity_payload(opportunity),
            "versions": versions,
            "close_standings": closes,
        }

    @tool
    def get_opportunity_standing(
        self, opportunity_reference: str, cited_version_number: int
    ) -> dict:
        """Answers whether the cited opportunity version is still current.

        Args:
            opportunity_reference: Opportunity reference, e.g. "OPP-4001".
            cited_version_number: The version being checked, e.g. the one a terms submission
                or handoff package names.

        Returns:
            dict: cited_version_number, version_standing (CURRENT, SUPERSEDED or UNKNOWN),
            superseded_by_version_number, current_version_number, state, stage_code,
            estimated_value_usd, currency_code and the bound conversion status.
        """
        if not isinstance(opportunity_reference, str) or not opportunity_reference.strip():
            return _error(
                "INVALID_LOOKUP",
                "opportunity_reference is required and must be text.",
                "opportunity_reference",
            )
        if not _is_int(cited_version_number) or cited_version_number < 1:
            return _error(
                "INVALID_VERSION",
                "cited_version_number must be a positive integer.",
                "cited_version_number",
            )
        opportunity = self.config.opportunities.get(opportunity_reference)
        if opportunity is None:
            return _error(
                "OPPORTUNITY_NOT_FOUND",
                f"No opportunity matches {opportunity_reference}.",
                "opportunity_reference",
            )
        versions = self._versions_of(opportunity_reference)
        cited = None
        for version in versions:
            if version.version_number == cited_version_number:
                cited = version
                break
        superseded_by: Optional[int] = None
        if cited is None:
            standing = "UNKNOWN"
        elif cited.version_status == "CURRENT":
            standing = "CURRENT"
        else:
            standing = "SUPERSEDED"
            successors = sorted(
                v.version_number
                for v in versions
                if v.supersedes_version_number == cited_version_number
            )
            if successors:
                superseded_by = successors[0]
            elif opportunity.current_version_number != cited_version_number:
                superseded_by = opportunity.current_version_number
        bound = self._conversion_status_of(opportunity_reference)
        return {
            "opportunity_reference": opportunity.opportunity_reference,
            "cited_version_number": cited_version_number,
            "version_standing": standing,
            "superseded_by_version_number": superseded_by,
            "current_version_number": opportunity.current_version_number,
            "state": opportunity.state,
            "stage_code": opportunity.stage_code,
            "estimated_value_usd": opportunity.estimated_value_usd,
            "currency_code": opportunity.currency_code,
            "conversion": bound,
        }

    @tool
    def list_opportunities(
        self,
        organization_reference: Optional[str] = None,
        owner_user_reference: Optional[str] = None,
        stage_code: Optional[str] = None,
        state: Optional[str] = None,
        lead_reference: Optional[str] = None,
        expected_close_from: Optional[str] = None,
        expected_close_to: Optional[str] = None,
        page: Optional[int] = None,
        page_size: Optional[int] = None,
    ) -> dict:
        """Lists opportunities newest opened first, with optional AND-combined filters.

        Args:
            organization_reference: Restrict to one organization.
            owner_user_reference: Restrict to one owner from the catalog.
            stage_code: Restrict to one catalog stage code.
            state: OPEN or CLOSED.
            lead_reference: Restrict to opportunities currently bound to this lead.
            expected_close_from: Inclusive lower bound for expected_close_date, YYYY-MM-DD.
            expected_close_to: Inclusive upper bound for expected_close_date, YYYY-MM-DD.
            page: 1-based page number; defaults to 1.
            page_size: Rows per page, 1-100; defaults to 20.

        Returns:
            dict: total, page, page_size and opportunities, each with header fields,
            current_version_number and conversion_status.
        """
        if page is None:
            page = 1
        if page_size is None:
            page_size = 20
        if not _is_int(page) or page < 1:
            return _error("INVALID_PAGE", "page must be an integer of 1 or more.", "page")
        if not _is_int(page_size) or page_size < 1 or page_size > 100:
            return _error(
                "INVALID_PAGE", "page_size must be an integer from 1 to 100.", "page_size"
            )
        for name, value in (
            ("organization_reference", organization_reference),
            ("owner_user_reference", owner_user_reference),
            ("stage_code", stage_code),
            ("state", state),
            ("lead_reference", lead_reference),
        ):
            if value is not None and not isinstance(value, str):
                return _error("INVALID_FILTER", f"{name} must be text.", name)
        if state is not None and state not in ("OPEN", "CLOSED"):
            return _error(
                "INVALID_FILTER", f"state {state!r} is not OPEN or CLOSED.", "state"
            )
        if stage_code is not None and stage_code not in STAGE_CODES:
            return _error(
                "INVALID_FILTER",
                f"stage_code {stage_code!r} is not in {STAGE_CODES}.",
                "stage_code",
            )
        low: Optional[date] = None
        high: Optional[date] = None
        if expected_close_from is not None:
            if not isinstance(expected_close_from, str):
                return _error(
                    "INVALID_DATE_RANGE",
                    "expected_close_from must be a YYYY-MM-DD date.",
                    "expected_close_from",
                )
            low = _parse_calendar_date(expected_close_from)
            if low is None:
                return _error(
                    "INVALID_DATE_RANGE",
                    f"expected_close_from {expected_close_from!r} is not a YYYY-MM-DD date.",
                    "expected_close_from",
                )
        if expected_close_to is not None:
            if not isinstance(expected_close_to, str):
                return _error(
                    "INVALID_DATE_RANGE",
                    "expected_close_to must be a YYYY-MM-DD date.",
                    "expected_close_to",
                )
            high = _parse_calendar_date(expected_close_to)
            if high is None:
                return _error(
                    "INVALID_DATE_RANGE",
                    f"expected_close_to {expected_close_to!r} is not a YYYY-MM-DD date.",
                    "expected_close_to",
                )
        if low is not None and high is not None and low > high:
            return _error(
                "INVALID_DATE_RANGE",
                f"expected_close_from {low.isoformat()} is later than expected_close_to "
                f"{high.isoformat()}.",
                "expected_close_from",
            )

        rows: List[Opportunity] = []
        for opp in self.config.opportunities.values():
            if organization_reference is not None and opp.organization_reference != organization_reference:
                continue
            if owner_user_reference is not None and opp.owner_user_reference != owner_user_reference:
                continue
            if stage_code is not None and opp.stage_code != stage_code:
                continue
            if state is not None and opp.state != state:
                continue
            if lead_reference is not None and opp.lead_reference != lead_reference:
                continue
            close_date = _parse_calendar_date(opp.expected_close_date)
            if low is not None and (close_date is None or close_date < low):
                continue
            if high is not None and (close_date is None or close_date > high):
                continue
            rows.append(opp)
        rows.sort(key=lambda o: (o.opened_at, o.opportunity_reference), reverse=True)
        total = len(rows)
        start = (page - 1) * page_size
        window = rows[start : start + page_size]
        payload: List[Dict[str, object]] = []
        for opp in window:
            bound = self._conversion_status_of(opp.opportunity_reference)
            payload.append(
                {
                    "opportunity_reference": opp.opportunity_reference,
                    "organization_reference": opp.organization_reference,
                    "primary_contact_reference": opp.primary_contact_reference,
                    "owner_user_reference": opp.owner_user_reference,
                    "name": opp.name,
                    "stage_code": opp.stage_code,
                    "estimated_value_usd": opp.estimated_value_usd,
                    "currency_code": opp.currency_code,
                    "expected_close_date": opp.expected_close_date,
                    "state": opp.state,
                    "current_version_number": opp.current_version_number,
                    "lead_reference": opp.lead_reference,
                    "conversion_status": bound.get("conversion_status"),
                    "close_reference": opp.close_reference,
                    "opened_at": opp.opened_at,
                }
            )
        return {
            "total": total,
            "page": page,
            "page_size": page_size,
            "opportunities": payload,
        }

    @tool
    def get_conversion(
        self,
        conversion_reference: Optional[str] = None,
        lead_reference: Optional[str] = None,
    ) -> dict:
        """Reads the idempotency record for one conversion or lead reference.

        Args:
            conversion_reference: Conversion reference, e.g. "CNV-3001".
            lead_reference: Lead reference the conversion is bound to, e.g. "LEAD-4471".

        Returns:
            dict: conversion (status, stale reason, qualification basis, bound references)
            and an opportunity summary with its current version number.
        """
        for name, value in (
            ("conversion_reference", conversion_reference),
            ("lead_reference", lead_reference),
        ):
            if value is not None and not isinstance(value, str):
                return _error("INVALID_LOOKUP", f"{name} must be text.", name)
        conversion: Optional[LeadConversion] = None
        if isinstance(conversion_reference, str) and conversion_reference.strip():
            conversion = self.config.conversions.get(conversion_reference)
        elif isinstance(lead_reference, str) and lead_reference.strip():
            conversion = self._conversion_for_lead(lead_reference)
        else:
            return _error(
                "INVALID_LOOKUP",
                "Supply either conversion_reference or lead_reference.",
                "conversion_reference",
            )
        if conversion is None:
            return _error(
                "CONVERSION_NOT_FOUND",
                "No conversion matches "
                f"{conversion_reference or lead_reference!r}.",
                "conversion_reference",
            )
        opportunity = self.config.opportunities.get(conversion.opportunity_reference)
        return {
            "conversion": self._conversion_payload(conversion),
            "opportunity": {
                "opportunity_reference": conversion.opportunity_reference,
                "state": opportunity.state if opportunity else None,
                "stage_code": opportunity.stage_code if opportunity else None,
                "current_version_number": (
                    opportunity.current_version_number if opportunity else None
                ),
                "estimated_value_usd": (
                    opportunity.estimated_value_usd if opportunity else None
                ),
                "currency_code": opportunity.currency_code if opportunity else None,
            },
        }

    @tool
    def list_opportunity_versions(
        self,
        opportunity_reference: str,
        version_status_filter: Optional[str] = None,
        page: Optional[int] = None,
        page_size: Optional[int] = None,
    ) -> dict:
        """Lists one opportunity's version chain newest first for audit.

        Args:
            opportunity_reference: Opportunity whose versions to list, e.g. "OPP-4001".
            version_status_filter: CURRENT or SUPERSEDED; omit for all versions.
            page: 1-based page number; defaults to 1.
            page_size: Rows per page, 1-100; defaults to 50.

        Returns:
            dict: opportunity_reference, total, page, page_size and versions with stage,
            estimate, owner, expected close date, status, reason, evidence, the version it
            superseded, the recorder and the recorded timestamp.
        """
        if not isinstance(opportunity_reference, str) or not opportunity_reference.strip():
            return _error(
                "INVALID_LOOKUP",
                "opportunity_reference is required and must be text.",
                "opportunity_reference",
            )
        if opportunity_reference not in self.config.opportunities:
            return _error(
                "OPPORTUNITY_NOT_FOUND",
                f"No opportunity matches {opportunity_reference}.",
                "opportunity_reference",
            )
        if page is None:
            page = 1
        if page_size is None:
            page_size = 50
        if not _is_int(page) or page < 1:
            return _error("INVALID_PAGE", "page must be an integer of 1 or more.", "page")
        if not _is_int(page_size) or page_size < 1 or page_size > 100:
            return _error(
                "INVALID_PAGE", "page_size must be an integer from 1 to 100.", "page_size"
            )
        if version_status_filter is not None and version_status_filter not in (
            "CURRENT",
            "SUPERSEDED",
        ):
            return _error(
                "INVALID_FILTER",
                f"version_status_filter {version_status_filter!r} is not CURRENT or "
                "SUPERSEDED.",
                "version_status_filter",
            )
        rows = [
            v
            for v in self._versions_of(opportunity_reference)
            if version_status_filter is None or v.version_status == version_status_filter
        ]
        total = len(rows)
        start = (page - 1) * page_size
        window = rows[start : start + page_size]
        payload: List[Dict[str, object]] = []
        for version in window:
            payload.append(
                {
                    "version_number": version.version_number,
                    "stage_code": version.stage_code,
                    "estimated_value_usd": version.estimated_value_usd,
                    "owner_user_reference": version.owner_user_reference,
                    "expected_close_date": version.expected_close_date,
                    "version_status": version.version_status,
                    "change_reason_code": version.change_reason_code,
                    "evidence_reference": version.evidence_reference,
                    "supersedes_version_number": version.supersedes_version_number,
                    "recorded_by": version.recorded_by,
                    "recorded_at": version.recorded_at,
                }
            )
        return {
            "opportunity_reference": opportunity_reference,
            "total": total,
            "page": page,
            "page_size": page_size,
            "versions": payload,
        }

    @tool
    def list_conversion_events(
        self,
        conversion_reference: Optional[str] = None,
        opportunity_reference: Optional[str] = None,
        lead_reference: Optional[str] = None,
        event_type: Optional[str] = None,
        occurred_from: Optional[str] = None,
        occurred_to: Optional[str] = None,
        page: Optional[int] = None,
        page_size: Optional[int] = None,
    ) -> dict:
        """Audits AccountBook events newest first, with optional AND-combined filters.

        Args:
            conversion_reference: Restrict to one conversion.
            opportunity_reference: Restrict to one opportunity.
            lead_reference: Restrict to one lead reference.
            event_type: One event type from the catalog, e.g. CONVERTED or
                CLOSE_RECORDED.
            occurred_from: Inclusive lower bound, ISO-8601 UTC.
            occurred_to: Inclusive upper bound, ISO-8601 UTC.
            page: 1-based page number; defaults to 1.
            page_size: Rows per page, 1-200; defaults to 50.

        Returns:
            dict: total, page, page_size and events with event_id, event_type,
            occurred_at, lead/conversion/opportunity references, version_number_after and
            details.
        """
        if page is None:
            page = 1
        if page_size is None:
            page_size = 50
        if not _is_int(page) or page < 1:
            return _error("INVALID_PAGE", "page must be an integer of 1 or more.", "page")
        if not _is_int(page_size) or page_size < 1 or page_size > 200:
            return _error(
                "INVALID_PAGE", "page_size must be an integer from 1 to 200.", "page_size"
            )
        for name, value in (
            ("conversion_reference", conversion_reference),
            ("opportunity_reference", opportunity_reference),
            ("lead_reference", lead_reference),
            ("event_type", event_type),
        ):
            if value is not None and not isinstance(value, str):
                return _error("INVALID_FILTER", f"{name} must be text.", name)
        if event_type is not None and event_type not in EVENT_TYPES:
            return _error(
                "INVALID_FILTER",
                f"event_type {event_type!r} is not in {EVENT_TYPES}.",
                "event_type",
            )
        low: Optional[datetime] = None
        high: Optional[datetime] = None
        if occurred_from is not None:
            try:
                low = _parse_instant(occurred_from) if isinstance(occurred_from, str) else None
            except (ValueError, TypeError):
                low = None
            if low is None:
                return _error(
                    "INVALID_DATE_RANGE",
                    f"occurred_from {occurred_from!r} is not an ISO-8601 instant.",
                    "occurred_from",
                )
        if occurred_to is not None:
            try:
                high = _parse_instant(occurred_to) if isinstance(occurred_to, str) else None
            except (ValueError, TypeError):
                high = None
            if high is None:
                return _error(
                    "INVALID_DATE_RANGE",
                    f"occurred_to {occurred_to!r} is not an ISO-8601 instant.",
                    "occurred_to",
                )
        if low is not None and high is not None and low > high:
            return _error(
                "INVALID_DATE_RANGE",
                f"occurred_from {occurred_from} is later than occurred_to {occurred_to}.",
                "occurred_from",
            )
        rows: List[ConversionEvent] = []
        for event in self.config.events.values():
            if conversion_reference is not None and event.conversion_reference != conversion_reference:
                continue
            if opportunity_reference is not None and event.opportunity_reference != opportunity_reference:
                continue
            if lead_reference is not None and event.lead_reference != lead_reference:
                continue
            if event_type is not None and event.event_type != event_type:
                continue
            try:
                occurred = _parse_instant(event.occurred_at)
            except (ValueError, TypeError):
                continue
            if low is not None and occurred < low:
                continue
            if high is not None and occurred > high:
                continue
            rows.append(event)
        rows.sort(key=lambda e: e.event_id, reverse=True)
        total = len(rows)
        start = (page - 1) * page_size
        window = rows[start : start + page_size]
        return {
            "total": total,
            "page": page,
            "page_size": page_size,
            "events": [event.model_dump() for event in window],
        }


TOOL_CLASS = AccountBook
