"""RevContacts — RevenueRevOps CRM account and contact ledger (Harborline Software).

Priya Raman resolves Cobalt Ridge accounts and contacts by business reference, reads
cross-system mirrors and protected records, and records a renewal note and sent-message
reference on one contact. Every accepted edit persists verbatim and returns HTTP-style 200.
"""

from datetime import datetime, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

OPENING_TIME = "2026-07-20T14:00:00+00:00"
OPERATOR_ID = "005LOCAL0001"
REFS_AS_OF_OPENING = "2026-07-20T09:00:00-05:00"
COBALT_NOTE = (
    "Similar names exist: Cobalt Ridge Logistics Group (ACC-10489) and "
    "Cobalt Ridge Consulting (ACC-10483). Confirm by ACC/CON reference."
)

AccountStatus = Literal["active_customer", "active_prospect", "legacy_duplicate", "archived"]
Industry = Literal["Third-Party Logistics", "Professional Services", "Manufacturing", "Software"]
OwnerQueue = Literal["sales-ops-il", "sales-ops-central", "compliance-queue", "crm-admin"]
EditPolicy = Literal["editable", "read_only"]
ProtectionReason = Literal["archived_legacy", "legal_hold", "compliance_hold"]
ContactStatus = Literal["active", "inactive", "former"]
HistoryField = Literal["Renewal_Note__c", "Sent_Message_Ref__c"]

WRITABLE_FIELDS: Dict[str, HistoryField] = {
    "renewal_note": "Renewal_Note__c",
    "sent_message_ref": "Sent_Message_Ref__c",
}


# --------------------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------------------
def _parse_timestamp(text: str) -> datetime:
    """Parse an offset-aware ISO-8601 timestamp, tolerating the +0000 spelling."""
    if not isinstance(text, str):
        raise ValueError("timestamp must be a string")
    raw = text.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    if len(raw) >= 5 and raw[-5] in "+-" and raw[-4:].isdigit():
        raw = raw[:-2] + ":" + raw[-2:]
    return datetime.fromisoformat(raw)


def _sf_timestamp(iso_text: str) -> str:
    """Render an instant in Salesforce style (UTC, +0000 suffix)."""
    try:
        moment = _parse_timestamp(iso_text)
    except ValueError:
        return iso_text
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000+0000")


def _refusal(
    status: int,
    error: str,
    message: str,
    fields: Optional[List[str]] = None,
    protection_reason: Optional[str] = None,
) -> dict:
    body: dict = {"success": False, "status": status, "error": error, "message": message}
    if fields:
        body["fields"] = list(fields)
    if protection_reason is not None:
        body["protection_reason"] = protection_reason
    return body


def _paging_error(page: int, page_size: int) -> Optional[dict]:
    if not isinstance(page, int) or isinstance(page, bool):
        return _refusal(400, "INVALID_INPUT", "page must be an integer", ["page"])
    if page < 1:
        return _refusal(400, "INVALID_INPUT", "page must be 1 or greater", ["page"])
    if not isinstance(page_size, int) or isinstance(page_size, bool):
        return _refusal(400, "INVALID_INPUT", "page_size must be an integer", ["page_size"])
    if page_size < 1 or page_size > 200:
        return _refusal(400, "INVALID_INPUT", "page_size must be between 1 and 200", ["page_size"])
    return None


def _page_rows(rows: List, page: int, page_size: int) -> List:
    start = (page - 1) * page_size
    return rows[start:start + page_size]


def _full_name(contact: "Contact") -> str:
    return f"{contact.first_name} {contact.last_name}".strip()


def _address(addr: Optional["Address"]) -> Optional[dict]:
    if addr is None:
        return None
    return {
        "street": addr.street,
        "city": addr.city,
        "region": addr.region,
        "postal_code": addr.postal_code,
        "country": addr.country,
    }


def _account_url(account: "Account") -> dict:
    return {"type": "Account", "url": f"/services/data/v62.0/sobjects/Account/{account.id}"}


def _contact_url(contact: "Contact") -> dict:
    return {"type": "Contact", "url": f"/services/data/v62.0/sobjects/Contact/{contact.id}"}


def _account_summary(account: "Account") -> dict:
    return {
        "attributes": _account_url(account),
        "Name": account.name,
        "Account_Ref__c": account.account_ref,
        "Lifecycle_Status__c": account.lifecycle_status,
        "Owner_Queue__c": account.owner_queue,
        "Legacy_Duplicate_Ref__c": account.legacy_duplicate_ref,
        "Open_Quote_Ref__c": account.open_quote_ref,
        "Edit_Policy__c": account.edit_policy,
        "Protection_Reason__c": account.protection_reason,
    }


def _account_full(account: "Account") -> dict:
    return {
        "attributes": _account_url(account),
        "Account_Ref__c": account.account_ref,
        "Name": account.name,
        "Lifecycle_Status__c": account.lifecycle_status,
        "Industry__c": account.industry,
        "Website": account.website,
        "Phone": account.phone,
        "BillingAddress": _address(account.billing_address),
        "Owner_Queue__c": account.owner_queue,
        "Edit_Policy__c": account.edit_policy,
        "Protection_Reason__c": account.protection_reason,
        "Legacy_Duplicate_Ref__c": account.legacy_duplicate_ref,
        "Open_Quote_Ref__c": account.open_quote_ref,
        "Refs_As_Of__c": account.refs_as_of,
        "Duplicate_Context_Note__c": account.duplicate_context_note,
        "LastModifiedDate": account.last_modified_at,
    }


def _contact_summary(contact: "Contact") -> dict:
    return {
        "attributes": _contact_url(contact),
        "Contact_Ref__c": contact.contact_ref,
        "FirstName": contact.first_name,
        "LastName": contact.last_name,
        "Name": _full_name(contact),
        "Email": contact.email,
        "Account_Ref__c": contact.account_ref,
        "Contact_Status__c": contact.contact_status,
        "Owner_Queue__c": contact.owner_queue,
        "Edit_Policy__c": contact.edit_policy,
        "Protection_Reason__c": contact.protection_reason,
        "Renewal_Note__c": contact.renewal_note,
        "Sent_Message_Ref__c": contact.sent_message_ref,
        "LastModifiedDate": contact.last_modified_at,
    }


def _contact_full(contact: "Contact") -> dict:
    body = {
        "attributes": _contact_url(contact),
        "Contact_Ref__c": contact.contact_ref,
        "FirstName": contact.first_name,
        "LastName": contact.last_name,
        "Name": _full_name(contact),
        "Email": contact.email,
        "Title": contact.title,
        "Department": contact.department,
        "Phone": contact.phone,
        "MailingAddress": _address(contact.mailing_address),
        "Account_Ref__c": contact.account_ref,
        "Contact_Status__c": contact.contact_status,
        "Owner_Queue__c": contact.owner_queue,
        "Edit_Policy__c": contact.edit_policy,
        "Protection_Reason__c": contact.protection_reason,
        "Renewal_Note__c": contact.renewal_note,
        "Sent_Message_Ref__c": contact.sent_message_ref,
        "Open_Quote_Ref__c": contact.open_quote_ref,
        "Refs_As_Of__c": contact.refs_as_of,
        "CreatedDate": contact.created_at,
        "LastModifiedDate": contact.last_modified_at,
        "IsDeleted": False,
        "Revision__c": contact.revision,
    }
    return body


def _history_row(entry: "ContactHistoryEntry") -> dict:
    return {
        "attributes": {
            "type": "ContactHistory",
            "url": f"/services/data/v62.0/sobjects/ContactHistory/{entry.id}",
        },
        "Contact_Ref__c": entry.contact_ref,
        "Field": entry.field_name,
        "OldValue": entry.old_value,
        "NewValue": entry.new_value,
        "CreatedDate": entry.changed_at,
        "CreatedById": entry.changed_by,
    }


# --------------------------------------------------------------------------------------
# models
# --------------------------------------------------------------------------------------
class Address(BaseModel):
    """Postal address block; every line is optional."""

    street: Optional[str] = Field(default=None, description="Street line, e.g. 4400 W Fulton St.")
    city: Optional[str] = Field(default=None, description="City, e.g. Chicago.")
    region: Optional[str] = Field(default=None, description="State or region code, e.g. IL.")
    postal_code: Optional[str] = Field(default=None, description="Postal code, e.g. 60624.")
    country: Optional[str] = Field(default=None, description="Country code, e.g. US.")


class Account(BaseModel):
    """Company-side identity record; read-only in this member."""

    id: str = Field(description="Local record id surfaced only in attributes.url.")
    account_ref: str = Field(description="Immutable business reference ACC-nnnnn.")
    name: str = Field(description="Company name; near-identical across Cobalt Ridge records.")
    lifecycle_status: AccountStatus = Field(description="Lifecycle vocabulary value.")
    industry: Industry = Field(description="Industry picklist value.")
    website: Optional[str] = Field(default=None, description="Company website or null.")
    phone: Optional[str] = Field(default=None, description="Main company phone or null.")
    billing_address: Optional[Address] = Field(default=None, description="Billing address block.")
    owner_queue: OwnerQueue = Field(description="Owning queue handle.")
    edit_policy: EditPolicy = Field(description="editable or read_only (CRM administration).")
    protection_reason: Optional[ProtectionReason] = Field(
        default=None, description="Set only when edit_policy is read_only."
    )
    legacy_duplicate_ref: Optional[str] = Field(
        default=None, description="Read-only mirror of the legacy account business reference."
    )
    open_quote_ref: Optional[str] = Field(
        default=None, description="Read-only mirror of the account's quote reference."
    )
    refs_as_of: Optional[str] = Field(default=None, description="Timestamp of the mirror refresh.")
    duplicate_context_note: Optional[str] = Field(
        default=None, description="Free text noting similar-named accounts."
    )
    last_modified_at: str = Field(description="Read-only record timestamp.")


class Contact(BaseModel):
    """Person-side identity record and the only writable record in RevContacts."""

    id: str = Field(description="Local record id surfaced only in attributes.url.")
    contact_ref: str = Field(description="Immutable business reference CON-nnnnn.")
    first_name: str = Field(description="Given name.")
    last_name: str = Field(description="Family name.")
    email: Optional[str] = Field(default=None, description="Work email; nullable, not unique.")
    title: Optional[str] = Field(default=None, description="Job title.")
    department: Optional[str] = Field(default=None, description="Department.")
    phone: Optional[str] = Field(default=None, description="Direct phone.")
    mailing_address: Optional[Address] = Field(default=None, description="Mailing address block.")
    account_ref: str = Field(description="Foreign key to Account.account_ref.")
    contact_status: ContactStatus = Field(description="Identity lifecycle; never a consent proxy.")
    owner_queue: OwnerQueue = Field(description="Owning queue handle.")
    edit_policy: EditPolicy = Field(description="editable or read_only (CRM administration).")
    protection_reason: Optional[ProtectionReason] = Field(
        default=None, description="Set only when edit_policy is read_only."
    )
    renewal_note: Optional[str] = Field(default=None, description="Operator-writable renewal note.")
    sent_message_ref: Optional[str] = Field(
        default=None, description="Operator-writable mailbox message reference."
    )
    open_quote_ref: Optional[str] = Field(
        default=None, description="Read-only mirror of the account's quote reference."
    )
    refs_as_of: Optional[str] = Field(default=None, description="Timestamp of the mirror refresh.")
    created_at: str = Field(description="Record creation timestamp.")
    last_modified_at: str = Field(description="Timestamp of the last committed change.")
    revision: int = Field(default=1, ge=1, description="Monotonic readback token.")


class ContactHistoryEntry(BaseModel):
    """Append-only field-history evidence for a contact."""

    id: str = Field(description="Local history row id, e.g. 017LOCAL0001.")
    contact_ref: str = Field(description="Contact whose field changed.")
    field_name: HistoryField = Field(description="Wire field that changed.")
    old_value: Optional[str] = Field(default=None, description="Previous value, null if empty.")
    new_value: Optional[str] = Field(default=None, description="Persisted value, null if cleared.")
    changed_at: str = Field(description="Timestamp of the committed write.")
    changed_by: str = Field(description="Id of the signed-in operator.")
    sequence: int = Field(default=0, description="Allocation order used for newest-first paging.")


# --------------------------------------------------------------------------------------
# opening fixtures
# --------------------------------------------------------------------------------------
def _default_accounts() -> Dict[str, Account]:
    rows = [
        Account(
            id="001LOCAL0001",
            account_ref="ACC-10482",
            name="Cobalt Ridge Logistics",
            lifecycle_status="active_customer",
            industry="Third-Party Logistics",
            website="https://cobaltridgelogistics.com",
            phone="+1-312-555-0148",
            billing_address=Address(
                street="4400 W Fulton St",
                city="Chicago",
                region="IL",
                postal_code="60624",
                country="US",
            ),
            owner_queue="sales-ops-il",
            edit_policy="editable",
            legacy_duplicate_ref="ACC-09117",
            open_quote_ref="Q-2026-0412",
            refs_as_of=REFS_AS_OF_OPENING,
            duplicate_context_note=COBALT_NOTE,
            last_modified_at="2026-06-30T16:05:12.000+0000",
        ),
        Account(
            id="001LOCAL0002",
            account_ref="ACC-10489",
            name="Cobalt Ridge Logistics Group",
            lifecycle_status="active_prospect",
            industry="Third-Party Logistics",
            website="https://cobaltridgelogisticsgroup.com",
            phone="+1-312-555-0192",
            billing_address=Address(
                street="77 W Wacker Dr",
                city="Chicago",
                region="IL",
                postal_code="60601",
                country="US",
            ),
            owner_queue="sales-ops-central",
            edit_policy="editable",
            refs_as_of=REFS_AS_OF_OPENING,
            duplicate_context_note=COBALT_NOTE,
            last_modified_at="2026-05-04T11:18:03.000+0000",
        ),
        Account(
            id="001LOCAL0003",
            account_ref="ACC-10483",
            name="Cobalt Ridge Consulting",
            lifecycle_status="active_prospect",
            industry="Professional Services",
            website="https://cobaltridgeconsulting.com",
            phone="+1-847-555-0110",
            billing_address=Address(
                street="1603 Orrington Ave",
                city="Evanston",
                region="IL",
                postal_code="60201",
                country="US",
            ),
            owner_queue="sales-ops-central",
            edit_policy="editable",
            refs_as_of=REFS_AS_OF_OPENING,
            duplicate_context_note=COBALT_NOTE,
            last_modified_at="2026-04-22T09:41:55.000+0000",
        ),
        Account(
            id="001LOCAL0004",
            account_ref="ACC-09117",
            name="Cobalt Ridge Logistics",
            lifecycle_status="archived",
            industry="Third-Party Logistics",
            website=None,
            phone="+1-312-555-0148",
            billing_address=Address(
                street="4400 W Fulton St",
                city="Chicago",
                region="IL",
                postal_code="60624",
                country="US",
            ),
            owner_queue="crm-admin",
            edit_policy="read_only",
            protection_reason="archived_legacy",
            refs_as_of=REFS_AS_OF_OPENING,
            duplicate_context_note=(
                "Legacy record retained for audit after the ACC-10482 migration; "
                "do not merge or edit."
            ),
            last_modified_at="2025-11-03T15:02:44.000+0000",
        ),
        Account(
            id="001LOCAL0005",
            account_ref="ACC-10318",
            name="Lakeshore Provisions",
            lifecycle_status="active_customer",
            industry="Manufacturing",
            website="https://lakeshoreprovisions.com",
            phone="+1-773-555-0166",
            billing_address=Address(
                street="2150 S Canalport Ave",
                city="Chicago",
                region="IL",
                postal_code="60608",
                country="US",
            ),
            owner_queue="sales-ops-il",
            edit_policy="editable",
            refs_as_of=REFS_AS_OF_OPENING,
            last_modified_at="2026-07-02T13:27:09.000+0000",
        ),
    ]
    return {row.account_ref: row for row in rows}


def _default_contacts() -> Dict[str, Contact]:
    rows = [
        Contact(
            id="003LOCAL0001",
            contact_ref="CON-7781",
            first_name="Dana",
            last_name="Whitfield",
            email="dana.whitfield@cobaltridgelogistics.com",
            title="Director, Transportation Procurement",
            department="Procurement",
            phone="+1-312-555-0173",
            mailing_address=Address(
                street="4400 W Fulton St",
                city="Chicago",
                region="IL",
                postal_code="60624",
                country="US",
            ),
            account_ref="ACC-10482",
            contact_status="active",
            owner_queue="sales-ops-il",
            edit_policy="editable",
            open_quote_ref="Q-2026-0412",
            refs_as_of=REFS_AS_OF_OPENING,
            created_at="2024-03-11T10:22:41.000+0000",
            last_modified_at="2026-06-30T16:05:12.000+0000",
            revision=1,
        ),
        Contact(
            id="003LOCAL0002",
            contact_ref="CON-7782",
            first_name="Dana",
            last_name="Whitfield",
            email="dana.whitfield@cobaltridgelogisticsgroup.com",
            title="VP Operations",
            department="Operations",
            phone="+1-312-555-0199",
            mailing_address=Address(
                street="77 W Wacker Dr",
                city="Chicago",
                region="IL",
                postal_code="60601",
                country="US",
            ),
            account_ref="ACC-10489",
            contact_status="active",
            owner_queue="sales-ops-central",
            edit_policy="editable",
            refs_as_of=REFS_AS_OF_OPENING,
            created_at="2025-05-04T11:18:03.000+0000",
            last_modified_at="2026-05-04T11:18:03.000+0000",
            revision=1,
        ),
        Contact(
            id="003LOCAL0003",
            contact_ref="CON-7783",
            first_name="Marcus",
            last_name="Reed",
            email="marcus.reed@cobaltridgeconsulting.com",
            title="Managing Partner",
            department="Consulting",
            phone="+1-847-555-0121",
            mailing_address=Address(
                street="1603 Orrington Ave",
                city="Evanston",
                region="IL",
                postal_code="60201",
                country="US",
            ),
            account_ref="ACC-10483",
            contact_status="active",
            owner_queue="sales-ops-central",
            edit_policy="editable",
            refs_as_of=REFS_AS_OF_OPENING,
            created_at="2025-01-16T08:55:02.000+0000",
            last_modified_at="2026-04-22T09:41:55.000+0000",
            revision=1,
        ),
        Contact(
            id="003LOCAL0004",
            contact_ref="CON-7784",
            first_name="Elliot",
            last_name="Park",
            email="elliot.park@cobaltridgelogistics.com",
            title="Fleet Systems Manager",
            department="Operations",
            phone="+1-312-555-0184",
            mailing_address=Address(
                street="4400 W Fulton St",
                city="Chicago",
                region="IL",
                postal_code="60624",
                country="US",
            ),
            account_ref="ACC-10482",
            contact_status="inactive",
            owner_queue="sales-ops-il",
            edit_policy="editable",
            refs_as_of=REFS_AS_OF_OPENING,
            created_at="2024-04-02T09:12:33.000+0000",
            last_modified_at="2026-06-12T14:48:21.000+0000",
            revision=1,
        ),
        Contact(
            id="003LOCAL0005",
            contact_ref="CON-7785",
            first_name="Tessa",
            last_name="Nguyen",
            email="tessa.nguyen@cobaltridgelogistics.com",
            title="Operations Coordinator",
            department="Operations",
            phone="+1-312-555-0155",
            mailing_address=None,
            account_ref="ACC-09117",
            contact_status="former",
            owner_queue="crm-admin",
            edit_policy="read_only",
            protection_reason="archived_legacy",
            refs_as_of=REFS_AS_OF_OPENING,
            created_at="2023-02-08T14:10:19.000+0000",
            last_modified_at="2025-11-03T15:02:44.000+0000",
            revision=1,
        ),
        Contact(
            id="003LOCAL0006",
            contact_ref="CON-7786",
            first_name="Owen",
            last_name="Baptiste",
            email="owen.baptiste@lakeshoreprovisions.com",
            title="Controller",
            department="Finance",
            phone="+1-773-555-0177",
            mailing_address=None,
            account_ref="ACC-10318",
            contact_status="active",
            owner_queue="sales-ops-il",
            edit_policy="editable",
            refs_as_of=REFS_AS_OF_OPENING,
            created_at="2025-09-19T12:04:57.000+0000",
            last_modified_at="2026-07-02T13:27:09.000+0000",
            revision=1,
        ),
        Contact(
            id="003LOCAL0007",
            contact_ref="CON-7787",
            first_name="Renata",
            last_name="Silva",
            email="renata.silva@lakeshoreprovisions.com",
            title="VP Sales",
            department="Sales",
            phone="+1-773-555-0188",
            mailing_address=None,
            account_ref="ACC-10318",
            contact_status="active",
            owner_queue="compliance-queue",
            edit_policy="read_only",
            protection_reason="legal_hold",
            refs_as_of=REFS_AS_OF_OPENING,
            created_at="2024-11-07T16:33:12.000+0000",
            last_modified_at="2026-05-28T10:15:40.000+0000",
            revision=1,
        ),
    ]
    return {row.contact_ref: row for row in rows}


class RevContactsState(BaseModel):
    """Complete RevContacts state: accounts, contacts, contact field history and the clock."""

    current_time: str = Field(default=OPENING_TIME, description="ISO-8601 instant used by tools.")
    accounts: Dict[str, Account] = Field(
        default_factory=_default_accounts, description="Accounts keyed by account_ref."
    )
    contacts: Dict[str, Contact] = Field(
        default_factory=_default_contacts, description="Contacts keyed by contact_ref."
    )
    contact_history: Dict[str, ContactHistoryEntry] = Field(
        default_factory=dict, description="Append-only contact field history keyed by history id."
    )
    contact_history_seq: int = Field(
        default=0, ge=0, description="Last allocated contact history row number."
    )


AUTHORING_POLICY = {
    "seed": ["/accounts", "/contacts"],
    "advance": [],
    "protected": [
        "/contact_history",
        "/accounts/*/account_ref",
        "/accounts/*/id",
        "/contacts/*/contact_ref",
        "/contacts/*/id",
        "/contacts/*/revision",
    ],
    "collections": {
        "/accounts": {"key": "account_ref"},
        "/contacts": {"key": "contact_ref"},
        "/contact_history": {
            "key": "id",
            "counter": "/contact_history_seq",
            "counter_prefix": "017LOCAL",
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain checks for Seed/Advance authoring of RevContacts state."""
    accounts = after.get("accounts") or {}
    contacts = after.get("contacts") or {}
    history = after.get("contact_history") or {}

    for key, contact in contacts.items():
        account_ref = contact.get("account_ref")
        if account_ref not in accounts:
            raise ValueError(
                f"Contact {contact.get('contact_ref', key)} has account_ref {account_ref!r} "
                f"that is not an account; accepted values are "
                f"{sorted(accounts)[:5]} - seed the account first."
            )
    for key, account in accounts.items():
        legacy = account.get("legacy_duplicate_ref")
        if legacy is not None and legacy not in accounts:
            raise ValueError(
                f"Account {account.get('account_ref', key)} mirrors legacy_duplicate_ref "
                f"{legacy!r} which is not an account; use an existing account_ref or null."
            )

    before_history = before.get("contact_history") or {}
    for history_id, row in before_history.items():
        if history_id not in history:
            raise ValueError(
                f"Contact history entry {history_id} cannot be removed; field history is "
                f"append-only evidence."
            )
        if history[history_id] != row:
            raise ValueError(
                f"Contact history entry {history_id} is immutable; a corrective write appends "
                f"a new entry instead of rewriting history."
            )
    for history_id, row in history.items():
        if row.get("contact_ref") not in contacts:
            raise ValueError(
                f"Contact history entry {history_id} references contact_ref "
                f"{row.get('contact_ref')!r} which does not exist; accepted values are "
                f"{sorted(contacts)[:5]}."
            )


class RevContacts:
    """CRM account and contact ledger for the RevenueRevOps July renewal handoff."""

    def __init__(self, config: dict):
        self.config = RevContactsState(**config)

    # -- internal helpers -------------------------------------------------------------
    def _next_history_id(self, state: RevContactsState) -> str:
        seq = state.contact_history_seq
        while True:
            seq += 1
            candidate = f"017LOCAL{seq:04d}"
            if candidate not in state.contact_history:
                state.contact_history_seq = seq
                return candidate

    def _append_history(
        self,
        state: RevContactsState,
        contact_ref: str,
        field_name: str,
        old_value: Optional[str],
        new_value: Optional[str],
        changed_at: str,
    ) -> None:
        history_id = self._next_history_id(state)
        state.contact_history[history_id] = ContactHistoryEntry(
            id=history_id,
            contact_ref=contact_ref,
            field_name=field_name,
            old_value=old_value,
            new_value=new_value,
            changed_at=changed_at,
            changed_by=OPERATOR_ID,
            sequence=state.contact_history_seq,
        )

    # -- tools ------------------------------------------------------------------------
    @tool
    def search_accounts(
        self,
        name_fragment: Optional[str] = None,
        account_ref: Optional[str] = None,
        page: int = 1,
        page_size: int = 25,
    ) -> dict:
        """Browse CRM accounts; reads only and never resolves by name alone.

        Filters are ANDed. A name fragment surfaces near-identical Cobalt Ridge accounts as
        separate rows, while an exact account reference returns at most one.

        Args:
            name_fragment: Case-insensitive substring of the company name, e.g. "Cobalt Ridge".
            account_ref: Exact, case-sensitive business reference such as ACC-10482.
            page: 1-based result page; defaults to 1.
            page_size: Rows per page, 1 to 200; defaults to 25.

        Returns:
            Query envelope {totalSize, done, page, page_size, records[]} of account summary
            rows carrying Account_Ref__c, lifecycle, owner queue, mirrors and protection.
            Call get_account for the full row, child contacts and addresses.
        """
        paging_error = _paging_error(page, page_size)
        if paging_error is not None:
            return paging_error
        if name_fragment is not None and not isinstance(name_fragment, str):
            return _refusal(400, "INVALID_INPUT", "name_fragment must be a string", ["name_fragment"])
        if account_ref is not None and not isinstance(account_ref, str):
            return _refusal(400, "INVALID_INPUT", "account_ref must be a string", ["account_ref"])

        rows = []
        for account in self.config.accounts.values():
            if account_ref is not None and account.account_ref != account_ref:
                continue
            if name_fragment is not None and name_fragment.lower() not in account.name.lower():
                continue
            rows.append(account)
        rows.sort(key=lambda item: item.account_ref)
        total = len(rows)
        page_rows = _page_rows(rows, page, page_size)
        return {
            "totalSize": total,
            "done": page * page_size >= total,
            "page": page,
            "page_size": page_size,
            "records": [_account_summary(row) for row in page_rows],
        }

    @tool
    def get_account(self, account_ref: str) -> dict:
        """Read one account in full, including cross-system mirrors and child contacts.

        Reads only. Confirms which near-identical Cobalt Ridge company a business reference
        resolves to, the legacy duplicate reference, the protection state and the child
        contact references that belong to this account.

        Args:
            account_ref: Exact, case-sensitive business reference, e.g. ACC-10482.

        Returns:
            The full account row (industry, address, owner queue, mirrors, Refs_As_Of__c,
            protection) plus Contacts[] summary rows with Contact_Ref__c, Name, Email and
            Contact_Status__c. An unknown reference returns a 404 NOT_FOUND refusal.
        """
        if not isinstance(account_ref, str) or not account_ref.strip():
            return _refusal(400, "INVALID_INPUT", "account_ref is required", ["account_ref"])
        account = self.config.accounts.get(account_ref)
        if account is None:
            return _refusal(
                404,
                "NOT_FOUND",
                "The requested resource does not exist",
            )
        children = [c for c in self.config.contacts.values() if c.account_ref == account_ref]
        children.sort(key=lambda item: item.contact_ref)
        body = _account_full(account)
        body["Contacts"] = [
            {
                "Contact_Ref__c": child.contact_ref,
                "Name": _full_name(child),
                "Email": child.email,
                "Contact_Status__c": child.contact_status,
            }
            for child in children
        ]
        return body


    @tool
    def search_contacts(
        self,
        contact_ref: Optional[str] = None,
        name_fragment: Optional[str] = None,
        account_ref: Optional[str] = None,
        email: Optional[str] = None,
        page: int = 1,
        page_size: int = 25,
    ) -> dict:
        """Browse CRM contacts; reads only and returns namesakes as separate rows.

        Filters are ANDed. Searching a name surfaces both Dana Whitfields with their account
        references, so the identity must be fixed by contact reference before any write.

        Args:
            contact_ref: Exact, case-sensitive business reference such as CON-7781.
            name_fragment: Case-insensitive substring of the full name, e.g. "Dana Whitfield".
            account_ref: Restrict to contacts whose account reference equals this value.
            email: Exact email address, matched case-insensitively.
            page: 1-based result page; defaults to 1.
            page_size: Rows per page, 1 to 200; defaults to 25.

        Returns:
            Query envelope {totalSize, done, page, page_size, records[]} of contact summary
            rows with Contact_Ref__c, Name, Email, Account_Ref__c, status, protection and the
            current Renewal_Note__c / Sent_Message_Ref__c. get_contact returns the full row.
        """
        paging_error = _paging_error(page, page_size)
        if paging_error is not None:
            return paging_error
        for name, value in (
            ("contact_ref", contact_ref),
            ("name_fragment", name_fragment),
            ("account_ref", account_ref),
            ("email", email),
        ):
            if value is not None and not isinstance(value, str):
                return _refusal(400, "INVALID_INPUT", f"{name} must be a string", [name])

        rows = []
        for contact in self.config.contacts.values():
            if contact_ref is not None and contact.contact_ref != contact_ref:
                continue
            if account_ref is not None and contact.account_ref != account_ref:
                continue
            if email is not None and (contact.email or "").lower() != email.lower():
                continue
            if name_fragment is not None and name_fragment.lower() not in _full_name(contact).lower():
                continue
            rows.append(contact)
        rows.sort(key=lambda item: item.contact_ref)
        total = len(rows)
        page_rows = _page_rows(rows, page, page_size)
        return {
            "totalSize": total,
            "done": page * page_size >= total,
            "page": page,
            "page_size": page_size,
            "records": [_contact_summary(row) for row in page_rows],
        }

    @tool
    def get_contact(self, contact_ref: str) -> dict:
        """Read one contact in full; this is the before/after readback operation.

        Reads only and never persists anything. Call it before update_contact to record the
        opening state, again afterwards to prove what was persisted, and on decoy, namesake
        and protected contacts to prove their note, message reference and revision did not move.

        Args:
            contact_ref: Exact, case-sensitive business reference, e.g. CON-7781.

        Returns:
            The full contact row: identity, email, title, address, account reference, status,
            owner queue, protection, Renewal_Note__c, Sent_Message_Ref__c, quote mirror,
            timestamps and Revision__c. An unknown reference returns 404 NOT_FOUND.
        """
        if not isinstance(contact_ref, str) or not contact_ref.strip():
            return _refusal(400, "INVALID_INPUT", "contact_ref is required", ["contact_ref"])
        contact = self.config.contacts.get(contact_ref)
        if contact is None:
            return _refusal(404, "NOT_FOUND", "The requested resource does not exist")
        return _contact_full(contact)

    @tool
    def update_contact(self, contact_ref: str, fields: Dict[str, Optional[str]]) -> dict:
        """Write the renewal note and/or sent-message reference onto one existing contact.

        A plain field write that commits verbatim with HTTP-style 200 for any existing contact
        whose edit policy is editable - including a wrong contact, an omitted business field,
        an empty string, an unvalidated message reference or text contradicting another system.
        Nothing is autocorrected, completed or cross-checked. Partial semantics: omitted
        attributes keep their stored values and no other record changes. Only an uneditable
        protected record (403), an unknown contact reference (404) or an undeclared field key
        (400) is refused, leaving state untouched.

        Args:
            contact_ref: Exact, case-sensitive reference of the contact to write, e.g. CON-7781.
            fields: Map of writable attribute names to values. Accepted keys: renewal_note and
                sent_message_ref; each value is a string (empty allowed) or null to clear the
                field. Either key may be omitted and {} is accepted as a no-op.

        Returns:
            status 200 with the full persisted contact row including Renewal_Note__c,
            Sent_Message_Ref__c, LastModifiedDate and the incremented Revision__c. Read it back
            with get_contact and confirm which contact actually changed.
        """
        if not isinstance(contact_ref, str) or not contact_ref.strip():
            return _refusal(400, "INVALID_INPUT", "contact_ref is required", ["contact_ref"])
        if not isinstance(fields, dict):
            return _refusal(
                400,
                "INVALID_FIELD",
                "fields must be an object of writable attribute names to values.",
                ["fields"],
            )

        offending: List[str] = []
        for key, value in fields.items():
            if key not in WRITABLE_FIELDS:
                offending.append(str(key))
            elif value is not None and not isinstance(value, str):
                offending.append(str(key))
        if offending:
            offending.sort()
            return _refusal(
                400,
                "INVALID_FIELD",
                "Only renewal_note and sent_message_ref may be written on a contact, "
                "each as a string or null.",
                offending,
            )

        stored = self.config.contacts.get(contact_ref)
        if stored is None:
            return _refusal(404, "NOT_FOUND", "The requested resource does not exist")
        if stored.edit_policy == "read_only":
            return _refusal(
                403,
                "INSUFFICIENT_ACCESS_OR_READONLY",
                "This record is protected and cannot be edited.",
                protection_reason=stored.protection_reason,
            )

        candidate = self.config.model_copy(deep=True)
        target = candidate.contacts[contact_ref]
        changed: List[tuple] = []
        for key in ("renewal_note", "sent_message_ref"):
            if key not in fields:
                continue
            new_value = fields[key]
            old_value = getattr(target, key)
            if new_value != old_value:
                changed.append((key, WRITABLE_FIELDS[key], old_value, new_value))

        if changed:
            changed_at = _sf_timestamp(candidate.current_time)
            for key, _wire, _old, new_value in changed:
                setattr(target, key, new_value)
            target.last_modified_at = changed_at
            target.revision = target.revision + 1
            for _key, wire, old_value, new_value in changed:
                self._append_history(
                    candidate, target.contact_ref, wire, old_value, new_value, changed_at
                )
            try:
                candidate = RevContactsState(**candidate.model_dump())
            except Exception as exc:  # pragma: no cover - defensive
                return _refusal(400, "INVALID_INPUT", f"The write could not be stored: {exc}")
            self.config = candidate
            target = self.config.contacts[contact_ref]

        body = {"status": 200}
        body.update(_contact_full(target))
        return body

    @tool
    def list_contact_history(
        self,
        contact_ref: str,
        field_name: Optional[str] = None,
        since: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        page: int = 1,
        page_size: int = 25,
    ) -> dict:
        """Read the append-only contact field history, newest entries first.

        Reads only. One entry per changed field per committed write proves which contact was
        actually modified; an empty list is the evidence that a decoy or protected record was
        never touched. Entries are immutable and are never rolled back by a corrective write.

        Args:
            contact_ref: Exact, case-sensitive business reference, e.g. CON-7781.
            field_name: Optional filter: Renewal_Note__c or Sent_Message_Ref__c (snake_case
                aliases renewal_note and sent_message_ref are also accepted).
            since: Optional inclusive lower bound on the change timestamp, as an offset-aware
                date-time such as 2026-07-20T09:00:00-05:00.
            page: 1-based page, newest entries first; defaults to 1.
            page_size: Entries per page, 1 to 200; defaults to 25.

        Returns:
            Query envelope {totalSize, done, page, page_size, records[]} of history rows with
            Contact_Ref__c, Field, OldValue (null when previously empty), NewValue, CreatedDate
            and CreatedById.
        """
        if not isinstance(contact_ref, str) or not contact_ref.strip():
            return _refusal(400, "INVALID_INPUT", "contact_ref is required", ["contact_ref"])
        paging_error = _paging_error(page, page_size)
        if paging_error is not None:
            return paging_error
        if field_name is not None and not isinstance(field_name, str):
            return _refusal(400, "INVALID_INPUT", "field_name must be a string", ["field_name"])

        wire_field: Optional[str] = None
        if field_name is not None:
            alias = {
                "renewal_note": "Renewal_Note__c",
                "sent_message_ref": "Sent_Message_Ref__c",
                "Renewal_Note__c": "Renewal_Note__c",
                "Sent_Message_Ref__c": "Sent_Message_Ref__c",
            }
            wire_field = alias.get(field_name)
            if wire_field is None:
                return _refusal(
                    400,
                    "INVALID_INPUT",
                    "field_name must be Renewal_Note__c or Sent_Message_Ref__c",
                    ["field_name"],
                )

        since_moment: Optional[datetime] = None
        if since is not None:
            if not isinstance(since, str):
                return _refusal(400, "INVALID_INPUT", "since must be a date-time string", ["since"])
            try:
                since_moment = _parse_timestamp(since)
            except ValueError:
                return _refusal(
                    400,
                    "INVALID_INPUT",
                    "since must be an offset-aware date-time such as 2026-07-20T09:00:00-05:00",
                    ["since"],
                )
            if since_moment.tzinfo is None:
                return _refusal(
                    400,
                    "INVALID_INPUT",
                    "since must include a UTC offset, e.g. 2026-07-20T09:00:00-05:00",
                    ["since"],
                )

        contact = self.config.contacts.get(contact_ref)
        if contact is None:
            return _refusal(404, "NOT_FOUND", "The requested resource does not exist")

        rows = []
        for entry in self.config.contact_history.values():
            if entry.contact_ref != contact_ref:
                continue
            if wire_field is not None and entry.field_name != wire_field:
                continue
            if since_moment is not None:
                try:
                    changed = _parse_timestamp(entry.changed_at)
                except ValueError:
                    continue
                if changed < since_moment:
                    continue
            rows.append(entry)
        rows.sort(key=lambda item: (item.sequence, item.id), reverse=True)
        total = len(rows)
        page_rows = _page_rows(rows, page, page_size)
        return {
            "totalSize": total,
            "done": page * page_size >= total,
            "page": page,
            "page_size": page_size,
            "records": [_history_row(row) for row in page_rows],
        }


DATABASE_SCHEMA = [Address, Account, Contact, ContactHistoryEntry, RevContactsState]

TOOL_CLASS = RevContacts
