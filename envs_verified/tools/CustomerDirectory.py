from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from typing import Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------
# Reference data (closed catalogs)
# --------------------------------------------------------------------------

TIME_ZONE = "America/New_York"
SUPPORT_OPEN = "08:00"
SUPPORT_CLOSE = "18:00"
OPEN_DAYS = ["MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY"]

CONTACT_ROLES = [
    "BUYER",
    "PROCUREMENT_MANAGER",
    "MAINTENANCE_TECH",
    "SITE_MANAGER",
    "ACCOUNTS_PAYABLE",
    "EXECUTIVE",
]
ACCOUNT_STATUSES = ["ACTIVE", "CREDIT_HOLD", "CLOSED"]
CONTACT_STATUSES = ["ACTIVE", "INACTIVE", "DO_NOT_CONTACT"]
ORGANIZATION_STATUSES = ["ACTIVE", "INACTIVE"]
EVENT_TYPE_EFFECTS: Dict[str, Optional[str]] = {
    "CREDIT_HOLD_PLACED": "CREDIT_HOLD",
    "CREDIT_HOLD_RELEASED": "PRIOR",
    "ACCOUNT_CLOSED": "CLOSED",
    "ACCOUNT_REOPENED": "ACTIVE",
    "ACCOUNT_OWNER_CHANGE": None,
    "BILLING_PROFILE_CHANGE": None,
    "CONTRACT_RENEWAL": None,
    "WARRANTY_REGISTRATION": None,
    "CONTACT_CHANGE": None,
    "SITE_CLOSURE": None,
}
EVENT_TYPES = list(EVENT_TYPE_EFFECTS.keys())
SUPPORT_LEVEL_HOURS: Dict[str, int] = {"STANDARD": 8, "PREMIUM": 4, "WARRANTY": 8}
PARTS_COVERAGE_CODES = ["COVERED", "LIMITED", "NOT_COVERED"]
ENTITLEMENT_STATUSES = ["ACTIVE", "SUPERSEDED", "ENDED", "EXPIRED"]
CALENDAR_CODES = ["SUPPORT_HOURS_ET"]
REASON_CODES = [
    "CREATED_IN_ERROR",
    "DUPLICATE_RECORD",
    "WRONG_ORGANIZATION",
    "WRONG_ACCOUNT",
    "MAILBOX_TRANSFER",
    "CUSTOMER_REQUEST",
    "CONTRACT_RENEWAL",
    "NEGOTIATED_SLA",
    "CANCELLED_BY_CUSTOMER",
    "NON_RENEWAL",
    "SUPERSEDED_BY_CORRECTION",
    "ACCOUNT_CLOSED",
]
END_REASON_CODES = [
    "CANCELLED_BY_CUSTOMER",
    "NON_RENEWAL",
    "RECORDED_IN_ERROR",
    "SUPERSEDED_BY_CORRECTION",
    "ACCOUNT_CLOSED",
]
PAYMENT_TERMS = ["NET30", "NET45", "PREPAID"]
SECTOR_CODES = [
    "MUNICIPAL_WATER",
    "MANUFACTURING",
    "FOOD_PROCESSING",
    "CHEMICAL",
    "CONTRACTING",
]
BLOCKED_PUBLIC_DOMAINS = ["gmail.com", "outlook.com", "yahoo.com", "hotmail.com"]
OPERATOR = "account_administrator"


def _calendar_payload() -> dict:
    return {
        "code": "SUPPORT_HOURS_ET",
        "time_zone": TIME_ZONE,
        "monday": {"start": SUPPORT_OPEN, "end": SUPPORT_CLOSE},
        "tuesday": {"start": SUPPORT_OPEN, "end": SUPPORT_CLOSE},
        "wednesday": {"start": SUPPORT_OPEN, "end": SUPPORT_CLOSE},
        "thursday": {"start": SUPPORT_OPEN, "end": SUPPORT_CLOSE},
        "friday": {"start": SUPPORT_OPEN, "end": SUPPORT_CLOSE},
        "saturday": None,
        "sunday": None,
        "holiday_exclusions": [],
    }


# --------------------------------------------------------------------------
# Nested models
# --------------------------------------------------------------------------


class Address(BaseModel):
    street: str = ""
    city: str = ""
    state: str = ""
    postal_code: str = ""
    country: str = ""


class ChangedField(BaseModel):
    field: str
    previous: Optional[str] = None
    new: Optional[str] = None


class MasterDataRevision(BaseModel):
    revision_reference: str
    entity_type: Literal["ORGANIZATION", "ACCOUNT", "CONTACT"]
    entity_reference: str
    reason_code: str
    reason_note: Optional[str] = None
    changed_fields: List[ChangedField] = Field(default_factory=list)
    changed_at: str
    changed_by: str = OPERATOR


class Organization(BaseModel):
    organization_reference: str
    legal_name: str
    display_name: str
    domain_names: List[str] = Field(default_factory=list)
    website: Optional[str] = None
    sector_code: Optional[str] = None
    address: Address = Field(default_factory=Address)
    main_phone: Optional[str] = None
    tags: List[str] = Field(default_factory=list)
    status: Literal["ACTIVE", "INACTIVE"] = "ACTIVE"
    notes: Optional[str] = None
    created_at: str
    updated_at: str


class Account(BaseModel):
    account_reference: str
    account_number: str
    organization_reference: str
    site_name: str
    billing_address: Address = Field(default_factory=Address)
    payment_terms_code: Literal["NET30", "NET45", "PREPAID"] = "NET30"
    currency: Literal["USD"] = "USD"
    account_manager: str = ""
    status: Literal["ACTIVE", "CREDIT_HOLD", "CLOSED"] = "ACTIVE"
    opened_on: str
    closed_on: Optional[str] = None
    external_erp_reference: Optional[str] = None
    created_at: str
    updated_at: str


class Contact(BaseModel):
    contact_reference: str
    organization_reference: str
    primary_account_reference: Optional[str] = None
    first_name: str
    last_name: str
    email: str
    phone: Optional[str] = None
    job_title: Optional[str] = None
    role_code: Literal[
        "BUYER",
        "PROCUREMENT_MANAGER",
        "MAINTENANCE_TECH",
        "SITE_MANAGER",
        "ACCOUNTS_PAYABLE",
        "EXECUTIVE",
    ]
    status: Literal["ACTIVE", "INACTIVE", "DO_NOT_CONTACT"] = "ACTIVE"
    notes: Optional[str] = None
    source_of_record: str = "ADMINISTRATOR"
    created_at: str
    updated_at: str


class EntitlementVersion(BaseModel):
    entitlement_reference: str
    account_reference: str
    version: int
    support_level_code: Literal["STANDARD", "PREMIUM", "WARRANTY"]
    parts_coverage_code: Literal["COVERED", "LIMITED", "NOT_COVERED"]
    first_response_business_hours: int
    calendar_code: Literal["SUPPORT_HOURS_ET"] = "SUPPORT_HOURS_ET"
    coverage_starts_on: str
    coverage_ends_on: Optional[str] = None
    status: Literal["ACTIVE", "SUPERSEDED", "ENDED"] = "ACTIVE"
    supersedes_reference: Optional[str] = None
    superseded_by_reference: Optional[str] = None
    reason_code: str
    reason_note: Optional[str] = None
    recorded_at: str
    recorded_by: str = OPERATOR


class AccountEvent(BaseModel):
    event_reference: str
    account_reference: str
    event_type_code: Literal[
        "CREDIT_HOLD_PLACED",
        "CREDIT_HOLD_RELEASED",
        "ACCOUNT_CLOSED",
        "ACCOUNT_REOPENED",
        "ACCOUNT_OWNER_CHANGE",
        "BILLING_PROFILE_CHANGE",
        "CONTRACT_RENEWAL",
        "WARRANTY_REGISTRATION",
        "CONTACT_CHANGE",
        "SITE_CLOSURE",
    ]
    occurred_on: str
    summary: Optional[str] = None
    contact_reference: Optional[str] = None
    prior_account_status: Optional[str] = None
    status: Literal["RECORDED", "CORRECTED", "VOID"] = "RECORDED"
    revision: int = 1
    superseded_revision_reference: Optional[str] = None
    replaced_by_reference: Optional[str] = None
    void_reason_code: Optional[str] = None
    void_note: Optional[str] = None
    recorded_at: str
    recorded_by: str = OPERATOR


# --------------------------------------------------------------------------
# Main state model
# --------------------------------------------------------------------------


class MainModel(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    organization_seq: int = 0
    account_seq: int = 0
    contact_seq: int = 0
    entitlement_seq: int = 0
    event_seq: int = 0
    revision_seq: int = 0
    organizations: Dict[str, Organization] = Field(default_factory=dict)
    accounts: Dict[str, Account] = Field(default_factory=dict)
    contacts: Dict[str, Contact] = Field(default_factory=dict)
    entitlements: Dict[str, EntitlementVersion] = Field(default_factory=dict)
    account_events: Dict[str, AccountEvent] = Field(default_factory=dict)
    master_data_revisions: Dict[str, MasterDataRevision] = Field(default_factory=dict)


DATABASE_SCHEMA = [
    Address,
    ChangedField,
    MasterDataRevision,
    Organization,
    Account,
    Contact,
    EntitlementVersion,
    AccountEvent,
    MainModel,
]

LOCAL_TZ = ZoneInfo("America/New_York")

REF_PREFIXES: Dict[str, str] = {
    "org_": "organizations",
    "acct_": "accounts",
    "cont_": "contacts",
    "ent_": "entitlements",
    "evt_": "account_events",
    "rev_": "master_data_revisions",
}


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


def _as_text(value) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    return json.dumps(value, sort_keys=True)


def _date_or_error(value, field: str):
    if not isinstance(value, str):
        return None, _err("INVALID_DATE", f"{field} must be a YYYY-MM-DD string.", field)
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None, _err("INVALID_DATE", f"{field} must be a YYYY-MM-DD calendar date.", field)
    if parsed.isoformat() != value:
        return None, _err(
            "INVALID_DATE", f"{field} must be written as YYYY-MM-DD (received {value}).", field
        )
    return parsed, None


def _str_list(value, field: str):
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        return None, _err("INVALID_TYPE", f"{field} must be a list of strings.", field)
    return list(value), None


def _email_domain(email: str) -> str:
    return email.rsplit("@", 1)[1].lower() if "@" in email else ""


ADDRESS_KEYS = ["street", "city", "state", "postal_code", "country"]


def _address_or_error(value, field: str):
    if not isinstance(value, dict):
        return None, _err("INVALID_TYPE", f"{field} must be an object with string keys.", field)
    address: Dict[str, str] = {}
    for key in ADDRESS_KEYS:
        item = value.get(key)
        if item is None:
            address[key] = ""
        elif isinstance(item, str):
            address[key] = item
        else:
            return None, _err("INVALID_TYPE", f"{field}.{key} must be a string.", field)
    return address, None


def _covers(ent: dict, day: str) -> bool:
    start = ent.get("coverage_starts_on")
    end = ent.get("coverage_ends_on")
    if not start or day < start:
        return False
    if end is None:
        return True
    if end < start:
        return False
    return day <= end


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    orgs = after.get("organizations") or {}
    accounts = after.get("accounts") or {}
    contacts = after.get("contacts") or {}
    entitlements = after.get("entitlements") or {}
    events = after.get("account_events") or {}

    for ref, account in accounts.items():
        if account.get("organization_reference") not in orgs:
            raise ValueError(
                f"account {ref} field organization_reference: {account.get('organization_reference')!r} "
                "is not an existing organization reference; create the organization first"
            )
    for ref, contact in contacts.items():
        org_ref = contact.get("organization_reference")
        if org_ref not in orgs:
            raise ValueError(
                f"contact {ref} field organization_reference: {org_ref!r} is not an existing "
                "organization reference"
            )
        account_ref = contact.get("primary_account_reference")
        if account_ref is not None:
            owner = accounts.get(account_ref)
            if owner is None:
                raise ValueError(
                    f"contact {ref} field primary_account_reference: {account_ref!r} is not an "
                    "existing account reference"
                )
            if owner.get("organization_reference") != org_ref:
                raise ValueError(
                    f"contact {ref} field primary_account_reference: {account_ref!r} belongs to "
                    f"organization {owner.get('organization_reference')!r}, not {org_ref!r}"
                )
    for ref, ent in entitlements.items():
        if ent.get("account_reference") not in accounts:
            raise ValueError(
                f"entitlement {ref} field account_reference: {ent.get('account_reference')!r} is "
                "not an existing account reference"
            )
    for ref, event in events.items():
        account = accounts.get(event.get("account_reference"))
        if account is None:
            raise ValueError(
                f"account event {ref} field account_reference: {event.get('account_reference')!r} "
                "is not an existing account reference"
            )
        contact_ref = event.get("contact_reference")
        if contact_ref is not None:
            contact = contacts.get(contact_ref)
            if contact is None:
                raise ValueError(
                    f"account event {ref} field contact_reference: {contact_ref!r} is not an "
                    "existing contact reference"
                )
            if contact.get("organization_reference") != account.get("organization_reference"):
                raise ValueError(
                    f"account event {ref} field contact_reference: {contact_ref!r} belongs to "
                    "another organization than the account"
                )

    claimed: Dict[str, str] = {}
    for ref, org in orgs.items():
        for domain in org.get("domain_names") or []:
            key = str(domain).lower()
            if key in BLOCKED_PUBLIC_DOMAINS:
                raise ValueError(
                    f"organization {ref} field domain_names: {domain!r} is a public consumer domain "
                    f"and cannot be claimed; use a corporate domain"
                )
            if key in claimed and claimed[key] != ref:
                raise ValueError(
                    f"organization {ref} field domain_names: {domain!r} is already claimed by "
                    f"{claimed[key]}; a domain belongs to exactly one organization"
                )
            claimed[key] = ref

    numbers: Dict[str, str] = {}
    for ref, account in accounts.items():
        key = str(account.get("account_number", "")).lower()
        if key in numbers and numbers[key] != ref:
            raise ValueError(
                f"account {ref} field account_number: {account.get('account_number')!r} is already "
                f"used by {numbers[key]}; account numbers are unique"
            )
        numbers[key] = ref

    held: Dict[str, str] = {}
    for ref, contact in contacts.items():
        if contact.get("status") not in ("ACTIVE", "DO_NOT_CONTACT"):
            continue
        key = str(contact.get("email", "")).lower()
        if key in held and held[key] != ref:
            raise ValueError(
                f"contact {ref} field email: {contact.get('email')!r} is already held by active "
                f"contact {held[key]}; transfer requires naming the inactive holder"
            )
        held[key] = ref

    per_account: Dict[str, List[dict]] = {}
    for ref, ent in entitlements.items():
        per_account.setdefault(ent.get("account_reference"), []).append(ent)
    for account_ref, versions in per_account.items():
        numbers_seen = [v.get("version") for v in versions]
        if len(numbers_seen) != len(set(numbers_seen)):
            raise ValueError(
                f"account {account_ref} entitlements: version numbers must be unique per account"
            )
        active = [v for v in versions if v.get("status") == "ACTIVE"]
        if len(active) > 1:
            raise ValueError(
                f"account {account_ref} entitlements: at most one version may be ACTIVE, found "
                f"{[v.get('entitlement_reference') for v in active]}"
            )

    if mode == "seed":
        old_revisions = before.get("master_data_revisions") or {}
        for ref, row in old_revisions.items():
            if (after.get("master_data_revisions") or {}).get(ref) != row:
                raise ValueError(
                    f"master data revision {ref}: the retained audit trail is immutable; add a new "
                    "revision instead of editing this row"
                )
        for ref, row in (before.get("account_events") or {}).items():
            new_row = events.get(ref)
            if new_row is None:
                raise ValueError(
                    f"account event {ref}: recorded events cannot be deleted; void the event instead"
                )
            if row.get("status") in ("CORRECTED", "VOID") and new_row != row:
                raise ValueError(
                    f"account event {ref} status: {row.get('status')} revisions are immutable; record "
                    "a new revision instead"
                )


class CustomerDirectory:
    """Palmetto Process Supply customer master: organizations, accounts, contacts,
    account events and versioned entitlements."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)
        if not self.config.organizations:
            self._seed()

    # ------------------------------------------------------------------
    # opening world
    # ------------------------------------------------------------------
    def _seed(self) -> None:
        data = self.config.model_dump()
        data["organizations"] = {
            "org_000001": {
                "organization_reference": "org_000001",
                "legal_name": "Cypress Ridge Water Works",
                "display_name": "Cypress Ridge Water",
                "domain_names": ["cypressridgewater.example"],
                "website": "https://cypressridgewater.example",
                "sector_code": "MUNICIPAL_WATER",
                "address": {
                    "street": "4100 Cypress Ridge Rd",
                    "city": "Hanahan",
                    "state": "SC",
                    "postal_code": "29410",
                    "country": "USA",
                },
                "main_phone": "+1-843-555-0142",
                "tags": ["municipal", "water-treatment"],
                "status": "ACTIVE",
                "notes": "Net 30; parts covered under Premium",
                "created_at": "2024-03-11T14:22:09+00:00",
                "updated_at": "2026-07-06T18:03:41+00:00",
            },
            "org_000002": {
                "organization_reference": "org_000002",
                "legal_name": "Bluewater Municipal Utility",
                "display_name": "Bluewater Utility",
                "domain_names": ["bluewaterutility.example"],
                "website": None,
                "sector_code": "MUNICIPAL_WATER",
                "address": {
                    "street": "77 Tidal Creek Blvd",
                    "city": "Charleston",
                    "state": "SC",
                    "postal_code": "29405",
                    "country": "USA",
                },
                "main_phone": "+1-843-555-0198",
                "tags": ["municipal"],
                "status": "ACTIVE",
                "notes": None,
                "created_at": "2025-02-03T16:10:00+00:00",
                "updated_at": "2025-02-03T16:10:00+00:00",
            },
        }
        data["accounts"] = {
            "acct_000001": {
                "account_reference": "acct_000001",
                "account_number": "PPS-10482",
                "organization_reference": "org_000001",
                "site_name": "Plant 2 - Hanahan",
                "billing_address": {
                    "street": "4100 Cypress Ridge Rd",
                    "city": "Hanahan",
                    "state": "SC",
                    "postal_code": "29410",
                    "country": "USA",
                },
                "payment_terms_code": "NET30",
                "currency": "USD",
                "account_manager": "R. Ellison",
                "status": "ACTIVE",
                "opened_on": "2024-03-11",
                "closed_on": None,
                "external_erp_reference": "ERP-88214",
                "created_at": "2024-03-11T14:22:09+00:00",
                "updated_at": "2026-07-06T18:03:41+00:00",
            },
            "acct_000002": {
                "account_reference": "acct_000002",
                "account_number": "PPS-10483",
                "organization_reference": "org_000001",
                "site_name": "Stores - Hanahan",
                "billing_address": {
                    "street": "4100 Cypress Ridge Rd",
                    "city": "Hanahan",
                    "state": "SC",
                    "postal_code": "29410",
                    "country": "USA",
                },
                "payment_terms_code": "NET45",
                "currency": "USD",
                "account_manager": "R. Ellison",
                "status": "ACTIVE",
                "opened_on": "2024-03-11",
                "closed_on": None,
                "external_erp_reference": None,
                "created_at": "2024-03-11T14:22:09+00:00",
                "updated_at": "2024-03-11T14:22:09+00:00",
            },
            "acct_000003": {
                "account_reference": "acct_000003",
                "account_number": "PPS-10510",
                "organization_reference": "org_000002",
                "site_name": "Bluewater Filtration Plant",
                "billing_address": {
                    "street": "77 Tidal Creek Blvd",
                    "city": "Charleston",
                    "state": "SC",
                    "postal_code": "29405",
                    "country": "USA",
                },
                "payment_terms_code": "NET30",
                "currency": "USD",
                "account_manager": "T. Marsh",
                "status": "ACTIVE",
                "opened_on": "2025-02-03",
                "closed_on": None,
                "external_erp_reference": "ERP-90110",
                "created_at": "2025-02-03T16:10:00+00:00",
                "updated_at": "2025-02-03T16:10:00+00:00",
            },
        }
        data["contacts"] = {
            "cont_000001": {
                "contact_reference": "cont_000001",
                "organization_reference": "org_000001",
                "primary_account_reference": "acct_000001",
                "first_name": "Dana",
                "last_name": "Whitfield",
                "email": "dana.whitfield@cypressridgewater.example",
                "phone": "+1-843-555-0177",
                "job_title": "Maintenance Planner",
                "role_code": "MAINTENANCE_TECH",
                "status": "ACTIVE",
                "notes": "Primary parts contact for Plant 2",
                "source_of_record": "ADMINISTRATOR",
                "created_at": "2024-03-11T14:22:09+00:00",
                "updated_at": "2026-05-02T13:10:00+00:00",
            },
            "cont_000002": {
                "contact_reference": "cont_000002",
                "organization_reference": "org_000001",
                "primary_account_reference": "acct_000002",
                "first_name": "Marcus",
                "last_name": "Bell",
                "email": "marcus.bell@cypressridgewater.example",
                "phone": "+1-843-555-0161",
                "job_title": "Stores Supervisor",
                "role_code": "BUYER",
                "status": "ACTIVE",
                "notes": None,
                "source_of_record": "ADMINISTRATOR",
                "created_at": "2024-04-02T12:00:00+00:00",
                "updated_at": "2024-04-02T12:00:00+00:00",
            },
            "cont_000003": {
                "contact_reference": "cont_000003",
                "organization_reference": "org_000001",
                "primary_account_reference": None,
                "first_name": "Purchasing",
                "last_name": "Inbox",
                "email": "purchasing@cypressridgewater.example",
                "phone": None,
                "job_title": "Shared purchasing mailbox",
                "role_code": "ACCOUNTS_PAYABLE",
                "status": "ACTIVE",
                "notes": "Shared mailbox; not a person",
                "source_of_record": "ADMINISTRATOR",
                "created_at": "2024-05-20T09:30:00+00:00",
                "updated_at": "2024-05-20T09:30:00+00:00",
            },
            "cont_000004": {
                "contact_reference": "cont_000004",
                "organization_reference": "org_000001",
                "primary_account_reference": "acct_000001",
                "first_name": "Owen",
                "last_name": "Tate",
                "email": "owen.tate@cypressridgewater.example",
                "phone": "+1-843-555-0155",
                "job_title": "Plant 2 Site Manager",
                "role_code": "SITE_MANAGER",
                "status": "ACTIVE",
                "notes": None,
                "source_of_record": "ADMINISTRATOR",
                "created_at": "2024-06-14T10:05:00+00:00",
                "updated_at": "2024-06-14T10:05:00+00:00",
            },
            "cont_000005": {
                "contact_reference": "cont_000005",
                "organization_reference": "org_000002",
                "primary_account_reference": "acct_000003",
                "first_name": "Lena",
                "last_name": "Ortiz",
                "email": "lena.ortiz@bluewaterutility.example",
                "phone": "+1-843-555-0121",
                "job_title": "Procurement Manager",
                "role_code": "PROCUREMENT_MANAGER",
                "status": "ACTIVE",
                "notes": None,
                "source_of_record": "ADMINISTRATOR",
                "created_at": "2025-02-03T16:10:00+00:00",
                "updated_at": "2025-02-03T16:10:00+00:00",
            },
        }
        data["entitlements"] = {
            "ent_000001": {
                "entitlement_reference": "ent_000001",
                "account_reference": "acct_000001",
                "version": 1,
                "support_level_code": "STANDARD",
                "parts_coverage_code": "NOT_COVERED",
                "first_response_business_hours": 8,
                "calendar_code": "SUPPORT_HOURS_ET",
                "coverage_starts_on": "2025-01-01",
                "coverage_ends_on": "2025-12-31",
                "status": "SUPERSEDED",
                "supersedes_reference": None,
                "superseded_by_reference": "ent_000002",
                "reason_code": "CONTRACT_RENEWAL",
                "reason_note": "Initial standard coverage",
                "recorded_at": "2024-12-19T15:00:00+00:00",
                "recorded_by": OPERATOR,
            },
            "ent_000002": {
                "entitlement_reference": "ent_000002",
                "account_reference": "acct_000001",
                "version": 2,
                "support_level_code": "PREMIUM",
                "parts_coverage_code": "COVERED",
                "first_response_business_hours": 4,
                "calendar_code": "SUPPORT_HOURS_ET",
                "coverage_starts_on": "2026-01-01",
                "coverage_ends_on": "2026-12-31",
                "status": "ACTIVE",
                "supersedes_reference": "ent_000001",
                "superseded_by_reference": None,
                "reason_code": "NEGOTIATED_SLA",
                "reason_note": "Premium renewal with 4-hour target",
                "recorded_at": "2025-12-18T15:02:00+00:00",
                "recorded_by": OPERATOR,
            },
            "ent_000003": {
                "entitlement_reference": "ent_000003",
                "account_reference": "acct_000002",
                "version": 1,
                "support_level_code": "STANDARD",
                "parts_coverage_code": "NOT_COVERED",
                "first_response_business_hours": 8,
                "calendar_code": "SUPPORT_HOURS_ET",
                "coverage_starts_on": "2026-01-01",
                "coverage_ends_on": "2026-12-31",
                "status": "ACTIVE",
                "supersedes_reference": None,
                "superseded_by_reference": None,
                "reason_code": "CUSTOMER_REQUEST",
                "reason_note": "Stores counter coverage",
                "recorded_at": "2025-12-20T14:00:00+00:00",
                "recorded_by": OPERATOR,
            },
        }
        data["account_events"] = {
            "evt_000001": {
                "event_reference": "evt_000001",
                "account_reference": "acct_000001",
                "event_type_code": "CONTRACT_RENEWAL",
                "occurred_on": "2026-01-05",
                "summary": "Annual parts and service contract renewed",
                "contact_reference": None,
                "prior_account_status": None,
                "status": "RECORDED",
                "revision": 1,
                "superseded_revision_reference": None,
                "replaced_by_reference": None,
                "void_reason_code": None,
                "void_note": None,
                "recorded_at": "2026-01-05T15:20:00+00:00",
                "recorded_by": OPERATOR,
            },
            "evt_000002": {
                "event_reference": "evt_000002",
                "account_reference": "acct_000001",
                "event_type_code": "ACCOUNT_OWNER_CHANGE",
                "occurred_on": "2026-04-02",
                "summary": "Account manager changed to R. Ellison",
                "contact_reference": None,
                "prior_account_status": None,
                "status": "RECORDED",
                "revision": 1,
                "superseded_revision_reference": None,
                "replaced_by_reference": None,
                "void_reason_code": None,
                "void_note": None,
                "recorded_at": "2026-04-02T13:45:00+00:00",
                "recorded_by": OPERATOR,
            },
            "evt_000003": {
                "event_reference": "evt_000003",
                "account_reference": "acct_000001",
                "event_type_code": "WARRANTY_REGISTRATION",
                "occurred_on": "2026-06-30",
                "summary": "Warranty registered for replacement seal kit",
                "contact_reference": "cont_000001",
                "prior_account_status": None,
                "status": "RECORDED",
                "revision": 1,
                "superseded_revision_reference": None,
                "replaced_by_reference": None,
                "void_reason_code": None,
                "void_note": None,
                "recorded_at": "2026-06-30T19:41:00+00:00",
                "recorded_by": OPERATOR,
            },
            "evt_000004": {
                "event_reference": "evt_000004",
                "account_reference": "acct_000002",
                "event_type_code": "BILLING_PROFILE_CHANGE",
                "occurred_on": "2026-05-12",
                "summary": "Stores account moved to consolidated billing",
                "contact_reference": None,
                "prior_account_status": None,
                "status": "RECORDED",
                "revision": 1,
                "superseded_revision_reference": None,
                "replaced_by_reference": None,
                "void_reason_code": None,
                "void_note": None,
                "recorded_at": "2026-05-12T18:00:00+00:00",
                "recorded_by": OPERATOR,
            },
        }
        data["master_data_revisions"] = {
            "rev_000001": {
                "revision_reference": "rev_000001",
                "entity_type": "ORGANIZATION",
                "entity_reference": "org_000001",
                "reason_code": "CUSTOMER_REQUEST",
                "reason_note": "Corrected headquarters street",
                "changed_fields": [
                    {
                        "field": "address.street",
                        "previous": "4100 Cypress Ridge Road",
                        "new": "4100 Cypress Ridge Rd",
                    }
                ],
                "changed_at": "2026-07-06T18:03:41+00:00",
                "changed_by": OPERATOR,
            },
            "rev_000002": {
                "revision_reference": "rev_000002",
                "entity_type": "ACCOUNT",
                "entity_reference": "acct_000001",
                "reason_code": "WRONG_ACCOUNT",
                "reason_note": "Account manager corrected",
                "changed_fields": [
                    {
                        "field": "account_manager",
                        "previous": "T. Marsh",
                        "new": "R. Ellison",
                    }
                ],
                "changed_at": "2026-07-06T18:03:41+00:00",
                "changed_by": OPERATOR,
            },
            "rev_000003": {
                "revision_reference": "rev_000003",
                "entity_type": "CONTACT",
                "entity_reference": "cont_000001",
                "reason_code": "CUSTOMER_REQUEST",
                "reason_note": "Title updated after promotion",
                "changed_fields": [
                    {
                        "field": "job_title",
                        "previous": "Maintenance Tech",
                        "new": "Maintenance Planner",
                    }
                ],
                "changed_at": "2026-05-02T13:10:00+00:00",
                "changed_by": OPERATOR,
            },
        }
        data["organization_seq"] = 2
        data["account_seq"] = 3
        data["contact_seq"] = 5
        data["entitlement_seq"] = 3
        data["event_seq"] = 4
        data["revision_seq"] = 3
        self.config = MainModel(**data)

    # ------------------------------------------------------------------
    # internal helpers
    # ------------------------------------------------------------------
    def _local_now(self) -> datetime:
        return datetime.fromisoformat(self.config.current_time).astimezone(LOCAL_TZ)

    def _today(self) -> str:
        return self._local_now().date().isoformat()

    def _next_id(self, data: dict, prefix: str, seq_key: str, collection: str) -> str:
        seq = int(data.get(seq_key) or 0)
        taken = data.get(collection) or {}
        while True:
            seq += 1
            candidate = f"{prefix}{seq:06d}"
            if candidate not in taken:
                break
        data[seq_key] = seq
        return candidate

    def _append_revision(
        self,
        data: dict,
        entity_type: str,
        entity_reference: str,
        reason_code: str,
        reason_note: Optional[str],
        changed: List[dict],
    ) -> str:
        ref = self._next_id(data, "rev_", "revision_seq", "master_data_revisions")
        data["master_data_revisions"][ref] = {
            "revision_reference": ref,
            "entity_type": entity_type,
            "entity_reference": entity_reference,
            "reason_code": reason_code,
            "reason_note": reason_note,
            "changed_fields": changed,
            "changed_at": data["current_time"],
            "changed_by": OPERATOR,
        }
        return ref

    def _install(self, data: dict) -> None:
        validated = MainModel(**data)
        json.dumps(validated.model_dump())
        self.config = validated

    def _org_payload(self, org: Organization) -> dict:
        return {
            "organization_reference": org.organization_reference,
            "legal_name": org.legal_name,
            "display_name": org.display_name,
            "domain_names": list(org.domain_names),
            "website": org.website,
            "sector_code": org.sector_code,
            "address": org.address.model_dump(),
            "main_phone": org.main_phone,
            "tags": list(org.tags),
            "status": org.status,
            "notes": org.notes,
            "created_at": org.created_at,
            "updated_at": org.updated_at,
        }

    def _account_payload(self, acct: Account) -> dict:
        return {
            "account_reference": acct.account_reference,
            "account_number": acct.account_number,
            "organization_reference": acct.organization_reference,
            "site_name": acct.site_name,
            "billing_address": acct.billing_address.model_dump(),
            "payment_terms_code": acct.payment_terms_code,
            "currency": acct.currency,
            "account_manager": acct.account_manager,
            "status": acct.status,
            "opened_on": acct.opened_on,
            "closed_on": acct.closed_on,
            "external_erp_reference": acct.external_erp_reference,
            "created_at": acct.created_at,
            "updated_at": acct.updated_at,
        }

    def _contact_payload(self, contact: Contact) -> dict:
        org = self.config.organizations.get(contact.organization_reference)
        domains = [d.lower() for d in (org.domain_names if org else [])]
        payload = {
            "contact_reference": contact.contact_reference,
            "organization_reference": contact.organization_reference,
            "primary_account_reference": contact.primary_account_reference,
            "first_name": contact.first_name,
            "last_name": contact.last_name,
            "email": contact.email,
            "phone": contact.phone,
            "job_title": contact.job_title,
            "role_code": contact.role_code,
            "status": contact.status,
            "notes": contact.notes,
            "source_of_record": contact.source_of_record,
            "email_domain_matches_organization": _email_domain(contact.email) in domains,
            "created_at": contact.created_at,
            "updated_at": contact.updated_at,
        }
        return payload

    def _event_payload(self, event: AccountEvent) -> dict:
        return {
            "event_reference": event.event_reference,
            "account_reference": event.account_reference,
            "event_type_code": event.event_type_code,
            "occurred_on": event.occurred_on,
            "summary": event.summary,
            "contact_reference": event.contact_reference,
            "prior_account_status": event.prior_account_status,
            "status": event.status,
            "revision": event.revision,
            "superseded_revision_reference": event.superseded_revision_reference,
            "replaced_by_reference": event.replaced_by_reference,
            "void_reason_code": event.void_reason_code,
            "void_note": event.void_note,
            "recorded_at": event.recorded_at,
            "recorded_by": event.recorded_by,
        }

    def _projected_status(self, ent: EntitlementVersion, day: str) -> str:
        if ent.status == "ACTIVE" and ent.coverage_ends_on and ent.coverage_ends_on >= ent.coverage_starts_on:
            if ent.coverage_ends_on < day:
                return "EXPIRED"
        return ent.status

    def _ent_payload(self, ent: EntitlementVersion, day: str) -> dict:
        return {
            "entitlement_reference": ent.entitlement_reference,
            "account_reference": ent.account_reference,
            "version": ent.version,
            "support_level_code": ent.support_level_code,
            "parts_coverage_code": ent.parts_coverage_code,
            "first_response_business_hours": ent.first_response_business_hours,
            "calendar_code": ent.calendar_code,
            "coverage_starts_on": ent.coverage_starts_on,
            "coverage_ends_on": ent.coverage_ends_on,
            "status": self._projected_status(ent, day),
            "supersedes_reference": ent.supersedes_reference,
            "superseded_by_reference": ent.superseded_by_reference,
            "reason_code": ent.reason_code,
            "reason_note": ent.reason_note,
            "recorded_at": ent.recorded_at,
            "recorded_by": ent.recorded_by,
        }

    def _account_versions(self, account_reference: str) -> List[EntitlementVersion]:
        rows = [
            e for e in self.config.entitlements.values() if e.account_reference == account_reference
        ]
        return sorted(rows, key=lambda e: e.version)

    def _version_in_force(self, account_reference: str, day: str) -> Optional[EntitlementVersion]:
        best: Optional[EntitlementVersion] = None
        for ent in self._account_versions(account_reference):
            if _covers(self._ent_payload(ent, day), day):
                if best is None or ent.version > best.version:
                    best = ent
        return best

    def _history(self, entity_reference: str) -> List[dict]:
        rows = [
            r for r in self.config.master_data_revisions.values() if r.entity_reference == entity_reference
        ]
        rows.sort(key=lambda r: (r.changed_at, r.revision_reference))
        return [
            {
                "revision_reference": r.revision_reference,
                "reason_code": r.reason_code,
                "reason_note": r.reason_note,
                "changed_at": r.changed_at,
                "changed_by": r.changed_by,
                "changed_fields": [c.model_dump() for c in r.changed_fields],
            }
            for r in rows
        ]

    def _latest_event(self, account_reference: str) -> Optional[AccountEvent]:
        rows = [
            e
            for e in self.config.account_events.values()
            if e.account_reference == account_reference and e.status == "RECORDED"
        ]
        if not rows:
            return None
        rows.sort(key=lambda e: (e.occurred_on, e.recorded_at, e.event_reference))
        return rows[-1]

    def _open_hold(self, account_reference: str) -> Optional[AccountEvent]:
        rows = [
            e
            for e in self.config.account_events.values()
            if e.account_reference == account_reference and e.status == "RECORDED"
        ]
        rows.sort(key=lambda e: (e.occurred_on, e.recorded_at, e.event_reference))
        state = False
        for event in rows:
            if event.event_type_code == "CREDIT_HOLD_PLACED":
                state = True
            elif event.event_type_code == "CREDIT_HOLD_RELEASED":
                state = False
        if not state:
            return None
        for event in reversed(rows):
            if event.event_type_code == "CREDIT_HOLD_PLACED":
                return event
        return None

    def _change(self, field: str, previous, new) -> dict:
        return {"field": field, "previous": _as_text(previous), "new": _as_text(new)}

    def _in_force_in(self, data: dict, account_reference: str, day: str) -> Optional[dict]:
        best: Optional[dict] = None
        for ent in (data.get("entitlements") or {}).values():
            if ent.get("account_reference") != account_reference:
                continue
            if not _covers(ent, day):
                continue
            if best is None or int(ent.get("version") or 0) > int(best.get("version") or 0):
                best = ent
        return best

    def _lookup_org(self, reference):
        if not isinstance(reference, str) or not reference.startswith("org_"):
            return None, _err(
                "NOT_FOUND",
                "No organization with that reference.",
                "organization_reference",
            )
        org = self.config.organizations.get(reference)
        if org is None:
            return None, _err(
                "NOT_FOUND", "No organization with that reference.", "organization_reference"
            )
        return org, None

    def _lookup_account(self, reference):
        if not isinstance(reference, str) or not reference.startswith("acct_"):
            return None, _err(
                "NOT_FOUND", "No account with that reference.", "account_reference"
            )
        acct = self.config.accounts.get(reference)
        if acct is None:
            return None, _err("NOT_FOUND", "No account with that reference.", "account_reference")
        return acct, None

    def _lookup_contact(self, reference):
        if not isinstance(reference, str) or not reference.startswith("cont_"):
            return None, _err("NOT_FOUND", "No contact with that reference.", "contact_reference")
        contact = self.config.contacts.get(reference)
        if contact is None:
            return None, _err(
                "NOT_FOUND", "No contact with that reference.", "contact_reference"
            )
        return contact, None

    def _lookup_entitlement(self, reference):
        if not isinstance(reference, str) or not reference.startswith("ent_"):
            return None, _err(
                "NOT_FOUND", "No entitlement with that reference.", "entitlement_reference"
            )
        ent = self.config.entitlements.get(reference)
        if ent is None:
            return None, _err(
                "NOT_FOUND", "No entitlement with that reference.", "entitlement_reference"
            )
        return ent, None

    def _lookup_event(self, reference):
        if not isinstance(reference, str) or not reference.startswith("evt_"):
            return None, _err("NOT_FOUND", "No account event with that reference.", "event_reference")
        event = self.config.account_events.get(reference)
        if event is None:
            return None, _err(
                "NOT_FOUND", "No account event with that reference.", "event_reference"
            )
        return event, None

    def _org_level_support(self, org_ref: str, day: str) -> dict:
        return {
            acct.account_reference: self._support_level_for(acct.account_reference, day)
            for acct in sorted(
                [a for a in self.config.accounts.values() if a.organization_reference == org_ref],
                key=lambda a: a.account_reference,
            )
        }

    def _support_level_for(self, account_reference: str, day: str) -> Optional[str]:
        ent = self._version_in_force(account_reference, day)
        return ent.support_level_code if ent else None

    # ------------------------------------------------------------------
    # read tools
    # ------------------------------------------------------------------
    @tool
    def get_reference_data(self) -> dict:
        """Return the closed catalogs, fixed time zone and support hours, and the current instant.

        Every code used by another call comes from this catalog; read it before recording a code.

        Returns:
            dict: current_time and its local rendering, time_zone, support_hours, contact_roles,
            account_statuses, account_event_types with their status effect, support_levels with
            default first-response business hours, parts_coverage_codes, entitlement_statuses,
            business_hours_calendars, reason_codes, payment_terms, sector_codes and
            blocked_public_domains.
        """
        local = self._local_now()
        return {
            "current_time": self.config.current_time,
            "local_time": local.isoformat(),
            "time_zone": TIME_ZONE,
            "support_hours": {
                "open": SUPPORT_OPEN,
                "close": SUPPORT_CLOSE,
                "open_days": list(OPEN_DAYS),
            },
            "contact_roles": list(CONTACT_ROLES),
            "account_statuses": list(ACCOUNT_STATUSES),
            "account_event_types": [
                {"code": code, "sets_account_status": EVENT_TYPE_EFFECTS[code]}
                for code in EVENT_TYPES
            ],
            "support_levels": [
                {"code": code, "default_first_response_business_hours": hours}
                for code, hours in SUPPORT_LEVEL_HOURS.items()
            ],
            "parts_coverage_codes": list(PARTS_COVERAGE_CODES),
            "entitlement_statuses": list(ENTITLEMENT_STATUSES),
            "business_hours_calendars": [_calendar_payload()],
            "reason_codes": list(REASON_CODES),
            "payment_terms": list(PAYMENT_TERMS),
            "sector_codes": list(SECTOR_CODES),
            "blocked_public_domains": list(BLOCKED_PUBLIC_DOMAINS),
        }

    @tool
    def search_customers(
        self,
        email: Optional[str] = None,
        domain: Optional[str] = None,
        organization_name: Optional[str] = None,
        account_number: Optional[str] = None,
        contact_name: Optional[str] = None,
        organization_reference: Optional[str] = None,
        account_reference: Optional[str] = None,
        contact_reference: Optional[str] = None,
        page: Optional[int] = None,
        per_page: Optional[int] = None,
    ) -> dict:
        """Search the customer master and return separate organization, account and contact lists.

        Filters combine with AND; at least one is required. An email match is only a search aid
        and never proves identity. Results are never merged, and ambiguous is true when more than
        one candidate matches in any list.

        Args:
            email: Email address matched exactly, case-insensitively, on contact emails.
            domain: Email domain matched against organization domains and contact email domains.
            organization_name: Substring of the organization legal or display name.
            account_number: Exact Palmetto account number, case-insensitive.
            contact_name: Substring of a contact first or last name.
            organization_reference: Exact organization reference, e.g. org_000001.
            account_reference: Exact account reference, e.g. acct_000001.
            contact_reference: Exact contact reference, e.g. cont_000001.
            page: 1-based page number for each list, default 1.
            per_page: Rows per list per page, default 25, maximum 100.

        Returns:
            dict: ambiguous flag, page, per_page, the three candidate lists with their references,
            and total counts per list; rows are truncated to the requested page.
        """
        filters = [
            email,
            domain,
            organization_name,
            account_number,
            contact_name,
            organization_reference,
            account_reference,
            contact_reference,
        ]
        if all(value is None for value in filters):
            return _err(
                "NO_SEARCH_FILTER", "At least one search filter is required.", None
            )
        for name, value in zip(
            [
                "email",
                "domain",
                "organization_name",
                "account_number",
                "contact_name",
                "organization_reference",
                "account_reference",
                "contact_reference",
            ],
            filters,
        ):
            if value is not None and not isinstance(value, str):
                return _err("INVALID_TYPE", f"{name} must be a string.", name)
        if page is not None and (isinstance(page, bool) or not isinstance(page, int)):
            return _err("INVALID_TYPE", "page must be an integer.", "page")
        if per_page is not None and (isinstance(per_page, bool) or not isinstance(per_page, int)):
            return _err("INVALID_TYPE", "per_page must be an integer.", "per_page")
        page = 1 if page is None else page
        per_page = 25 if per_page is None else per_page
        if page < 1:
            return _err("INVALID_PAGE", "page must be 1 or greater.", "page")
        if per_page < 1 or per_page > 100:
            return _err("INVALID_PAGE", "per_page must be between 1 and 100.", "per_page")

        email_key = email.lower() if isinstance(email, str) else None
        domain_key = domain.lower() if isinstance(domain, str) else None
        name_key = organization_name.lower() if isinstance(organization_name, str) else None
        number_key = account_number.lower() if isinstance(account_number, str) else None
        person_key = contact_name.lower() if isinstance(contact_name, str) else None

        def org_domain_match(org: Organization) -> bool:
            return domain_key in [d.lower() for d in org.domain_names] if domain_key else True

        def org_name_match(org: Organization) -> bool:
            if name_key is None:
                return True
            return name_key in org.legal_name.lower() or name_key in org.display_name.lower()

        def contact_name_match(contact: Contact) -> bool:
            if person_key is None:
                return True
            return person_key in contact.first_name.lower() or person_key in contact.last_name.lower()

        accounts_by_org: Dict[str, List[Account]] = {}
        for acct in self.config.accounts.values():
            accounts_by_org.setdefault(acct.organization_reference, []).append(acct)
        contacts_by_org: Dict[str, List[Contact]] = {}
        for contact in self.config.contacts.values():
            contacts_by_org.setdefault(contact.organization_reference, []).append(contact)

        orgs: List[Organization] = []
        for org in self.config.organizations.values():
            ok = org_domain_match(org) and org_name_match(org)
            if organization_reference is not None:
                ok = ok and org.organization_reference == organization_reference
            if email_key is not None:
                ok = ok and _email_domain(email_key) in [d.lower() for d in org.domain_names]
            if account_number is not None:
                ok = ok and any(
                    a.account_number.lower() == number_key for a in accounts_by_org.get(org.organization_reference, [])
                )
            if account_reference is not None:
                ok = ok and any(
                    a.account_reference == account_reference
                    for a in accounts_by_org.get(org.organization_reference, [])
                )
            if contact_reference is not None:
                ok = ok and any(
                    c.contact_reference == contact_reference
                    for c in contacts_by_org.get(org.organization_reference, [])
                )
            if person_key is not None:
                ok = ok and any(
                    contact_name_match(c) for c in contacts_by_org.get(org.organization_reference, [])
                )
            if ok:
                orgs.append(org)

        accts: List[Account] = []
        for acct in self.config.accounts.values():
            org = self.config.organizations.get(acct.organization_reference)
            ok = True
            if org is None:
                ok = False
            else:
                ok = org_domain_match(org) and org_name_match(org)
            if account_reference is not None:
                ok = ok and acct.account_reference == account_reference
            if account_number is not None:
                ok = ok and acct.account_number.lower() == number_key
            if organization_reference is not None:
                ok = ok and acct.organization_reference == organization_reference
            if email_key is not None:
                ok = ok and _email_domain(email_key) in [
                    d.lower() for d in (org.domain_names if org else [])
                ]
            if contact_reference is not None:
                contact = self.config.contacts.get(contact_reference)
                ok = ok and contact is not None and contact.primary_account_reference == acct.account_reference
            if person_key is not None:
                ok = ok and any(
                    c.primary_account_reference == acct.account_reference and contact_name_match(c)
                    for c in self.config.contacts.values()
                )
            if ok:
                accts.append(acct)

        contacts: List[Contact] = []
        for contact in self.config.contacts.values():
            org = self.config.organizations.get(contact.organization_reference)
            ok = contact_name_match(contact)
            if contact_reference is not None:
                ok = ok and contact.contact_reference == contact_reference
            if email_key is not None:
                ok = ok and contact.email.lower() == email_key
            if domain_key is not None:
                ok = ok and _email_domain(contact.email) == domain_key
            if organization_reference is not None:
                ok = ok and contact.organization_reference == organization_reference
            if organization_name is not None:
                ok = ok and org is not None and org_name_match(org)
            if account_reference is not None:
                ok = ok and contact.primary_account_reference == account_reference
            if account_number is not None:
                primary = self.config.accounts.get(contact.primary_account_reference or "")
                ok = ok and primary is not None and primary.account_number.lower() == number_key
            if ok:
                contacts.append(contact)

        orgs.sort(key=lambda o: o.organization_reference)
        accts.sort(key=lambda a: a.account_reference)
        contacts.sort(key=lambda c: c.contact_reference)
        day = self._today()

        def page_slice(rows: List) -> List:
            start = (page - 1) * per_page
            return rows[start : start + per_page]

        org_rows = [
            {
                "organization_reference": o.organization_reference,
                "legal_name": o.legal_name,
                "display_name": o.display_name,
                "domain_names": list(o.domain_names),
                "sector_code": o.sector_code,
                "status": o.status,
            }
            for o in page_slice(orgs)
        ]
        account_rows = [
            {
                "account_reference": a.account_reference,
                "account_number": a.account_number,
                "organization_reference": a.organization_reference,
                "site_name": a.site_name,
                "status": a.status,
                "current_support_level_code": self._support_level_for(a.account_reference, day),
            }
            for a in page_slice(accts)
        ]
        contact_rows = []
        for c in page_slice(contacts):
            org = self.config.organizations.get(c.organization_reference)
            domains = [d.lower() for d in (org.domain_names if org else [])]
            contact_rows.append(
                {
                    "contact_reference": c.contact_reference,
                    "first_name": c.first_name,
                    "last_name": c.last_name,
                    "email": c.email,
                    "organization_reference": c.organization_reference,
                    "primary_account_reference": c.primary_account_reference,
                    "role_code": c.role_code,
                    "status": c.status,
                    "email_domain_matches_organization": _email_domain(c.email) in domains,
                }
            )
        return {
            "ambiguous": len(orgs) > 1 or len(accts) > 1 or len(contacts) > 1,
            "page": page,
            "per_page": per_page,
            "organizations": org_rows,
            "accounts": account_rows,
            "contacts": contact_rows,
            "total": {
                "organizations": len(orgs),
                "accounts": len(accts),
                "contacts": len(contacts),
            },
        }

    @tool
    def get_organization(self, organization_reference: str) -> dict:
        """Read one organization with its accounts, contacts and retained change history.

        Args:
            organization_reference: Organization reference from search_customers, e.g. org_000001.

        Returns:
            dict: organization profile with address, domains, tags, notes and status; accounts with
            account number, status and current support level; contacts with role and status; and
            change_history rows carrying reason codes and changed fields.
        """
        org, error = self._lookup_org(organization_reference)
        if error:
            return error
        day = self._today()
        accts = sorted(
            [a for a in self.config.accounts.values() if a.organization_reference == org.organization_reference],
            key=lambda a: a.account_reference,
        )
        contacts = sorted(
            [c for c in self.config.contacts.values() if c.organization_reference == org.organization_reference],
            key=lambda c: c.contact_reference,
        )
        return {
            "organization": self._org_payload(org),
            "accounts": [
                {
                    "account_reference": a.account_reference,
                    "account_number": a.account_number,
                    "site_name": a.site_name,
                    "status": a.status,
                    "current_support_level_code": self._support_level_for(a.account_reference, day),
                }
                for a in accts
            ],
            "contacts": [
                {
                    "contact_reference": c.contact_reference,
                    "first_name": c.first_name,
                    "last_name": c.last_name,
                    "email": c.email,
                    "role_code": c.role_code,
                    "status": c.status,
                    "primary_account_reference": c.primary_account_reference,
                }
                for c in contacts
            ],
            "change_history": self._history(org.organization_reference),
        }

    @tool
    def get_account(self, account_reference: str) -> dict:
        """Read one account with billing facts, current entitlement, recent events and contacts.

        Args:
            account_reference: Account reference from search_customers or get_organization,
                e.g. acct_000001.

        Returns:
            dict: account profile, entitlement_summary for the current local date (or null with an
            as_of_date), the five most recent account event revisions newest first, linked contacts
            whose primary account is this account, and change_history.
        """
        acct, error = self._lookup_account(account_reference)
        if error:
            return error
        day = self._today()
        ent = self._version_in_force(acct.account_reference, day)
        summary = None
        if ent is not None:
            payload = self._ent_payload(ent, day)
            summary = {
                "entitlement_reference": payload["entitlement_reference"],
                "version": payload["version"],
                "support_level_code": payload["support_level_code"],
                "parts_coverage_code": payload["parts_coverage_code"],
                "first_response_business_hours": payload["first_response_business_hours"],
                "calendar_code": payload["calendar_code"],
                "coverage_starts_on": payload["coverage_starts_on"],
                "coverage_ends_on": payload["coverage_ends_on"],
                "status": payload["status"],
                "as_of_date": day,
            }
        events = [
            e
            for e in self.config.account_events.values()
            if e.account_reference == acct.account_reference
        ]
        events.sort(key=lambda e: (e.occurred_on, e.recorded_at, e.event_reference), reverse=True)
        contacts = sorted(
            [
                c
                for c in self.config.contacts.values()
                if c.primary_account_reference == acct.account_reference
            ],
            key=lambda c: c.contact_reference,
        )
        return {
            "account": self._account_payload(acct),
            "entitlement_summary": summary,
            "recent_events": [
                {
                    "event_reference": e.event_reference,
                    "event_type_code": e.event_type_code,
                    "occurred_on": e.occurred_on,
                    "summary": e.summary,
                    "status": e.status,
                    "revision": e.revision,
                }
                for e in events[:5]
            ],
            "contacts": [
                {
                    "contact_reference": c.contact_reference,
                    "first_name": c.first_name,
                    "last_name": c.last_name,
                    "email": c.email,
                    "role_code": c.role_code,
                    "status": c.status,
                }
                for c in contacts
            ],
            "change_history": self._history(acct.account_reference),
        }

    @tool
    def get_contact(self, contact_reference: str) -> dict:
        """Read one contact's identity, organization and account links, status and change history.

        Args:
            contact_reference: Contact reference from search_customers or get_organization,
                e.g. cont_000001.

        Returns:
            dict: contact identity with organization_reference, primary_account_reference, role,
            status, source_of_record, email_domain_matches_organization, plus change_history rows
            with their reason codes and changed fields.
        """
        contact, error = self._lookup_contact(contact_reference)
        if error:
            return error
        return {
            "contact": self._contact_payload(contact),
            "change_history": self._history(contact.contact_reference),
        }

    @tool
    def get_entitlement(self, account_reference: str, as_of_date: Optional[str] = None) -> dict:
        """Read which entitlement version covers a service date, with no due timestamp.

        Args:
            account_reference: Account reference such as acct_000001.
            as_of_date: Local calendar date YYYY-MM-DD to evaluate; defaults to the current local
                date. A version covers a date when its coverage window contains it, end inclusive.

        Returns:
            dict: account_reference, as_of_date, in_force, none_reason, the governing entitlement or
            null, support_covered, parts_covered, parts_coverage_status, business_hours_calendar and
            history of every other version newest first. Never returns a due date.
        """
        acct, error = self._lookup_account(account_reference)
        if error:
            return error
        if as_of_date is None:
            day = self._today()
        else:
            parsed, error = _date_or_error(as_of_date, "as_of_date")
            if error:
                return error
            day = parsed.isoformat()
        ent = self._version_in_force(acct.account_reference, day)
        versions = self._account_versions(acct.account_reference)
        none_reason = None
        if ent is None:
            if not versions:
                none_reason = "NEVER_ENTITLED"
            elif all(v.coverage_starts_on > day for v in versions):
                none_reason = "NOT_YET_EFFECTIVE"
            else:
                none_reason = "EXPIRED_OR_ENDED"
        payload = self._ent_payload(ent, day) if ent is not None else None
        support_covered = payload is not None
        parts_status = payload["parts_coverage_code"] if payload else "NOT_COVERED"
        return {
            "account_reference": acct.account_reference,
            "as_of_date": day,
            "in_force": support_covered,
            "none_reason": none_reason,
            "entitlement": payload,
            "support_covered": support_covered,
            "parts_covered": support_covered and parts_status != "NOT_COVERED",
            "parts_coverage_status": parts_status,
            "business_hours_calendar": {
                "code": "SUPPORT_HOURS_ET",
                "time_zone": TIME_ZONE,
                "open_days": list(OPEN_DAYS),
                "start": SUPPORT_OPEN,
                "end": SUPPORT_CLOSE,
                "holiday_exclusions": [],
            },
            "history": [
                {
                    "entitlement_reference": v.entitlement_reference,
                    "version": v.version,
                    "support_level_code": v.support_level_code,
                    "parts_coverage_code": v.parts_coverage_code,
                    "coverage_starts_on": v.coverage_starts_on,
                    "coverage_ends_on": v.coverage_ends_on,
                    "status": self._projected_status(v, day),
                }
                for v in sorted(versions, key=lambda v: v.version, reverse=True)
                if ent is None or v.entitlement_reference != ent.entitlement_reference
            ],
        }

    @tool
    def list_account_events(
        self,
        account_reference: Optional[str] = None,
        organization_reference: Optional[str] = None,
        occurred_from: Optional[str] = None,
        occurred_to: Optional[str] = None,
        event_types: Optional[List[str]] = None,
        page: Optional[int] = None,
        per_page: Optional[int] = None,
    ) -> dict:
        """List dated account events for one account or an organization's accounts, newest first.

        Args:
            account_reference: Account reference to list events for; mutually exclusive with
                organization_reference.
            organization_reference: Organization reference to list events across its accounts.
            occurred_from: Inclusive local start date YYYY-MM-DD.
            occurred_to: Inclusive local end date YYYY-MM-DD.
            event_types: Event type codes to include; omit for all types.
            page: 1-based page number, default 1.
            per_page: Rows per page, default 25, maximum 100.

        Returns:
            dict: page, per_page, total matching events and events newest first, each carrying its
            event reference, account reference, type, occurred_on, status, revision, void fields
            and prior_account_status where the type changed account status.
        """
        if (account_reference is None) == (organization_reference is None):
            return _err(
                "INVALID_SCOPE",
                "Supply exactly one of account_reference or organization_reference.",
                "account_reference",
            )
        if account_reference is not None:
            acct, error = self._lookup_account(account_reference)
            if error:
                return error
            scoped = [acct.account_reference]
        else:
            org, error = self._lookup_org(organization_reference)
            if error:
                return error
            scoped = sorted(
                a.account_reference
                for a in self.config.accounts.values()
                if a.organization_reference == org.organization_reference
            )
        lower = None
        upper = None
        if occurred_from is not None:
            parsed, error = _date_or_error(occurred_from, "occurred_from")
            if error:
                return error
            lower = parsed.isoformat()
        if occurred_to is not None:
            parsed, error = _date_or_error(occurred_to, "occurred_to")
            if error:
                return error
            upper = parsed.isoformat()
        wanted: Optional[List[str]] = None
        if event_types is not None:
            wanted, error = _str_list(event_types, "event_types")
            if error:
                return error
            unknown = [code for code in wanted if code not in EVENT_TYPES]
            if unknown:
                return _err(
                    "UNKNOWN_EVENT_TYPE",
                    f"Unknown event type code(s): {', '.join(sorted(unknown))}.",
                    "event_types",
                )
        if page is not None and (isinstance(page, bool) or not isinstance(page, int)):
            return _err("INVALID_TYPE", "page must be an integer.", "page")
        if per_page is not None and (isinstance(per_page, bool) or not isinstance(per_page, int)):
            return _err("INVALID_TYPE", "per_page must be an integer.", "per_page")
        page = 1 if page is None else page
        per_page = 25 if per_page is None else per_page
        if page < 1:
            return _err("INVALID_PAGE", "page must be 1 or greater.", "page")
        if per_page < 1 or per_page > 100:
            return _err("INVALID_PAGE", "per_page must be between 1 and 100.", "per_page")
        rows = [
            e for e in self.config.account_events.values() if e.account_reference in scoped
        ]
        if lower is not None:
            rows = [e for e in rows if e.occurred_on >= lower]
        if upper is not None:
            rows = [e for e in rows if e.occurred_on <= upper]
        if wanted is not None:
            rows = [e for e in rows if e.event_type_code in wanted]
        rows.sort(key=lambda e: (e.occurred_on, e.recorded_at, e.event_reference), reverse=True)
        start = (page - 1) * per_page
        return {
            "page": page,
            "per_page": per_page,
            "total": len(rows),
            "events": [self._event_payload(e) for e in rows[start : start + per_page]],
        }

    # ------------------------------------------------------------------
    # master-data write tools
    # ------------------------------------------------------------------
    @tool
    def create_organization(
        self,
        legal_name: str,
        display_name: Optional[str] = None,
        domain_names: Optional[List[str]] = None,
        sector_code: Optional[str] = None,
        address: Optional[Dict[str, str]] = None,
        main_phone: Optional[str] = None,
        tags: Optional[List[str]] = None,
        notes: Optional[str] = None,
    ) -> dict:
        """Onboard a new customer organization and issue its organization reference.

        Refuses a sector code outside the catalog, a domain already claimed by another organization,
        and any public consumer domain such as gmail.com.

        Args:
            legal_name: Registered legal name of the customer organization.
            display_name: Working name shown in reads; defaults to legal_name.
            domain_names: Email domains to claim, each claimable by one organization only.
            sector_code: Sector code from get_reference_data, such as MUNICIPAL_WATER.
            address: Headquarters address object with street, city, state, postal_code, country.
            main_phone: Main organization phone number.
            tags: Administrator tags for discovery.
            notes: Internal administrator notes, not customer-visible.

        Returns:
            dict: the created organization with its new organization_reference, status ACTIVE and
            timestamps; carry that reference to create_account and create_contact.
        """
        if not isinstance(legal_name, str) or not legal_name.strip():
            return _err("INVALID_ARGUMENT", "legal_name is required.", "legal_name")
        for name, value in [
            ("display_name", display_name),
            ("sector_code", sector_code),
            ("main_phone", main_phone),
            ("notes", notes),
        ]:
            if value is not None and not isinstance(value, str):
                return _err("INVALID_TYPE", f"{name} must be a string.", name)
        domains: List[str] = []
        if domain_names is not None:
            domains, error = _str_list(domain_names, "domain_names")
            if error:
                return error
        tag_list: List[str] = []
        if tags is not None:
            tag_list, error = _str_list(tags, "tags")
            if error:
                return error
        addr = {"street": "", "city": "", "state": "", "postal_code": "", "country": ""}
        if address is not None:
            addr, error = _address_or_error(address, "address")
            if error:
                return error
        if sector_code is not None and sector_code not in SECTOR_CODES:
            return _err(
                "UNKNOWN_SECTOR_CODE",
                f"Unknown sector code {sector_code!r}; use a code from get_reference_data.",
                "sector_code",
            )
        claimed: Dict[str, str] = {}
        for ref, org in self.config.organizations.items():
            for domain in org.domain_names:
                claimed[domain.lower()] = ref
        for domain in domains:
            key = domain.lower()
            if key in BLOCKED_PUBLIC_DOMAINS:
                return _err(
                    "PUBLIC_DOMAIN_NOT_CLAIMABLE",
                    f"{domain} is a public consumer domain and cannot be claimed by an organization.",
                    "domain_names",
                )
            if key in claimed:
                return _err(
                    "DOMAIN_ALREADY_CLAIMED",
                    f"Domain {domain} is already claimed by {claimed[key]}.",
                    "domain_names",
                )
            claimed[key] = "new"

        data = self.config.model_dump()
        ref = self._next_id(data, "org_", "organization_seq", "organizations")
        now = data["current_time"]
        data["organizations"][ref] = {
            "organization_reference": ref,
            "legal_name": legal_name,
            "display_name": display_name if display_name is not None else legal_name,
            "domain_names": domains,
            "website": None,
            "sector_code": sector_code,
            "address": addr,
            "main_phone": main_phone,
            "tags": tag_list,
            "status": "ACTIVE",
            "notes": notes,
            "created_at": now,
            "updated_at": now,
        }
        changed = [
            self._change("legal_name", None, legal_name),
            self._change("status", None, "ACTIVE"),
        ]
        if domains:
            changed.append(self._change("domain_names", None, domains))
        self._append_revision(
            data, "ORGANIZATION", ref, "ADMINISTRATOR_ENTRY", None, changed
        )
        self._install(data)
        return {"organization": self._org_payload(self.config.organizations[ref])}

    @tool
    def update_organization(
        self,
        organization_reference: str,
        reason_code: str,
        reason_note: Optional[str] = None,
        legal_name: Optional[str] = None,
        display_name: Optional[str] = None,
        domain_names: Optional[List[str]] = None,
        website: Optional[str] = None,
        sector_code: Optional[str] = None,
        address: Optional[Dict[str, str]] = None,
        main_phone: Optional[str] = None,
        tags: Optional[List[str]] = None,
        notes: Optional[str] = None,
        status: Optional[str] = None,
    ) -> dict:
        """Correct an organization's profile, domains, tags or status, retaining prior values.

        Every supplied field replaces the stored value and is recorded in change_history with the
        reason. Setting INACTIVE is refused while the organization still has ACTIVE or
        CREDIT_HOLD accounts; close those accounts through account events first.

        Args:
            organization_reference: Organization to correct, e.g. org_000001.
            reason_code: Reason code from get_reference_data, e.g. CUSTOMER_REQUEST.
            reason_note: Free-text explanation stored with the revision.
            legal_name: Corrected legal name.
            display_name: Corrected display name.
            domain_names: Replacement domain claim list.
            website: Corrected website URL.
            sector_code: Corrected sector code from get_reference_data.
            address: Corrected headquarters address object.
            main_phone: Corrected main phone number.
            tags: Replacement tag list.
            notes: Replacement internal notes.
            status: ACTIVE or INACTIVE.

        Returns:
            dict: the updated organization and changed_fields with previous and new values; the
            reason is readable afterwards through get_organization change_history.
        """
        org, error = self._lookup_org(organization_reference)
        if error:
            return error
        if not isinstance(reason_code, str) or not reason_code:
            return _err("INVALID_ARGUMENT", "reason_code is required.", "reason_code")
        if reason_code not in REASON_CODES:
            return _err(
                "UNKNOWN_REASON_CODE",
                f"Unknown reason code {reason_code!r}; use a code from get_reference_data.",
                "reason_code",
            )
        if reason_note is not None and not isinstance(reason_note, str):
            return _err("INVALID_TYPE", "reason_note must be a string.", "reason_note")
        for name, value in [
            ("legal_name", legal_name),
            ("display_name", display_name),
            ("website", website),
            ("sector_code", sector_code),
            ("main_phone", main_phone),
            ("notes", notes),
            ("status", status),
        ]:
            if value is not None and not isinstance(value, str):
                return _err("INVALID_TYPE", f"{name} must be a string.", name)
        supplied = [
            legal_name,
            display_name,
            domain_names,
            website,
            sector_code,
            address,
            main_phone,
            tags,
            notes,
            status,
        ]
        if all(value is None for value in supplied):
            return _err(
                "NO_CHANGES",
                "Supply at least one field to change.",
                None,
            )
        if legal_name is not None and not legal_name.strip():
            return _err("INVALID_ARGUMENT", "legal_name cannot be blank.", "legal_name")
        if status is not None and status not in ORGANIZATION_STATUSES:
            return _err(
                "INVALID_STATUS", "status must be ACTIVE or INACTIVE.", "status"
            )
        if sector_code is not None and sector_code not in SECTOR_CODES:
            return _err(
                "UNKNOWN_SECTOR_CODE",
                f"Unknown sector code {sector_code!r}; use a code from get_reference_data.",
                "sector_code",
            )
        domains: Optional[List[str]] = None
        if domain_names is not None:
            domains, error = _str_list(domain_names, "domain_names")
            if error:
                return error
        tag_list: Optional[List[str]] = None
        if tags is not None:
            tag_list, error = _str_list(tags, "tags")
            if error:
                return error
        addr = None
        if address is not None:
            addr, error = _address_or_error(address, "address")
            if error:
                return error
        if status == "INACTIVE":
            busy = sorted(
                a.account_reference
                for a in self.config.accounts.values()
                if a.organization_reference == org.organization_reference
                and a.status in ("ACTIVE", "CREDIT_HOLD")
            )
            if busy:
                return _err(
                    "ACTIVE_ACCOUNTS_PRESENT",
                    "Cannot set an organization INACTIVE while it has ACTIVE or CREDIT_HOLD "
                    f"accounts ({', '.join(busy)}); close them first.",
                    "status",
                )
        if domains is not None:
            claimed: Dict[str, str] = {}
            for ref, other in self.config.organizations.items():
                if ref == org.organization_reference:
                    continue
                for domain in other.domain_names:
                    claimed[domain.lower()] = ref
            for domain in domains:
                key = domain.lower()
                if key in BLOCKED_PUBLIC_DOMAINS:
                    return _err(
                        "PUBLIC_DOMAIN_NOT_CLAIMABLE",
                        f"{domain} is a public consumer domain and cannot be claimed by an "
                        "organization.",
                        "domain_names",
                    )
                if key in claimed:
                    return _err(
                        "DOMAIN_ALREADY_CLAIMED",
                        f"Domain {domain} is already claimed by {claimed[key]}.",
                        "domain_names",
                    )
                claimed[key] = org.organization_reference

        data = self.config.model_dump()
        row = data["organizations"][org.organization_reference]
        previous = {
            "legal_name": row["legal_name"],
            "display_name": row["display_name"],
            "domain_names": list(row["domain_names"]),
            "website": row["website"],
            "sector_code": row["sector_code"],
            "address": dict(row["address"]),
            "main_phone": row["main_phone"],
            "tags": list(row["tags"]),
            "notes": row["notes"],
            "status": row["status"],
        }
        new_values = {
            "legal_name": legal_name,
            "display_name": display_name,
            "domain_names": domains,
            "website": website,
            "sector_code": sector_code,
            "address": addr,
            "main_phone": main_phone,
            "tags": tag_list,
            "notes": notes,
            "status": status,
        }
        changed: List[dict] = []
        for key, value in new_values.items():
            if value is None:
                continue
            if previous[key] == value:
                continue
            changed.append(self._change(key, previous[key], value))
            row[key] = value
        if not changed:
            return _err(
                "NO_CHANGES", "Every supplied value already matches the stored record.", None
            )
        row["updated_at"] = data["current_time"]
        self._append_revision(
            data, "ORGANIZATION", org.organization_reference, reason_code, reason_note, changed
        )
        self._install(data)
        return {
            "organization": self._org_payload(self.config.organizations[org.organization_reference]),
            "changed_fields": changed,
        }

    @tool
    def create_account(
        self,
        organization_reference: str,
        account_number: str,
        site_name: str,
        billing_address: Dict[str, str],
        payment_terms_code: str,
        account_manager: str,
        opened_on: str,
        external_erp_reference: Optional[str] = None,
    ) -> dict:
        """Open a sold-to account under an active organization and issue its account reference.

        The new account starts ACTIVE with currency USD and no entitlement; record coverage later
        with set_entitlement. Refuses a duplicate account number, an INACTIVE organization, an
        unknown payment terms code, and an opened_on later than the current local date.

        Args:
            organization_reference: Existing ACTIVE organization reference, e.g. org_000001.
            account_number: Palmetto account number printed on orders, unique case-insensitively.
            site_name: Site or account name, such as Plant 2 - Hanahan.
            billing_address: Billing address object with street, city, state, postal_code, country.
            payment_terms_code: NET30, NET45 or PREPAID.
            account_manager: Palmetto account manager or owner name.
            opened_on: Local calendar date YYYY-MM-DD, not later than the current local date.
            external_erp_reference: Optional external ERP reference.

        Returns:
            dict: the created account with its new account_reference, account number, status ACTIVE
            and null closed_on; carry that reference to set_entitlement and create_contact.
        """
        org, error = self._lookup_org(organization_reference)
        if error:
            return error
        if org.status != "ACTIVE":
            return _err(
                "ORGANIZATION_INACTIVE",
                f"Organization {org.organization_reference} is INACTIVE; accounts cannot be opened "
                "under it.",
                "organization_reference",
            )
        for name, value in [
            ("account_number", account_number),
            ("site_name", site_name),
            ("payment_terms_code", payment_terms_code),
            ("account_manager", account_manager),
            ("opened_on", opened_on),
        ]:
            if not isinstance(value, str) or not value:
                return _err("INVALID_ARGUMENT", f"{name} is required.", name)
        if external_erp_reference is not None and not isinstance(external_erp_reference, str):
            return _err(
                "INVALID_TYPE", "external_erp_reference must be a string.", "external_erp_reference"
            )
        addr, error = _address_or_error(billing_address, "billing_address")
        if error:
            return error
        if payment_terms_code not in PAYMENT_TERMS:
            return _err(
                "UNKNOWN_PAYMENT_TERMS",
                f"Unknown payment terms {payment_terms_code!r}; use NET30, NET45 or PREPAID.",
                "payment_terms_code",
            )
        opened, error = _date_or_error(opened_on, "opened_on")
        if error:
            return error
        if opened.isoformat() > self._today():
            return _err(
                "OPENED_IN_FUTURE",
                f"opened_on {opened_on} is later than the current local date {self._today()}.",
                "opened_on",
            )
        for other in self.config.accounts.values():
            if other.account_number.lower() == account_number.lower():
                return _err(
                    "DUPLICATE_ACCOUNT_NUMBER",
                    f"Account number {account_number} is already used by {other.account_reference}.",
                    "account_number",
                )

        data = self.config.model_dump()
        ref = self._next_id(data, "acct_", "account_seq", "accounts")
        now = data["current_time"]
        data["accounts"][ref] = {
            "account_reference": ref,
            "account_number": account_number,
            "organization_reference": org.organization_reference,
            "site_name": site_name,
            "billing_address": addr,
            "payment_terms_code": payment_terms_code,
            "currency": "USD",
            "account_manager": account_manager,
            "status": "ACTIVE",
            "opened_on": opened.isoformat(),
            "closed_on": None,
            "external_erp_reference": external_erp_reference,
            "created_at": now,
            "updated_at": now,
        }
        changed = [
            self._change("account_number", None, account_number),
            self._change("organization_reference", None, org.organization_reference),
            self._change("status", None, "ACTIVE"),
        ]
        self._append_revision(data, "ACCOUNT", ref, "ADMINISTRATOR_ENTRY", None, changed)
        self._install(data)
        return {"account": self._account_payload(self.config.accounts[ref])}

    @tool
    def update_account(
        self,
        account_reference: str,
        reason_code: str,
        reason_note: Optional[str] = None,
        organization_reference: Optional[str] = None,
        account_number: Optional[str] = None,
        site_name: Optional[str] = None,
        billing_address: Optional[Dict[str, str]] = None,
        payment_terms_code: Optional[str] = None,
        account_manager: Optional[str] = None,
        external_erp_reference: Optional[str] = None,
    ) -> dict:
        """Correct an account's profile, terms or owning organization, retaining prior values.

        Account status is never editable here: holds, closures and reopenings happen only through
        record_account_event. Re-parenting is refused once the account has any entitlement version
        or account event, because that history must not migrate; close the account and open a
        correct one instead.

        Args:
            account_reference: Account to correct, e.g. acct_000001.
            reason_code: Reason code from get_reference_data, e.g. WRONG_ORGANIZATION.
            reason_note: Free-text explanation stored with the revision.
            organization_reference: Corrected owning organization, allowed only while the account
                has no entitlement versions and no events.
            account_number: Corrected Palmetto account number, unique case-insensitively.
            site_name: Corrected site or account name.
            billing_address: Corrected billing address object.
            payment_terms_code: Corrected terms: NET30, NET45 or PREPAID.
            account_manager: Corrected Palmetto account manager name.
            external_erp_reference: Corrected external ERP reference.

        Returns:
            dict: the updated account and changed_fields with previous and new values; the reason
            stays readable through get_account change_history.
        """
        acct, error = self._lookup_account(account_reference)
        if error:
            return error
        if not isinstance(reason_code, str) or not reason_code:
            return _err("INVALID_ARGUMENT", "reason_code is required.", "reason_code")
        if reason_code not in REASON_CODES:
            return _err(
                "UNKNOWN_REASON_CODE",
                f"Unknown reason code {reason_code!r}; use a code from get_reference_data.",
                "reason_code",
            )
        if reason_note is not None and not isinstance(reason_note, str):
            return _err("INVALID_TYPE", "reason_note must be a string.", "reason_note")
        for name, value in [
            ("organization_reference", organization_reference),
            ("account_number", account_number),
            ("site_name", site_name),
            ("payment_terms_code", payment_terms_code),
            ("account_manager", account_manager),
            ("external_erp_reference", external_erp_reference),
        ]:
            if value is not None and not isinstance(value, str):
                return _err("INVALID_TYPE", f"{name} must be a string.", name)
        supplied = [
            organization_reference,
            account_number,
            site_name,
            billing_address,
            payment_terms_code,
            account_manager,
            external_erp_reference,
        ]
        if all(value is None for value in supplied):
            return _err("NO_CHANGES", "Supply at least one field to change.", None)
        if payment_terms_code is not None and payment_terms_code not in PAYMENT_TERMS:
            return _err(
                "UNKNOWN_PAYMENT_TERMS",
                f"Unknown payment terms {payment_terms_code!r}; use NET30, NET45 or PREPAID.",
                "payment_terms_code",
            )
        addr = None
        if billing_address is not None:
            addr, error = _address_or_error(billing_address, "billing_address")
            if error:
                return error
        if organization_reference is not None:
            target, error = self._lookup_org(organization_reference)
            if error:
                return error
            if target.status != "ACTIVE":
                return _err(
                    "ORGANIZATION_INACTIVE",
                    f"Organization {target.organization_reference} is INACTIVE.",
                    "organization_reference",
                )
            if organization_reference != acct.organization_reference:
                has_entitlements = any(
                    e.account_reference == acct.account_reference
                    for e in self.config.entitlements.values()
                )
                has_events = any(
                    e.account_reference == acct.account_reference
                    for e in self.config.account_events.values()
                )
                if has_entitlements or has_events:
                    return _err(
                        "ACCOUNT_HAS_HISTORY",
                        "Cannot re-parent an account that already has entitlement versions or "
                        "account events; close it and create a correct account.",
                        "organization_reference",
                    )
                for contact in self.config.contacts.values():
                    if contact.primary_account_reference == acct.account_reference:
                        return _err(
                            "ACCOUNT_HAS_CONTACTS",
                            "Cannot re-parent an account that is still the primary account of "
                            f"contact {contact.contact_reference}; update that contact first.",
                            "organization_reference",
                        )
        if account_number is not None:
            for other in self.config.accounts.values():
                if (
                    other.account_reference != acct.account_reference
                    and other.account_number.lower() == account_number.lower()
                ):
                    return _err(
                        "DUPLICATE_ACCOUNT_NUMBER",
                        f"Account number {account_number} is already used by "
                        f"{other.account_reference}.",
                        "account_number",
                    )

        data = self.config.model_dump()
        row = data["accounts"][acct.account_reference]
        previous = {
            "organization_reference": row["organization_reference"],
            "account_number": row["account_number"],
            "site_name": row["site_name"],
            "billing_address": dict(row["billing_address"]),
            "payment_terms_code": row["payment_terms_code"],
            "account_manager": row["account_manager"],
            "external_erp_reference": row["external_erp_reference"],
        }
        new_values = {
            "organization_reference": organization_reference,
            "account_number": account_number,
            "site_name": site_name,
            "billing_address": addr,
            "payment_terms_code": payment_terms_code,
            "account_manager": account_manager,
            "external_erp_reference": external_erp_reference,
        }
        changed: List[dict] = []
        for key, value in new_values.items():
            if value is None:
                continue
            if previous[key] == value:
                continue
            changed.append(self._change(key, previous[key], value))
            row[key] = value
        if not changed:
            return _err(
                "NO_CHANGES", "Every supplied value already matches the stored record.", None
            )
        row["updated_at"] = data["current_time"]
        self._append_revision(
            data, "ACCOUNT", acct.account_reference, reason_code, reason_note, changed
        )
        self._install(data)
        return {
            "account": self._account_payload(self.config.accounts[acct.account_reference]),
            "changed_fields": changed,
        }

    @tool
    def create_contact(
        self,
        organization_reference: str,
        first_name: str,
        last_name: str,
        email: str,
        role_code: str,
        primary_account_reference: Optional[str] = None,
        phone: Optional[str] = None,
        job_title: Optional[str] = None,
        notes: Optional[str] = None,
    ) -> dict:
        """Add a contact or shared mailbox under an organization and issue its contact reference.

        The email is a search aid, not an identity. A primary account must belong to the same
        organization. An email already held by any contact, including an INACTIVE holder, is
        refused here: an address is never duplicated on creation and is only reused through
        update_contact naming that INACTIVE holder in prior_contact_reference with reason_code
        MAILBOX_TRANSFER.

        Args:
            organization_reference: Existing organization reference, e.g. org_000001.
            first_name: Given name.
            last_name: Family name.
            email: Contact email address, refused when any existing contact already holds it;
                reuse an INACTIVE holder's address through update_contact with
                prior_contact_reference and MAILBOX_TRANSFER.
            role_code: BUYER, PROCUREMENT_MANAGER, MAINTENANCE_TECH, SITE_MANAGER,
                ACCOUNTS_PAYABLE or EXECUTIVE.
            primary_account_reference: Optional account under the same organization.
            phone: Phone number.
            job_title: Job title.
            notes: Internal administrator notes.

        Returns:
            dict: the created contact with its new contact_reference, status ACTIVE,
            source_of_record ADMINISTRATOR and email_domain_matches_organization; carry the
            reference onward as the customer contact.
        """
        org, error = self._lookup_org(organization_reference)
        if error:
            return error
        for name, value in [
            ("first_name", first_name),
            ("last_name", last_name),
            ("email", email),
            ("role_code", role_code),
        ]:
            if not isinstance(value, str) or not value:
                return _err("INVALID_ARGUMENT", f"{name} is required.", name)
        for name, value in [
            ("primary_account_reference", primary_account_reference),
            ("phone", phone),
            ("job_title", job_title),
            ("notes", notes),
        ]:
            if value is not None and not isinstance(value, str):
                return _err("INVALID_TYPE", f"{name} must be a string.", name)
        if role_code not in CONTACT_ROLES:
            return _err(
                "UNKNOWN_ROLE_CODE",
                f"Unknown role code {role_code!r}; use a code from get_reference_data.",
                "role_code",
            )
        if primary_account_reference is not None:
            acct, error = self._lookup_account(primary_account_reference)
            if error:
                return error
            if acct.organization_reference != org.organization_reference:
                return _err(
                    "PRIMARY_ACCOUNT_ORG_MISMATCH",
                    f"Account {acct.account_reference} belongs to organization "
                    f"{acct.organization_reference}, not {org.organization_reference}.",
                    "primary_account_reference",
                )
        for other in sorted(
            self.config.contacts.values(), key=lambda c: c.contact_reference
        ):
            if other.email.lower() == email.lower():
                return _err(
                    "EMAIL_IN_USE",
                    f"Email {email} is already held by {other.status} contact "
                    f"{other.contact_reference}; a new contact cannot duplicate an existing "
                    "address. Reuse it through update_contact, naming an INACTIVE holder in "
                    "prior_contact_reference with reason_code MAILBOX_TRANSFER.",
                    "email",
                )

        data = self.config.model_dump()
        ref = self._next_id(data, "cont_", "contact_seq", "contacts")
        now = data["current_time"]
        data["contacts"][ref] = {
            "contact_reference": ref,
            "organization_reference": org.organization_reference,
            "primary_account_reference": primary_account_reference,
            "first_name": first_name,
            "last_name": last_name,
            "email": email,
            "phone": phone,
            "job_title": job_title,
            "role_code": role_code,
            "status": "ACTIVE",
            "notes": notes,
            "source_of_record": "ADMINISTRATOR",
            "created_at": now,
            "updated_at": now,
        }
        changed = [
            self._change("email", None, email),
            self._change("organization_reference", None, org.organization_reference),
            self._change("role_code", None, role_code),
            self._change("status", None, "ACTIVE"),
        ]
        self._append_revision(data, "CONTACT", ref, "ADMINISTRATOR_ENTRY", None, changed)
        self._install(data)
        return {"contact": self._contact_payload(self.config.contacts[ref])}

    @tool
    def update_contact(
        self,
        contact_reference: str,
        reason_code: str,
        reason_note: Optional[str] = None,
        organization_reference: Optional[str] = None,
        primary_account_reference: Optional[str] = None,
        first_name: Optional[str] = None,
        last_name: Optional[str] = None,
        email: Optional[str] = None,
        phone: Optional[str] = None,
        job_title: Optional[str] = None,
        role_code: Optional[str] = None,
        status: Optional[str] = None,
        notes: Optional[str] = None,
        prior_contact_reference: Optional[str] = None,
    ) -> dict:
        """Correct a contact's identity, links, role or status, retaining prior values.

        This is a patch: only the fields you supply change, and every other stored value is kept,
        so a status-only call leaves the identity, email and links intact. Changing the
        organization drops a primary account that no longer belongs to it, and a
        supplied primary account must match the resulting organization. Setting status INACTIVE
        frees the email; another contact may then reuse it only by naming that INACTIVE holder in
        prior_contact_reference with reason MAILBOX_TRANSFER.

        Args:
            contact_reference: Contact to correct, e.g. cont_000001.
            reason_code: Reason code from get_reference_data, e.g. CUSTOMER_REQUEST.
            reason_note: Free-text explanation stored with the revision.
            organization_reference: Corrected organization reference.
            primary_account_reference: Corrected primary account; must match the organization.
            first_name: Corrected given name.
            last_name: Corrected family name.
            email: Corrected email address.
            phone: Corrected phone number.
            job_title: Corrected job title.
            role_code: Corrected role code from get_reference_data.
            status: ACTIVE, INACTIVE or DO_NOT_CONTACT.
            notes: Replacement internal notes.
            prior_contact_reference: The INACTIVE contact whose email is being transferred here;
                required only for a mailbox transfer.

        Returns:
            dict: the updated contact, changed_fields with previous and new values, and
            prior_contact_reference when an address was transferred; the reason stays readable
            through get_contact change_history.
        """
        contact, error = self._lookup_contact(contact_reference)
        if error:
            return error
        if not isinstance(reason_code, str) or not reason_code:
            return _err("INVALID_ARGUMENT", "reason_code is required.", "reason_code")
        if reason_code not in REASON_CODES:
            return _err(
                "UNKNOWN_REASON_CODE",
                f"Unknown reason code {reason_code!r}; use a code from get_reference_data.",
                "reason_code",
            )
        if reason_note is not None and not isinstance(reason_note, str):
            return _err("INVALID_TYPE", "reason_note must be a string.", "reason_note")
        for name, value in [
            ("organization_reference", organization_reference),
            ("primary_account_reference", primary_account_reference),
            ("first_name", first_name),
            ("last_name", last_name),
            ("email", email),
            ("phone", phone),
            ("job_title", job_title),
            ("role_code", role_code),
            ("status", status),
            ("notes", notes),
            ("prior_contact_reference", prior_contact_reference),
        ]:
            if value is not None and not isinstance(value, str):
                return _err("INVALID_TYPE", f"{name} must be a string.", name)
        supplied = [
            organization_reference,
            primary_account_reference,
            first_name,
            last_name,
            email,
            phone,
            job_title,
            role_code,
            status,
            notes,
        ]
        if all(value is None for value in supplied):
            return _err("NO_CHANGES", "Supply at least one field to change.", None)
        for name, value in [("first_name", first_name), ("last_name", last_name), ("email", email)]:
            if value is not None and not value:
                return _err("INVALID_ARGUMENT", f"{name} cannot be blank.", name)
        if role_code is not None and role_code not in CONTACT_ROLES:
            return _err(
                "UNKNOWN_ROLE_CODE",
                f"Unknown role code {role_code!r}; use a code from get_reference_data.",
                "role_code",
            )
        if status is not None and status not in CONTACT_STATUSES:
            return _err(
                "INVALID_STATUS",
                "status must be ACTIVE, INACTIVE or DO_NOT_CONTACT.",
                "status",
            )
        new_org_ref = (
            organization_reference
            if organization_reference is not None
            else contact.organization_reference
        )
        org, error = self._lookup_org(new_org_ref)
        if error:
            return error
        primary = contact.primary_account_reference
        if primary_account_reference is not None:
            acct, error = self._lookup_account(primary_account_reference)
            if error:
                return error
            if acct.organization_reference != org.organization_reference:
                return _err(
                    "PRIMARY_ACCOUNT_ORG_MISMATCH",
                    f"Account {acct.account_reference} belongs to organization "
                    f"{acct.organization_reference}, not {org.organization_reference}.",
                    "primary_account_reference",
                )
            primary = primary_account_reference
        elif organization_reference is not None and new_org_ref != contact.organization_reference:
            if primary is not None:
                current = self.config.accounts.get(primary)
                if current is None or current.organization_reference != org.organization_reference:
                    primary = None
        new_email = email if email is not None else contact.email
        holders = [
            c
            for c in self.config.contacts.values()
            if c.contact_reference != contact.contact_reference
            and c.email.lower() == new_email.lower()
        ]
        active_holder = [c for c in holders if c.status in ("ACTIVE", "DO_NOT_CONTACT")]
        if active_holder:
            return _err(
                "EMAIL_IN_USE",
                f"Email {new_email} is held by ACTIVE or DO_NOT_CONTACT contact "
                f"{active_holder[0].contact_reference}; set that contact INACTIVE before transferring.",
                "email",
            )
        inactive_holders = [c for c in holders if c.status == "INACTIVE"]
        transfer_prior: Optional[str] = None
        if inactive_holders:
            if email is None or prior_contact_reference is None:
                return _err(
                    "EMAIL_IN_USE",
                    f"Email {new_email} is held by INACTIVE contact "
                    f"{inactive_holders[0].contact_reference}; name that holder in "
                    "prior_contact_reference to transfer the mailbox.",
                    "email",
                )
            if reason_code != "MAILBOX_TRANSFER":
                return _err(
                    "MAILBOX_TRANSFER_REASON_REQUIRED",
                    "Transferring an INACTIVE contact's email requires reason_code "
                    "MAILBOX_TRANSFER.",
                    "reason_code",
                )
            prior, error = self._lookup_contact(prior_contact_reference)
            if error:
                return error
            if prior.status != "INACTIVE":
                return _err(
                    "PRIOR_CONTACT_NOT_INACTIVE",
                    f"Contact {prior.contact_reference} is {prior.status}; only an INACTIVE holder's "
                    "email can be transferred.",
                    "prior_contact_reference",
                )
            if prior.email.lower() != new_email.lower():
                return _err(
                    "PRIOR_CONTACT_EMAIL_MISMATCH",
                    f"Contact {prior.contact_reference} does not hold {new_email}.",
                    "prior_contact_reference",
                )
            transfer_prior = prior.contact_reference
        elif prior_contact_reference is not None:
            return _err(
                "PRIOR_CONTACT_EMAIL_MISMATCH",
                f"Contact {prior_contact_reference} does not hold {new_email}, so no transfer "
                "applies.",
                "prior_contact_reference",
            )

        data = self.config.model_dump()
        row = data["contacts"][contact.contact_reference]
        previous = {
            "organization_reference": row["organization_reference"],
            "primary_account_reference": row["primary_account_reference"],
            "first_name": row["first_name"],
            "last_name": row["last_name"],
            "email": row["email"],
            "phone": row["phone"],
            "job_title": row["job_title"],
            "role_code": row["role_code"],
            "status": row["status"],
            "notes": row["notes"],
        }
        changed: List[dict] = []
        for key, value in (
            ("first_name", first_name),
            ("last_name", last_name),
            ("email", email),
            ("phone", phone),
            ("job_title", job_title),
            ("role_code", role_code),
            ("status", status),
            ("notes", notes),
        ):
            if value is None or previous[key] == value:
                continue
            changed.append(self._change(key, previous[key], value))
            row[key] = value
        if previous["organization_reference"] != org.organization_reference:
            changed.append(
                self._change(
                    "organization_reference",
                    previous["organization_reference"],
                    org.organization_reference,
                )
            )
            row["organization_reference"] = org.organization_reference
        if previous["primary_account_reference"] != primary:
            changed.append(
                self._change(
                    "primary_account_reference",
                    previous["primary_account_reference"],
                    primary,
                )
            )
            row["primary_account_reference"] = primary
        if not changed:
            return _err(
                "NO_CHANGES", "Every supplied value already matches the stored record.", None
            )
        row["updated_at"] = data["current_time"]
        self._append_revision(
            data, "CONTACT", contact.contact_reference, reason_code, reason_note, changed
        )
        self._install(data)
        return {
            "contact": self._contact_payload(self.config.contacts[contact.contact_reference]),
            "changed_fields": changed,
            "prior_contact_reference": transfer_prior,
        }

    # ------------------------------------------------------------------
    # account event helpers and tools
    # ------------------------------------------------------------------
    STATUS_EVENT_TYPES = (
        "CREDIT_HOLD_PLACED",
        "CREDIT_HOLD_RELEASED",
        "ACCOUNT_CLOSED",
        "ACCOUNT_REOPENED",
    )

    def _sorted_events(self, data: dict, account_reference: str) -> List[dict]:
        rows = [
            e
            for e in (data.get("account_events") or {}).values()
            if e.get("account_reference") == account_reference and e.get("status") == "RECORDED"
        ]
        rows.sort(
            key=lambda e: (
                e.get("occurred_on") or "",
                e.get("recorded_at") or "",
                e.get("event_reference") or "",
            )
        )
        return rows

    def _chain_violation(self, data: dict, account_reference: str):
        status = "ACTIVE"
        hold_open = False
        for event in self._sorted_events(data, account_reference):
            code = event.get("event_type_code")
            if code == "CREDIT_HOLD_PLACED":
                if hold_open:
                    return (
                        "HOLD_ALREADY_OPEN",
                        "A credit hold is already open on this account; record "
                        "CREDIT_HOLD_RELEASED first.",
                    )
                hold_open = True
                status = "CREDIT_HOLD"
            elif code == "CREDIT_HOLD_RELEASED":
                if not hold_open:
                    return (
                        "HOLD_NOT_OPEN",
                        "No credit hold is open on this account; CREDIT_HOLD_RELEASED requires an "
                        "open hold.",
                    )
                hold_open = False
                status = "ACTIVE"
            elif code == "ACCOUNT_CLOSED":
                if status == "CLOSED":
                    return (
                        "ACCOUNT_ALREADY_CLOSED",
                        "The account is already closed; record ACCOUNT_REOPENED first.",
                    )
                status = "CLOSED"
            elif code == "ACCOUNT_REOPENED":
                if status != "CLOSED":
                    return ("ACCOUNT_NOT_CLOSED", "ACCOUNT_REOPENED requires a CLOSED account.")
                status = "ACTIVE"
        return None

    def _replay(self, data: dict, account_reference: str) -> None:
        account = data["accounts"][account_reference]
        status = "ACTIVE"
        closed_on: Optional[str] = None
        hold_prior: Optional[str] = None
        for event in self._sorted_events(data, account_reference):
            code = event.get("event_type_code")
            if code == "CREDIT_HOLD_PLACED":
                event["prior_account_status"] = status
                hold_prior = status
                status = "CREDIT_HOLD"
            elif code == "CREDIT_HOLD_RELEASED":
                event["prior_account_status"] = status
                status = hold_prior or "ACTIVE"
                hold_prior = None
            elif code == "ACCOUNT_CLOSED":
                event["prior_account_status"] = status
                status = "CLOSED"
                closed_on = event.get("occurred_on")
            elif code == "ACCOUNT_REOPENED":
                event["prior_account_status"] = status
                status = "ACTIVE"
                closed_on = None
            else:
                event["prior_account_status"] = None
        account["status"] = status
        account["closed_on"] = closed_on if status == "CLOSED" else None

    def _end_active_entitlements(self, data: dict, account_reference: str, on_date: str) -> List[str]:
        ended: List[str] = []
        for ent in (data.get("entitlements") or {}).values():
            if ent.get("account_reference") == account_reference and ent.get("status") == "ACTIVE":
                ent["status"] = "ENDED"
                ent["coverage_ends_on"] = on_date
                ent["reason_code"] = "ACCOUNT_CLOSED"
                ent["reason_note"] = f"Account closed on {on_date}"
                ended.append(ent["entitlement_reference"])
        return sorted(ended)

    @tool
    def record_account_event(
        self,
        account_reference: str,
        event_type_code: str,
        occurred_on: str,
        summary: Optional[str] = None,
        contact_reference: Optional[str] = None,
    ) -> dict:
        """Record a dated account event and apply its account-status effect.

        CREDIT_HOLD_PLACED moves the account to CREDIT_HOLD, CREDIT_HOLD_RELEASED restores the
        status captured by the open hold, ACCOUNT_CLOSED sets CLOSED with closed_on and ends the
        account's ACTIVE entitlement version through the closure date, and ACCOUNT_REOPENED sets
        ACTIVE and clears closed_on. Informational types never change status. A closed account
        accepts only ACCOUNT_REOPENED.

        Args:
            account_reference: Account the event concerns, e.g. acct_000001.
            event_type_code: CREDIT_HOLD_PLACED, CREDIT_HOLD_RELEASED, ACCOUNT_CLOSED,
                ACCOUNT_REOPENED, ACCOUNT_OWNER_CHANGE, BILLING_PROFILE_CHANGE, CONTRACT_RENEWAL,
                WARRANTY_REGISTRATION, CONTACT_CHANGE or SITE_CLOSURE.
            occurred_on: Local calendar date YYYY-MM-DD, not later than the current local date.
            summary: Administrator summary or note for the event.
            contact_reference: Optional contact the event concerns; must belong to the account's
                organization.

        Returns:
            dict: the recorded event at revision 1 with its event_reference and captured
            prior_account_status, the resulting account_status, and ended_entitlement_reference when
            the closure ended an active entitlement.
        """
        acct, error = self._lookup_account(account_reference)
        if error:
            return error
        if not isinstance(event_type_code, str) or event_type_code not in EVENT_TYPES:
            return _err(
                "UNKNOWN_EVENT_TYPE",
                "Unknown event type code; use a code from get_reference_data.",
                "event_type_code",
            )
        occurred, error = _date_or_error(occurred_on, "occurred_on")
        if error:
            return error
        if occurred.isoformat() > self._today():
            return _err(
                "EVENT_IN_FUTURE",
                f"occurred_on {occurred_on} is later than the current local date {self._today()}.",
                "occurred_on",
            )
        for name, value in [("summary", summary), ("contact_reference", contact_reference)]:
            if value is not None and not isinstance(value, str):
                return _err("INVALID_TYPE", f"{name} must be a string.", name)
        if contact_reference is not None:
            contact, error = self._lookup_contact(contact_reference)
            if error:
                return error
            if contact.organization_reference != acct.organization_reference:
                return _err(
                    "CONTACT_ORG_MISMATCH",
                    f"Contact {contact.contact_reference} belongs to organization "
                    f"{contact.organization_reference}, not {acct.organization_reference}.",
                    "contact_reference",
                )
        if acct.status == "CLOSED" and event_type_code != "ACCOUNT_REOPENED":
            return _err(
                "EVENT_ON_CLOSED_ACCOUNT",
                f"Account {acct.account_reference} is CLOSED; only ACCOUNT_REOPENED may be recorded.",
                "event_type_code",
            )

        data = self.config.model_dump()
        ref = self._next_id(data, "evt_", "event_seq", "account_events")
        data["account_events"][ref] = {
            "event_reference": ref,
            "account_reference": acct.account_reference,
            "event_type_code": event_type_code,
            "occurred_on": occurred.isoformat(),
            "summary": summary,
            "contact_reference": contact_reference,
            "prior_account_status": None,
            "status": "RECORDED",
            "revision": 1,
            "superseded_revision_reference": None,
            "replaced_by_reference": None,
            "void_reason_code": None,
            "void_note": None,
            "recorded_at": data["current_time"],
            "recorded_by": OPERATOR,
        }
        violation = self._chain_violation(data, acct.account_reference)
        if violation:
            return _err(violation[0], violation[1], "event_type_code")
        self._replay(data, acct.account_reference)
        ended: List[str] = []
        if event_type_code == "ACCOUNT_CLOSED":
            ended = self._end_active_entitlements(data, acct.account_reference, occurred.isoformat())
        self._install(data)
        return {
            "event": self._event_payload(self.config.account_events[ref]),
            "account_status": self.config.accounts[acct.account_reference].status,
            "ended_entitlement_reference": ended[0] if ended else None,
        }

    @tool
    def correct_account_event(
        self,
        event_reference: str,
        reason_code: str,
        reason_note: Optional[str] = None,
        occurred_on: Optional[str] = None,
        event_type_code: Optional[str] = None,
        summary: Optional[str] = None,
        contact_reference: Optional[str] = None,
    ) -> dict:
        """Correct an account event into a new revision, retaining the prior revision as CORRECTED.

        The prior revision stays listable with replaced_by_reference set, and the account status is
        re-derived from the remaining recorded events, so changing a type can move the account
        between ACTIVE, CREDIT_HOLD and CLOSED. Voided or already replaced events cannot be
        corrected, and a correction that would contradict a later status-affecting event is
        refused.

        Args:
            event_reference: Event revision to correct, e.g. evt_000003.
            reason_code: Reason code from get_reference_data, e.g. WRONG_ACCOUNT.
            reason_note: Free-text explanation stored with the revision.
            occurred_on: Corrected local calendar date YYYY-MM-DD, not later than today.
            event_type_code: Corrected event type code.
            summary: Corrected summary or note.
            contact_reference: Corrected contact reference; must belong to the account's
                organization.

        Returns:
            dict: the new event revision with superseded_revision_reference, the superseded_event
            row now marked CORRECTED, and the resulting account_status; list the trail through
            list_account_events.
        """
        event, error = self._lookup_event(event_reference)
        if error:
            return error
        if event.status == "VOID":
            return _err(
                "EVENT_ALREADY_VOID", "A voided event cannot be corrected.", "event_reference"
            )
        if event.status == "CORRECTED":
            return _err(
                "EVENT_ALREADY_REPLACED",
                f"Event {event_reference} was already replaced by "
                f"{event.replaced_by_reference}; correct the current revision instead.",
                "event_reference",
            )
        if not isinstance(reason_code, str) or not reason_code:
            return _err("INVALID_ARGUMENT", "reason_code is required.", "reason_code")
        if reason_code not in REASON_CODES:
            return _err(
                "UNKNOWN_REASON_CODE",
                f"Unknown reason code {reason_code!r}; use a code from get_reference_data.",
                "reason_code",
            )
        if reason_note is not None and not isinstance(reason_note, str):
            return _err("INVALID_TYPE", "reason_note must be a string.", "reason_note")
        if all(v is None for v in (occurred_on, event_type_code, summary, contact_reference)):
            return _err(
                "NO_CHANGES",
                "Supply at least one of occurred_on, event_type_code, summary or contact_reference.",
                None,
            )
        for name, value in [
            ("event_type_code", event_type_code),
            ("summary", summary),
            ("contact_reference", contact_reference),
        ]:
            if value is not None and not isinstance(value, str):
                return _err("INVALID_TYPE", f"{name} must be a string.", name)
        new_date = event.occurred_on
        if occurred_on is not None:
            parsed, error = _date_or_error(occurred_on, "occurred_on")
            if error:
                return error
            if parsed.isoformat() > self._today():
                return _err(
                    "EVENT_IN_FUTURE",
                    f"occurred_on {occurred_on} is later than the current local date "
                    f"{self._today()}.",
                    "occurred_on",
                )
            new_date = parsed.isoformat()
        new_type = event.event_type_code
        if event_type_code is not None:
            if event_type_code not in EVENT_TYPES:
                return _err(
                    "UNKNOWN_EVENT_TYPE",
                    "Unknown event type code; use a code from get_reference_data.",
                    "event_type_code",
                )
            new_type = event_type_code
        new_summary = event.summary if summary is None else summary
        new_contact = event.contact_reference if contact_reference is None else contact_reference
        acct, error = self._lookup_account(event.account_reference)
        if error:
            return error
        if new_contact is not None:
            contact, error = self._lookup_contact(new_contact)
            if error:
                return error
            if contact.organization_reference != acct.organization_reference:
                return _err(
                    "CONTACT_ORG_MISMATCH",
                    f"Contact {contact.contact_reference} belongs to organization "
                    f"{contact.organization_reference}, not {acct.organization_reference}.",
                    "contact_reference",
                )

        data = self.config.model_dump()
        new_ref = self._next_id(data, "evt_", "event_seq", "account_events")
        prior = data["account_events"][event_reference]
        data["account_events"][new_ref] = {
            "event_reference": new_ref,
            "account_reference": prior["account_reference"],
            "event_type_code": new_type,
            "occurred_on": new_date,
            "summary": new_summary,
            "contact_reference": new_contact,
            "prior_account_status": None,
            "status": "RECORDED",
            "revision": int(prior["revision"]) + 1,
            "superseded_revision_reference": event_reference,
            "replaced_by_reference": None,
            "void_reason_code": None,
            "void_note": None,
            "recorded_at": data["current_time"],
            "recorded_by": OPERATOR,
        }
        prior["status"] = "CORRECTED"
        prior["replaced_by_reference"] = new_ref
        violation = self._chain_violation(data, acct.account_reference)
        if violation:
            return _err(
                "CONTRADICTS_SUCCESSOR",
                "Corrected event would contradict a later status-affecting event on this account; "
                "correct that later event instead.",
                "event_type_code",
            )
        self._replay(data, acct.account_reference)
        if new_type == "ACCOUNT_CLOSED":
            self._end_active_entitlements(data, acct.account_reference, new_date)
        self._install(data)
        return {
            "event": self._event_payload(self.config.account_events[new_ref]),
            "superseded_event": {
                "event_reference": event_reference,
                "status": "CORRECTED",
                "replaced_by_reference": new_ref,
            },
            "account_status": self.config.accounts[acct.account_reference].status,
        }

    @tool
    def void_account_event(
        self, event_reference: str, reason_code: str, reason_note: str
    ) -> dict:
        """Void a wholly wrong account event, restoring the account status it had changed.

        The event stays readable as VOID with its void reason and its captured
        prior_account_status. A voided closure restores the account status but never reinstates an
        entitlement it ended; record a new entitlement version instead.

        Args:
            event_reference: Event revision to void, e.g. evt_000003.
            reason_code: Reason code from get_reference_data, e.g. CREATED_IN_ERROR.
            reason_note: Explanation stored with the void; required.

        Returns:
            dict: the voided event with its void reason and prior_account_status, the resulting
            account_status, and restored_from_prior_status when the void reversed a status change.
        """
        event, error = self._lookup_event(event_reference)
        if error:
            return error
        if event.status == "VOID":
            return _err("EVENT_ALREADY_VOID", "That event is already VOID.", "event_reference")
        if event.status == "CORRECTED":
            return _err(
                "EVENT_ALREADY_REPLACED",
                f"Event {event_reference} was replaced by {event.replaced_by_reference}; void that "
                "revision instead.",
                "event_reference",
            )
        if not isinstance(reason_code, str) or not reason_code:
            return _err("INVALID_ARGUMENT", "reason_code is required.", "reason_code")
        if reason_code not in REASON_CODES:
            return _err(
                "UNKNOWN_REASON_CODE",
                f"Unknown reason code {reason_code!r}; use a code from get_reference_data.",
                "reason_code",
            )
        if not isinstance(reason_note, str) or not reason_note.strip():
            return _err("INVALID_ARGUMENT", "reason_note is required.", "reason_note")
        if event.event_type_code in self.STATUS_EVENT_TYPES:
            later = [
                e
                for e in self.config.account_events.values()
                if e.account_reference == event.account_reference
                and e.status == "RECORDED"
                and e.event_type_code in self.STATUS_EVENT_TYPES
                and e.event_reference != event.event_reference
                and (e.occurred_on, e.recorded_at, e.event_reference)
                > (event.occurred_on, event.recorded_at, event.event_reference)
            ]
            if later:
                later.sort(key=lambda e: (e.occurred_on, e.recorded_at, e.event_reference))
                return _err(
                    "EVENT_EFFECT_SUPERSEDED",
                    f"A later status-affecting event ({later[0].event_reference}, "
                    f"{later[0].event_type_code}) has superseded this event; correct that later "
                    "event instead.",
                    "event_reference",
                )

        data = self.config.model_dump()
        row = data["account_events"][event_reference]
        row["status"] = "VOID"
        row["void_reason_code"] = reason_code
        row["void_note"] = reason_note
        self._replay(data, event.account_reference)
        self._install(data)
        restored = event.prior_account_status if event.event_type_code in self.STATUS_EVENT_TYPES else None
        return {
            "event": self._event_payload(self.config.account_events[event_reference]),
            "account_status": self.config.accounts[event.account_reference].status,
            "restored_from_prior_status": restored,
        }

    # ------------------------------------------------------------------
    # entitlement tools
    # ------------------------------------------------------------------
    @tool
    def set_entitlement(
        self,
        account_reference: str,
        support_level_code: str,
        parts_coverage_code: str,
        coverage_starts_on: str,
        reason_code: str,
        coverage_ends_on: Optional[str] = None,
        first_response_business_hours: Optional[int] = None,
        calendar_code: Optional[str] = None,
        reason_note: Optional[str] = None,
    ) -> dict:
        """Record the next entitlement version for an account, superseding the active one.

        The new version starts on coverage_starts_on, which must be later than the highest
        existing version's start; it becomes ACTIVE, the previously ACTIVE version becomes
        SUPERSEDED with its own coverage dates untouched, and the two are linked. The
        first-response target defaults to the level default (STANDARD 8, PREMIUM 4, WARRANTY 8)
        and any other value needs reason_code NEGOTIATED_SLA. A CLOSED account is refused.

        Args:
            account_reference: Account receiving the version, e.g. acct_000001.
            support_level_code: STANDARD, PREMIUM or WARRANTY.
            parts_coverage_code: COVERED, LIMITED or NOT_COVERED.
            coverage_starts_on: Local calendar date YYYY-MM-DD, inclusive.
            reason_code: Reason code from get_reference_data, e.g. CONTRACT_RENEWAL.
            coverage_ends_on: Local calendar date YYYY-MM-DD, inclusive; omit for open-ended.
            first_response_business_hours: Whole business hours 1-40; defaults to the level
                default.
            calendar_code: Business-hours calendar code; default SUPPORT_HOURS_ET.
            reason_note: Administrator note explaining the version.

        Returns:
            dict: the new entitlement version with its reference, version number and coverage
            window, plus superseded_entitlement for the version it replaced; read it with
            get_entitlement by account and date.
        """
        acct, error = self._lookup_account(account_reference)
        if error:
            return error
        if acct.status == "CLOSED":
            return _err(
                "ACCOUNT_CLOSED",
                f"Account {acct.account_reference} is CLOSED; entitlement cannot be recorded.",
                "account_reference",
            )
        if not isinstance(support_level_code, str) or support_level_code not in SUPPORT_LEVEL_HOURS:
            return _err(
                "UNKNOWN_SUPPORT_LEVEL",
                "Unknown support level code; use STANDARD, PREMIUM or WARRANTY.",
                "support_level_code",
            )
        if (
            not isinstance(parts_coverage_code, str)
            or parts_coverage_code not in PARTS_COVERAGE_CODES
        ):
            return _err(
                "UNKNOWN_PARTS_COVERAGE",
                "Unknown parts coverage code; use COVERED, LIMITED or NOT_COVERED.",
                "parts_coverage_code",
            )
        if not isinstance(reason_code, str) or reason_code not in REASON_CODES:
            return _err(
                "UNKNOWN_REASON_CODE",
                "Unknown reason code; use a code from get_reference_data.",
                "reason_code",
            )
        if reason_note is not None and not isinstance(reason_note, str):
            return _err("INVALID_TYPE", "reason_note must be a string.", "reason_note")
        calendar = "SUPPORT_HOURS_ET" if calendar_code is None else calendar_code
        if not isinstance(calendar, str) or calendar not in CALENDAR_CODES:
            return _err(
                "UNKNOWN_CALENDAR",
                "Unknown business-hours calendar code; use SUPPORT_HOURS_ET.",
                "calendar_code",
            )
        default_hours = SUPPORT_LEVEL_HOURS[support_level_code]
        hours = default_hours
        if first_response_business_hours is not None:
            if isinstance(first_response_business_hours, bool) or not isinstance(
                first_response_business_hours, int
            ):
                return _err(
                    "INVALID_TYPE",
                    "first_response_business_hours must be an integer.",
                    "first_response_business_hours",
                )
            if first_response_business_hours < 1 or first_response_business_hours > 40:
                return _err(
                    "HOURS_OUT_OF_RANGE",
                    "first_response_business_hours must be between 1 and 40.",
                    "first_response_business_hours",
                )
            if first_response_business_hours != default_hours and reason_code != "NEGOTIATED_SLA":
                return _err(
                    "NEGOTIATED_SLA_REASON_REQUIRED",
                    f"A target other than the {support_level_code} default of {default_hours} "
                    "business hours requires reason_code NEGOTIATED_SLA.",
                    "first_response_business_hours",
                )
            hours = first_response_business_hours
        start, error = _date_or_error(coverage_starts_on, "coverage_starts_on")
        if error:
            return error
        start_text = start.isoformat()
        end_text: Optional[str] = None
        if coverage_ends_on is not None:
            end, error = _date_or_error(coverage_ends_on, "coverage_ends_on")
            if error:
                return error
            if end < start:
                return _err(
                    "END_BEFORE_START",
                    f"coverage_ends_on {end.isoformat()} is before coverage_starts_on {start_text}.",
                    "coverage_ends_on",
                )
            end_text = end.isoformat()

        versions = self._account_versions(acct.account_reference)
        if versions:
            highest = max(versions, key=lambda v: v.version)
            same_start = [v for v in versions if v.coverage_starts_on == start_text]
            retired = {"RECORDED_IN_ERROR", "SUPERSEDED_BY_CORRECTION"}
            if same_start and not all(
                v.status == "ENDED" and v.reason_code in retired for v in same_start
            ):
                return _err(
                    "START_NOT_AFTER_PRIOR_VERSION",
                    f"A version already starts on {start_text}; a new version must start later, or "
                    "that version must be ended with RECORDED_IN_ERROR or "
                    "SUPERSEDED_BY_CORRECTION.",
                    "coverage_starts_on",
                )
            if not same_start and start_text < highest.coverage_starts_on:
                return _err(
                    "START_BEFORE_PRIOR_VERSION",
                    f"coverage_starts_on {start_text} is earlier than version {highest.version} "
                    f"starting {highest.coverage_starts_on}.",
                    "coverage_starts_on",
                )
            for version in versions:
                if version.status != "ENDED":
                    continue
                window_end = version.coverage_ends_on
                if window_end is not None and start_text <= window_end:
                    return _err(
                        "START_INSIDE_ENDED_COVERAGE",
                        f"coverage_starts_on {start_text} falls inside ended version "
                        f"{version.entitlement_reference} coverage "
                        f"{version.coverage_starts_on}..{window_end}.",
                        "coverage_starts_on",
                    )

        data = self.config.model_dump()
        ref = self._next_id(data, "ent_", "entitlement_seq", "entitlements")
        previous_active = [
            e
            for e in (data.get("entitlements") or {}).values()
            if e.get("account_reference") == acct.account_reference and e.get("status") == "ACTIVE"
        ]
        previous_active.sort(key=lambda e: e.get("version") or 0)
        superseded = previous_active[-1] if previous_active else None
        next_version = 1
        if versions:
            next_version = max(v.version for v in versions) + 1
        data["entitlements"][ref] = {
            "entitlement_reference": ref,
            "account_reference": acct.account_reference,
            "version": next_version,
            "support_level_code": support_level_code,
            "parts_coverage_code": parts_coverage_code,
            "first_response_business_hours": hours,
            "calendar_code": calendar,
            "coverage_starts_on": start_text,
            "coverage_ends_on": end_text,
            "status": "ACTIVE",
            "supersedes_reference": superseded["entitlement_reference"] if superseded else None,
            "superseded_by_reference": None,
            "reason_code": reason_code,
            "reason_note": reason_note,
            "recorded_at": data["current_time"],
            "recorded_by": OPERATOR,
        }
        if superseded is not None:
            superseded["status"] = "SUPERSEDED"
            superseded["superseded_by_reference"] = ref
        self._install(data)
        superseded_payload = None
        if superseded is not None:
            row = self.config.entitlements[superseded["entitlement_reference"]]
            superseded_payload = {
                "entitlement_reference": row.entitlement_reference,
                "version": row.version,
                "status": row.status,
                "coverage_starts_on": row.coverage_starts_on,
                "coverage_ends_on": row.coverage_ends_on,
            }
        return {
            "entitlement": self._ent_payload(self.config.entitlements[ref], self._today()),
            "superseded_entitlement": superseded_payload,
        }

    @tool
    def end_entitlement(
        self,
        entitlement_reference: str,
        effective_on: str,
        reason_code: str,
        reason_note: Optional[str] = None,
    ) -> dict:
        """End an ACTIVE entitlement version, leaving coverage valid through effective_on.

        The version becomes ENDED with coverage_ends_on set to effective_on and the reason stored,
        so reads stop claiming coverage after that date while the version stays readable. Ending a
        version recorded in error uses effective_on one day before its coverage_starts_on with
        RECORDED_IN_ERROR or SUPERSEDED_BY_CORRECTION and a note, which frees that start date for a
        corrected version.

        Args:
            entitlement_reference: Version to end, e.g. ent_000002.
            effective_on: Local calendar date YYYY-MM-DD through which coverage stays valid,
                inclusive.
            reason_code: CANCELLED_BY_CUSTOMER, NON_RENEWAL, RECORDED_IN_ERROR,
                SUPERSEDED_BY_CORRECTION or ACCOUNT_CLOSED.
            reason_note: Explanation stored with the ended version; required for RECORDED_IN_ERROR
                and SUPERSEDED_BY_CORRECTION.

        Returns:
            dict: the ended entitlement version with its final coverage_ends_on and reason, plus
            coverage_through for the last covered date; read the window with get_entitlement.
        """
        ent, error = self._lookup_entitlement(entitlement_reference)
        if error:
            return error
        if ent.status != "ACTIVE":
            return _err(
                "VERSION_NOT_ACTIVE",
                f"Only an ACTIVE entitlement version can be ended; {ent.entitlement_reference} is "
                f"{ent.status}.",
                "entitlement_reference",
            )
        if not isinstance(reason_code, str) or reason_code not in END_REASON_CODES:
            return _err(
                "UNKNOWN_REASON_CODE",
                "Unknown end reason code; use CANCELLED_BY_CUSTOMER, NON_RENEWAL, "
                "RECORDED_IN_ERROR, SUPERSEDED_BY_CORRECTION or ACCOUNT_CLOSED.",
                "reason_code",
            )
        if reason_note is not None and not isinstance(reason_note, str):
            return _err("INVALID_TYPE", "reason_note must be a string.", "reason_note")
        if reason_code in ("RECORDED_IN_ERROR", "SUPERSEDED_BY_CORRECTION") and (
            not isinstance(reason_note, str) or not reason_note.strip()
        ):
            return _err(
                "REASON_NOTE_REQUIRED",
                f"reason_note is required for reason_code {reason_code}.",
                "reason_note",
            )
        effective, error = _date_or_error(effective_on, "effective_on")
        if error:
            return error
        start = date.fromisoformat(ent.coverage_starts_on)
        if effective < start:
            correction = reason_code in ("RECORDED_IN_ERROR", "SUPERSEDED_BY_CORRECTION")
            if not correction or effective != start - timedelta(days=1):
                return _err(
                    "EFFECTIVE_BEFORE_START",
                    f"effective_on {effective.isoformat()} is before coverage_starts_on "
                    f"{ent.coverage_starts_on}; only a retirement in error may use one day before "
                    "the start date.",
                    "effective_on",
                )

        data = self.config.model_dump()
        row = data["entitlements"][entitlement_reference]
        row["status"] = "ENDED"
        row["coverage_ends_on"] = effective.isoformat()
        row["reason_code"] = reason_code
        if reason_note is not None:
            row["reason_note"] = reason_note
        self._install(data)
        return {
            "entitlement": self._ent_payload(self.config.entitlements[entitlement_reference], self._today()),
            "coverage_through": effective.isoformat(),
        }

AUTHORING_POLICY = {
    "seed": [
        "/organizations",
        "/accounts",
        "/contacts",
        "/entitlements",
        "/account_events",
        "/master_data_revisions",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/organization_seq",
        "/account_seq",
        "/contact_seq",
        "/entitlement_seq",
        "/event_seq",
        "/revision_seq",
    ],
    "collections": {
        "/organizations": {"key": "organization_reference", "counter": "/organization_seq"},
        "/accounts": {"key": "account_reference", "counter": "/account_seq"},
        "/contacts": {"key": "contact_reference", "counter": "/contact_seq"},
        "/entitlements": {"key": "entitlement_reference", "counter": "/entitlement_seq"},
        "/account_events": {"key": "event_reference", "counter": "/event_seq"},
        "/master_data_revisions": {"key": "revision_reference", "counter": "/revision_seq"},
    },
}


TOOL_CLASS = CustomerDirectory
