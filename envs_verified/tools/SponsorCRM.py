"""SponsorCRM - sponsor identity and contact ledger for Twin Forks Summit 2026.

Salesforce-style Account / Contact / Note / Outreach_Record__c surface for the
sponsorship operations coordinator.  Opening instant 2026-07-20T14:00:00Z
(08:00 MDT in Boise, Idaho).  Timestamps are stored in UTC and rendered in
Salesforce ``+0000`` form.  This member owns sponsor identity and relationship
context only; contract rights, venue inventory, ticket allocations, the
timetable workbook, business mail and the event channel are peer-owned.
"""

import base64
import json
import re
from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

OPERATOR_ID = "005TF0000001001"
OPENING_INSTANT = "2026-07-20T14:00:00+00:00"
CURSOR_PREFIX = "/services/data/v60.0/query/"
SOBJECTS_PREFIX = "/services/data/v60.0/sobjects/"
SPONSOR_KEY_RE = re.compile(r"^SP-\d{4}$")
CONTACT_KEY_RE = re.compile(r"^CT-\d{4}$")
OUTREACH_KEY_RE = re.compile(r"^OR-\d{4}$")
DEFAULT_PAGE_SIZE = 2000
MAX_PAGE_SIZE = 2000

AccountType = Literal[
    "Customer - Direct",
    "Customer - Channel",
    "Channel Partner / Reseller",
    "Installation Partner",
    "Technology Partner",
    "Prospect",
    "Other",
]


class _Refusal(Exception):
    """Controlled refusal carrying the shared Salesforce-style error envelope."""

    def __init__(self, code: str, message: str, field: str, status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field
        self.status = status

    def envelope(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "fields": [self.field]}}


class SponsorAccount(BaseModel):
    """Sponsor legal and relationship record; the only source of sponsor identity."""

    Id: str = Field(description="Salesforce-style account record id; joins to SponsorContact.AccountId.")
    Name: str = Field(description="Sponsor display or legal name; duplicate names are deliberate and are not identifiers.")
    Type: AccountType = Field(description="Salesforce Account picklist value.")
    Industry: str = Field(default="", description="Industry context such as Financial Services.")
    External_Id__c: str = Field(description="Unique sponsor key in the form SP-####; the stable cross-system identity key.")
    Account_Status__c: Literal["ACTIVE", "PENDING", "CANCELLED"] = Field(
        description="Read-only relationship status; WITHDRAWN and CONFIRMED belong to contract benefit lines."
    )
    Contract_Reference__c: Optional[str] = Field(default=None, description="Descriptive contract label TFS26-041 on SP-2047 only.")
    Current_Revision_Label__c: Optional[str] = Field(default=None, description="Descriptive revision label TFS26-041-R4 on SP-2047 only.")
    Primary_Contact_Key__c: Optional[str] = Field(default=None, description="Contact key of the account primary contact; CT-8842 on SP-2047.")
    OwnerId: str = Field(description="Salesforce-style id of the account owner.")
    Description: str = Field(default="", description="Relationship context text.")
    CreatedDate: str = Field(description="Read-only UTC creation timestamp in Salesforce +0000 format.")
    LastModifiedDate: str = Field(description="Read-only UTC last-modified timestamp in Salesforce +0000 format.")


class SponsorContact(BaseModel):
    """Person to address sponsorship outreach to, with deliverability evidence."""

    Id: str = Field(description="Salesforce-style contact record id; unique per contact.")
    AccountId: str = Field(description="Account id of the single owning sponsor account.")
    FirstName: str = Field(default="", description="Given name.")
    LastName: str = Field(description="Family name.")
    Name: str = Field(description="Read-only display name formed from first and last name.")
    Title: str = Field(default="", description="Job title or former-role note.")
    Department: str = Field(default="", description="Department context.")
    Email: str = Field(default="", description="Exact email address to hand to SponsorMail; read-only in this member.")
    HasOptedOutOfEmail: bool = Field(default=False, description="Read-only opt-out flag.")
    EmailBouncedDate: Optional[str] = Field(default=None, description="Read-only bounce timestamp; omitted when no bounce.")
    EmailBouncedReason: Optional[str] = Field(default=None, description="Read-only bounce reason; omitted when no bounce.")
    Primary_Contact__c: bool = Field(default=False, description="Local primary-contact marker.")
    External_Id__c: str = Field(description="Unique contact key in the form CT-####.")
    CreatedDate: str = Field(description="Read-only UTC creation timestamp in Salesforce +0000 format.")
    LastModifiedDate: str = Field(description="Read-only UTC last-modified timestamp in Salesforce +0000 format.")


class AccountNote(BaseModel):
    """Read-only relationship instruction or revision notice attached to a sponsor account."""

    Id: str = Field(description="Salesforce-style note record id; stable readback key.")
    ParentId: str = Field(description="Account id the note is attached to.")
    Title: str = Field(description="Short note title.")
    Content: str = Field(description="Full read-only note text.")
    CreatedDate: str = Field(description="Read-only UTC creation timestamp in Salesforce +0000 format.")
    CreatedById: str = Field(description="Salesforce-style id of the note author.")
    IsPrivate: bool = Field(default=False, description="Source-model private-note flag.")
    Protected__c: bool = Field(default=False, description="True for legal or executive-restricted notes on SP-2047.")
    Access_Level__c: Literal["READ_ONLY", "STANDARD"] = Field(description="READ_ONLY for protected notes, STANDARD otherwise.")


class OutreachRecord(BaseModel):
    """Append-only record of the sponsor, contact and free-text revision used for outreach."""

    Id: str = Field(description="Simulator-local outreach record id in the form OR-####.")
    Sponsor_Key__c: str = Field(description="Sponsor key submitted verbatim; not resolved against SponsorAccount.")
    Contact_Key__c: str = Field(description="Contact key submitted verbatim; not resolved, matched or checked.")
    Purpose__c: str = Field(default="", description="Free-text purpose; may be empty and is never validated.")
    Contract_Revision__c: str = Field(default="", description="Free-text revision label; may be empty, stale or arbitrary.")
    Correction_Of__c: Optional[str] = Field(default=None, description="Optional OR-#### id of the mistaken record being corrected.")
    Recorded_Date__c: str = Field(description="UTC timestamp set from the environment clock at creation.")
    Recorded_By__c: str = Field(description="Salesforce-style id of the signed-in operator.")


def _seed_accounts() -> Dict[str, SponsorAccount]:
    rows = [
        SponsorAccount(
            Id="001TF0000002047",
            Name="Northwind Payments",
            Type="Customer - Direct",
            Industry="Financial Services",
            External_Id__c="SP-2047",
            Account_Status__c="ACTIVE",
            Contract_Reference__c="TFS26-041",
            Current_Revision_Label__c="TFS26-041-R4",
            Primary_Contact_Key__c="CT-8842",
            OwnerId=OPERATOR_ID,
            Description="Contracted Twin Forks Summit 2026 counterparty; contract TFS26-041, current revision TFS26-041-R4 effective 2026-07-17.",
            CreatedDate="2025-11-04T17:22:31.000+0000",
            LastModifiedDate="2026-07-17T16:05:44.000+0000",
        ),
        SponsorAccount(
            Id="001TF0000001712",
            Name="Northwind Payments",
            Type="Prospect",
            Industry="Financial Services",
            External_Id__c="SP-1712",
            Account_Status__c="CANCELLED",
            OwnerId=OPERATOR_ID,
            Description="Import duplicate of the same legal name, merged into SP-2047 in 2025. Do not use for outreach.",
            CreatedDate="2025-03-12T18:04:19.000+0000",
            LastModifiedDate="2025-08-19T21:37:52.000+0000",
        ),
        SponsorAccount(
            Id="001TF0000003188",
            Name="Northwind Payment Solutions LLC",
            Type="Customer - Direct",
            Industry="Financial Services",
            External_Id__c="SP-3188",
            Account_Status__c="ACTIVE",
            OwnerId=OPERATOR_ID,
            Description="Similar-name company; no Twin Forks Summit 2026 contract.",
            CreatedDate="2026-01-22T16:11:05.000+0000",
            LastModifiedDate="2026-05-28T19:44:10.000+0000",
        ),
        SponsorAccount(
            Id="001TF0000002049",
            Name="Northwind Payments Group",
            Type="Prospect",
            Industry="Financial Services",
            External_Id__c="SP-2049",
            Account_Status__c="PENDING",
            OwnerId=OPERATOR_ID,
            Description="Prospect created 2026-06-30; sponsorship agreement unsigned.",
            CreatedDate="2026-06-30T15:02:44.000+0000",
            LastModifiedDate="2026-06-30T15:02:44.000+0000",
        ),
        SponsorAccount(
            Id="001TF0000002051",
            Name="Northwind Payroll Services",
            Type="Other",
            Industry="Business Services",
            External_Id__c="SP-2051",
            Account_Status__c="CANCELLED",
            OwnerId=OPERATOR_ID,
            Description="2025 exhibitor; participation cancelled and not renewed for TFS26.",
            CreatedDate="2025-04-08T14:49:31.000+0000",
            LastModifiedDate="2025-09-30T20:18:07.000+0000",
        ),
    ]
    return {row.External_Id__c: row for row in rows}


def _seed_contacts() -> Dict[str, SponsorContact]:
    rows = [
        SponsorContact(
            Id="003TF0000008842",
            AccountId="001TF0000002047",
            FirstName="Dana",
            LastName="Whitfield",
            Name="Dana Whitfield",
            Title="VP Brand Partnerships",
            Department="Brand Partnerships",
            Email="dana.whitfield@northwindpayments.example",
            HasOptedOutOfEmail=False,
            Primary_Contact__c=True,
            External_Id__c="CT-8842",
            CreatedDate="2025-11-06T19:12:04.000+0000",
            LastModifiedDate="2026-06-02T15:10:08.000+0000",
        ),
        SponsorContact(
            Id="003TF0000008855",
            AccountId="001TF0000002047",
            FirstName="Priya",
            LastName="Raman",
            Name="Priya Raman",
            Title="Sponsorship Manager (former)",
            Department="Brand Partnerships",
            Email="priya.raman@northwindpayments.example",
            HasOptedOutOfEmail=True,
            Primary_Contact__c=False,
            External_Id__c="CT-8855",
            CreatedDate="2025-11-06T19:14:51.000+0000",
            LastModifiedDate="2026-04-14T17:02:33.000+0000",
        ),
        SponsorContact(
            Id="003TF0000008860",
            AccountId="001TF0000002047",
            FirstName="Accounts",
            LastName="Payable",
            Name="Accounts Payable",
            Title="Finance role address",
            Department="Finance",
            Email="ap@northwindpayments.example",
            HasOptedOutOfEmail=False,
            EmailBouncedDate="2026-05-12T15:41:09.000+0000",
            EmailBouncedReason="550 5.1.1 recipient address rejected",
            Primary_Contact__c=False,
            External_Id__c="CT-8860",
            CreatedDate="2025-12-02T16:33:20.000+0000",
            LastModifiedDate="2026-05-12T15:41:09.000+0000",
        ),
        SponsorContact(
            Id="003TF0000008849",
            AccountId="001TF0000003188",
            FirstName="Dana",
            LastName="Whitfield",
            Name="Dana Whitfield",
            Title="Marketing Director",
            Department="Marketing",
            Email="d.whitfield@nwpaymentsolutions.example",
            HasOptedOutOfEmail=False,
            Primary_Contact__c=False,
            External_Id__c="CT-8849",
            CreatedDate="2026-01-23T18:55:12.000+0000",
            LastModifiedDate="2026-05-28T19:44:10.000+0000",
        ),
        SponsorContact(
            Id="003TF0000009104",
            AccountId="001TF0000003188",
            FirstName="Marcus",
            LastName="Ibe",
            Name="Marcus Ibe",
            Title="Events Lead",
            Department="Marketing",
            Email="marcus.ibe@nwpaymentsolutions.example",
            HasOptedOutOfEmail=False,
            Primary_Contact__c=False,
            External_Id__c="CT-9104",
            CreatedDate="2026-02-11T15:20:47.000+0000",
            LastModifiedDate="2026-05-28T19:44:10.000+0000",
        ),
        SponsorContact(
            Id="003TF0000009077",
            AccountId="001TF0000001712",
            FirstName="Dana",
            LastName="Whitfield",
            Name="Dana Whitfield",
            Title="Client contact (stale)",
            Department="Finance",
            Email="whitfield@northwind-payments.example",
            HasOptedOutOfEmail=False,
            Primary_Contact__c=False,
            External_Id__c="CT-9077",
            CreatedDate="2025-03-14T17:08:33.000+0000",
            LastModifiedDate="2025-08-19T21:37:52.000+0000",
        ),
    ]
    return {row.External_Id__c: row for row in rows}


def _seed_notes() -> Dict[str, AccountNote]:
    rows = [
        AccountNote(
            Id="002TF0000000001",
            ParentId="001TF0000002047",
            Title="TFS26 correspondence rules",
            Content=(
                "All sponsor correspondence must cite the current contract revision. "
                "No public announcement or press wording without legal review. "
                "Address the named primary contact only."
            ),
            CreatedDate="2026-06-30T16:20:00.000+0000",
            CreatedById=OPERATOR_ID,
            IsPrivate=False,
            Protected__c=True,
            Access_Level__c="READ_ONLY",
        ),
        AccountNote(
            Id="002TF0000000002",
            ParentId="001TF0000002047",
            Title="2026-07-17 revision change notification",
            Content=(
                "Contract TFS26-041 moved from R3 to R4 effective 2026-07-17. "
                "Re-check all benefit references before outreach."
            ),
            CreatedDate="2026-07-17T16:05:44.000+0000",
            CreatedById=OPERATOR_ID,
            IsPrivate=False,
            Protected__c=True,
            Access_Level__c="READ_ONLY",
        ),
        AccountNote(
            Id="002TF0000000003",
            ParentId="001TF0000003188",
            Title="Account context",
            Content="No Twin Forks Summit 2026 contract on this account; routine renewal contact only.",
            CreatedDate="2026-02-02T18:12:00.000+0000",
            CreatedById=OPERATOR_ID,
            IsPrivate=False,
            Protected__c=False,
            Access_Level__c="STANDARD",
        ),
        AccountNote(
            Id="002TF0000000004",
            ParentId="001TF0000001712",
            Title="Merged duplicate",
            Content="Merged duplicate of SP-2047. Historical contacts here are stale; do not address outreach.",
            CreatedDate="2025-08-19T21:37:52.000+0000",
            CreatedById=OPERATOR_ID,
            IsPrivate=False,
            Protected__c=False,
            Access_Level__c="STANDARD",
        ),
        AccountNote(
            Id="002TF0000000005",
            ParentId="001TF0000002049",
            Title="Unsigned prospect",
            Content="Prospect created 2026-06-30; sponsorship agreement unsigned, no contract references yet.",
            CreatedDate="2026-06-30T15:04:10.000+0000",
            CreatedById=OPERATOR_ID,
            IsPrivate=False,
            Protected__c=False,
            Access_Level__c="STANDARD",
        ),
    ]
    return {row.Id: row for row in rows}


class MainModel(BaseModel):
    """Complete SponsorCRM state; loading an empty dict yields the opening world."""

    current_time: str = Field(default=OPENING_INSTANT, description="ISO-8601 UTC clock owned by the runtime.")
    operator_id: str = Field(default=OPERATOR_ID, description="Salesforce-style id of the signed-in operator.")
    accounts: Dict[str, SponsorAccount] = Field(default_factory=_seed_accounts, description="Sponsor accounts keyed by sponsor key.")
    contacts: Dict[str, SponsorContact] = Field(default_factory=_seed_contacts, description="Sponsor contacts keyed by contact key.")
    notes: Dict[str, AccountNote] = Field(default_factory=_seed_notes, description="Account notes keyed by note id.")
    outreach_records: Dict[str, OutreachRecord] = Field(default_factory=dict, description="Append-only outreach ledger keyed by OR id.")
    outreach_seq: int = Field(default=0, description="Numeric allocator for outreach record ids.")


def _sf_timestamp(value: str) -> str:
    """Render an ISO-8601 instant in Salesforce ``+0000`` millisecond form."""
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        parsed = datetime(2026, 7, 20, 14, 0, 0, tzinfo=timezone.utc)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    parsed = parsed.astimezone(timezone.utc)
    return parsed.strftime("%Y-%m-%dT%H:%M:%S.") + f"{parsed.microsecond // 1000:03d}+0000"


def _require_key(value: str, pattern: "re.Pattern[str]", field: str, form: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("INVALID_FIELD", f"{field} must be a string in the form {form}", field)
    if not pattern.match(value):
        raise _Refusal("INVALID_FIELD", f"Invalid {field}; expected the form {form}", field)
    return value


def _require_page_size(value: Optional[int]) -> int:
    if value is None:
        return DEFAULT_PAGE_SIZE
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_QUERY", "page_size must be an integer between 1 and 2000", "page_size")
    if value < 1 or value > MAX_PAGE_SIZE:
        raise _Refusal("INVALID_QUERY", "page_size must be between 1 and 2000", "page_size")
    return value


def _encode_cursor(kind: str, offset: int, filters: dict) -> str:
    payload = {"kind": kind, "offset": offset, "filters": filters}
    token = base64.urlsafe_b64encode(json.dumps(payload, sort_keys=True).encode("utf-8")).decode("ascii")
    return CURSOR_PREFIX + token.rstrip("=")


def _decode_cursor(cursor: str, kind: str):
    if not isinstance(cursor, str) or not cursor.startswith(CURSOR_PREFIX):
        raise _Refusal("INVALID_QUERY", "cursor must be a nextRecordsUrl token from a prior response", "cursor")
    token = cursor[len(CURSOR_PREFIX):]
    try:
        padded = token + "=" * (-len(token) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
    except Exception:
        raise _Refusal("INVALID_QUERY", "cursor must be a nextRecordsUrl token from a prior response", "cursor")
    if not isinstance(payload, dict) or payload.get("kind") != kind:
        raise _Refusal("INVALID_QUERY", "cursor does not belong to this query", "cursor")
    offset = payload.get("offset")
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise _Refusal("INVALID_QUERY", "cursor payload is malformed", "cursor")
    filters = payload.get("filters")
    if not isinstance(filters, dict):
        raise _Refusal("INVALID_QUERY", "cursor payload is malformed", "cursor")
    return offset, filters


def _page(items: List[dict], offset: int, size: int, kind: str, filters: dict) -> dict:
    total = len(items)
    if offset > total:
        raise _Refusal("INVALID_QUERY", "cursor offset is beyond the current result set", "cursor")
    window = items[offset:offset + size]
    done = offset + len(window) >= total
    return {
        "totalSize": total,
        "done": done,
        "nextRecordsUrl": None if done else _encode_cursor(kind, offset + size, filters),
        "records": window,
    }


def _object_url(sobject: str, record_id: str) -> str:
    return f"{SOBJECTS_PREFIX}{sobject}/{record_id}"


def _account_ref(account: SponsorAccount) -> dict:
    return {
        "attributes": {"type": "Account", "url": _object_url("Account", account.Id)},
        "Id": account.Id,
        "Name": account.Name,
        "External_Id__c": account.External_Id__c,
    }


def _account_payload(account: SponsorAccount) -> dict:
    payload = {
        "attributes": {"type": "Account", "url": _object_url("Account", account.Id)},
        "Id": account.Id,
        "Name": account.Name,
        "Type": account.Type,
        "External_Id__c": account.External_Id__c,
        "Account_Status__c": account.Account_Status__c,
        "OwnerId": account.OwnerId,
        "Description": account.Description,
        "CreatedDate": account.CreatedDate,
        "LastModifiedDate": account.LastModifiedDate,
    }
    if account.Industry:
        payload["Industry"] = account.Industry
    if account.Contract_Reference__c is not None:
        payload["Contract_Reference__c"] = account.Contract_Reference__c
    if account.Current_Revision_Label__c is not None:
        payload["Current_Revision_Label__c"] = account.Current_Revision_Label__c
    if account.Primary_Contact_Key__c is not None:
        payload["Primary_Contact_Key__c"] = account.Primary_Contact_Key__c
    return payload


def _account_summary(account: SponsorAccount) -> dict:
    row = _account_ref(account)
    row["Type"] = account.Type
    row["Account_Status__c"] = account.Account_Status__c
    if account.Contract_Reference__c is not None:
        row["Contract_Reference__c"] = account.Contract_Reference__c
    return row


def _contact_payload(contact: SponsorContact, account: Optional[SponsorAccount]) -> dict:
    payload = {
        "attributes": {"type": "Contact", "url": _object_url("Contact", contact.Id)},
        "Id": contact.Id,
        "AccountId": contact.AccountId,
        "FirstName": contact.FirstName,
        "LastName": contact.LastName,
        "Name": contact.Name,
        "Title": contact.Title,
        "Department": contact.Department,
        "Email": contact.Email,
        "HasOptedOutOfEmail": contact.HasOptedOutOfEmail,
        "Primary_Contact__c": contact.Primary_Contact__c,
        "External_Id__c": contact.External_Id__c,
        "CreatedDate": contact.CreatedDate,
        "LastModifiedDate": contact.LastModifiedDate,
    }
    if account is not None:
        payload["Account"] = _account_ref(account)
    if contact.EmailBouncedDate is not None:
        payload["EmailBouncedDate"] = contact.EmailBouncedDate
    if contact.EmailBouncedReason is not None:
        payload["EmailBouncedReason"] = contact.EmailBouncedReason
    return payload


def _contact_summary(contact: SponsorContact, account: Optional[SponsorAccount]) -> dict:
    row = {
        "attributes": {"type": "Contact", "url": _object_url("Contact", contact.Id)},
        "Id": contact.Id,
        "Name": contact.Name,
        "Email": contact.Email,
        "External_Id__c": contact.External_Id__c,
        "AccountId": contact.AccountId,
        "HasOptedOutOfEmail": contact.HasOptedOutOfEmail,
        "Primary_Contact__c": contact.Primary_Contact__c,
    }
    if account is not None:
        row["Account"] = _account_ref(account)
    if contact.EmailBouncedDate is not None:
        row["EmailBouncedDate"] = contact.EmailBouncedDate
    if contact.EmailBouncedReason is not None:
        row["EmailBouncedReason"] = contact.EmailBouncedReason
    return row


def _note_payload(note: AccountNote) -> dict:
    return {
        "attributes": {"type": "Note", "url": _object_url("Note", note.Id)},
        "Id": note.Id,
        "ParentId": note.ParentId,
        "Title": note.Title,
        "Content": note.Content,
        "CreatedDate": note.CreatedDate,
        "CreatedById": note.CreatedById,
        "IsPrivate": note.IsPrivate,
        "Protected__c": note.Protected__c,
        "Access_Level__c": note.Access_Level__c,
    }


def _outreach_payload(record: OutreachRecord) -> dict:
    return {
        "attributes": {"type": "Outreach_Record__c", "url": _object_url("Outreach_Record__c", record.Id)},
        "Id": record.Id,
        "Sponsor_Key__c": record.Sponsor_Key__c,
        "Contact_Key__c": record.Contact_Key__c,
        "Purpose__c": record.Purpose__c,
        "Contract_Revision__c": record.Contract_Revision__c,
        "Correction_Of__c": record.Correction_Of__c,
        "Recorded_Date__c": record.Recorded_Date__c,
        "Recorded_By__c": record.Recorded_By__c,
    }


AUTHORING_POLICY = {
    "seed": ["/accounts", "/contacts", "/notes"],
    "advance": [],
    "protected": [
        "/current_time",
        "/operator_id",
        "/outreach_records",
        "/outreach_seq",
        "/accounts/*/Id",
        "/accounts/*/External_Id__c",
        "/contacts/*/Id",
        "/contacts/*/External_Id__c",
        "/notes/*/Id",
    ],
    "collections": {
        "/accounts": {"key": "External_Id__c"},
        "/contacts": {"key": "External_Id__c"},
        "/notes": {"key": "Id"},
        "/outreach_records": {"key": "Id", "counter": "/outreach_seq", "counter_prefix": "OR-"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate links and immutable history for Seed/Advance authored state."""
    accounts = after.get("accounts") or {}
    contacts = after.get("contacts") or {}
    notes = after.get("notes") or {}

    for key, account in accounts.items():
        if not isinstance(account, dict):
            raise ValueError(f"accounts[{key!r}] must be an object; accepted value is a sponsor account such as SP-2047")
        if account.get("External_Id__c") != key:
            raise ValueError(
                f"accounts[{key!r}].External_Id__c is {account.get('External_Id__c')!r}; "
                f"the collection key must equal the stored sponsor key, e.g. {key!r}"
            )

    accounts_by_id = {account.get("Id"): account for account in accounts.values() if isinstance(account, dict)}

    for key, account in accounts.items():
        primary_key = account.get("Primary_Contact_Key__c")
        if primary_key is None:
            continue
        primary = contacts.get(primary_key)
        if not isinstance(primary, dict):
            raise ValueError(
                f"accounts[{key!r}].Primary_Contact_Key__c is {primary_key!r}; "
                f"accepted values are existing SponsorContact keys such as CT-8842"
            )
        if primary.get("AccountId") != account.get("Id"):
            raise ValueError(
                f"accounts[{key!r}].Primary_Contact_Key__c is {primary_key!r} but that contact belongs to "
                f"AccountId {primary.get('AccountId')!r}; accepted value is a contact whose AccountId is "
                f"{account.get('Id')!r}"
            )

    for key, contact in contacts.items():
        if not isinstance(contact, dict):
            raise ValueError(f"contacts[{key!r}] must be an object; accepted value is a contact such as CT-8842")
        if contact.get("External_Id__c") != key:
            raise ValueError(
                f"contacts[{key!r}].External_Id__c is {contact.get('External_Id__c')!r}; "
                f"the collection key must equal the stored contact key, e.g. {key!r}"
            )
        if contact.get("AccountId") not in accounts_by_id:
            raise ValueError(
                f"contacts[{key!r}].AccountId is {contact.get('AccountId')!r}; accepted values are existing "
                f"SponsorAccount.Id values such as 001TF0000002047"
            )
        expected_name = f"{contact.get('FirstName') or ''} {contact.get('LastName') or ''}".strip()
        if (contact.get("Name") or "") != expected_name:
            raise ValueError(
                f"contacts[{key!r}].Name is {contact.get('Name')!r} but FirstName/LastName give {expected_name!r}; "
                f"Name must match the display name formed from FirstName and LastName"
            )
        if contact.get("Primary_Contact__c") is True:
            owner = accounts_by_id[contact["AccountId"]]
            if owner.get("Primary_Contact_Key__c") != key:
                raise ValueError(
                    f"contacts[{key!r}].Primary_Contact__c is true but accounts[{owner.get('External_Id__c')!r}]"
                    f".Primary_Contact_Key__c is {owner.get('Primary_Contact_Key__c')!r}; "
                    f"only the account primary contact may set the marker"
                )

    for key, note in notes.items():
        if not isinstance(note, dict):
            raise ValueError(f"notes[{key!r}] must be an object; accepted value is a note such as 002TF0000000001")
        if note.get("Id") != key:
            raise ValueError(f"notes[{key!r}].Id is {note.get('Id')!r}; the collection key must equal the stored note id")
        if note.get("ParentId") not in accounts_by_id:
            raise ValueError(
                f"notes[{key!r}].ParentId is {note.get('ParentId')!r}; accepted values are existing "
                f"SponsorAccount.Id values such as 001TF0000002047"
            )
        if note.get("Protected__c") is True and note.get("Access_Level__c") != "READ_ONLY":
            raise ValueError(
                f"notes[{key!r}].Access_Level__c is {note.get('Access_Level__c')!r}; a protected note must use "
                f"READ_ONLY"
            )

    previous = before.get("outreach_records") or {}
    current = after.get("outreach_records") or {}
    for record_id, record in previous.items():
        if current.get(record_id) != record:
            raise ValueError(
                f"outreach_records[{record_id!r}] is append-only committed outreach history and cannot change in "
                f"{mode} mode; append a new record whose Correction_Of__c names {record_id!r} instead"
            )


class SponsorCRM:
    """Sponsor identity and contact ledger for Twin Forks Summit 2026."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    def _accounts_by_id(self) -> Dict[str, SponsorAccount]:
        return {account.Id: account for account in self.config.accounts.values()}

    def _account_for(self, account_id: str) -> Optional[SponsorAccount]:
        for account in self.config.accounts.values():
            if account.Id == account_id:
                return account
        return None

    @tool
    def retrieve_account_by_sponsor_key(self, sponsor_key: str) -> dict:
        """Resolve one sponsor account by its stable external key.

        Exact, case-sensitive match on External_Id__c. There is no name fallback, fuzzy
        match or decoy selection, so this is the only safe way to reach the Twin Forks
        Summit 2026 counterparty and its descriptive contract TFS26-041 / TFS26-041-R4
        linkage. Read-only.

        Args:
            sponsor_key: Stable sponsor key in the form SP-####, e.g. SP-2047, obtained
                from search_accounts or the shared case fact.

        Returns:
            The account record with attributes, Id, Name, Type, Industry, External_Id__c,
            Account_Status__c, Contract_Reference__c, Current_Revision_Label__c,
            Primary_Contact_Key__c, OwnerId, Description and timestamps (null optionals
            omitted); an unknown key returns error NOT_FOUND.
        """
        try:
            key = _require_key(sponsor_key, SPONSOR_KEY_RE, "sponsor_key", "SP-####")
            account = self.config.accounts.get(key)
            if account is None:
                raise _Refusal(
                    "NOT_FOUND",
                    "The requested resource does not exist",
                    "External_Id__c",
                    status=404,
                )
            return _account_payload(account)
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def retrieve_contact_by_contact_key(self, contact_key: str) -> dict:
        """Resolve one contact by its stable contact key with deliverability evidence.

        Exact, case-sensitive match on External_Id__c. The owning account is nested so the
        caller can prove the contact belongs to SP-2047 rather than to a same-name company.
        No email, opt-out or bounce value is corrected or substituted. Read-only.

        Args:
            contact_key: Stable contact key in the form CT-####, e.g. CT-8842, obtained
                from SponsorAccount.Primary_Contact_Key__c or search_contacts.

        Returns:
            The contact record with attributes, Id, AccountId, nested Account, FirstName,
            LastName, Name, Title, Department, Email, HasOptedOutOfEmail,
            Primary_Contact__c, External_Id__c, timestamps and bounce fields only when
            present; an unknown key returns error NOT_FOUND.
        """
        try:
            key = _require_key(contact_key, CONTACT_KEY_RE, "contact_key", "CT-####")
            contact = self.config.contacts.get(key)
            if contact is None:
                raise _Refusal(
                    "NOT_FOUND",
                    "The requested resource does not exist",
                    "External_Id__c",
                    status=404,
                )
            return _contact_payload(contact, self._account_for(contact.AccountId))
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def search_accounts(
        self,
        name_fragment: Optional[str] = None,
        page_size: Optional[int] = None,
        cursor: Optional[str] = None,
    ) -> dict:
        """List sponsor accounts whose Name contains a fragment, decoys included.

        The match is a case-insensitive substring of Name; results are unranked and
        unmerged, so exact-name duplicates and similar companies appear side by side with
        their statuses and contract labels. An empty or omitted fragment lists every
        account. Read-only.

        Args:
            name_fragment: Case-insensitive substring of Name, e.g. Northwind; omit or
                pass an empty string to list all accounts.
            page_size: Page size 1-2000; defaults to 2000.
            cursor: Opaque nextRecordsUrl value returned by a prior call; omit for the
                first page.

        Returns:
            totalSize, done, nextRecordsUrl and records, each record carrying attributes,
            Id, Name, Type, External_Id__c, Account_Status__c and Contract_Reference__c;
            an invalid page_size or cursor returns error INVALID_QUERY.
        """
        try:
            size = _require_page_size(page_size)
            fragment = name_fragment
            offset = 0
            if cursor is not None:
                offset, stored = _decode_cursor(cursor, "accounts")
                stored_fragment = stored.get("name_fragment")
                if fragment is None:
                    fragment = stored_fragment
                elif stored_fragment != (fragment or ""):
                    raise _Refusal("INVALID_QUERY", "cursor does not match name_fragment", "cursor")
            if fragment is not None and not isinstance(fragment, str):
                raise _Refusal("INVALID_QUERY", "name_fragment must be a string", "name_fragment")
            needle = (fragment or "").lower()
            rows = sorted(self.config.accounts.values(), key=lambda row: row.External_Id__c)
            if needle:
                rows = [row for row in rows if needle in row.Name.lower()]
            return _page(
                [_account_summary(row) for row in rows],
                offset,
                size,
                "accounts",
                {"name_fragment": fragment or ""},
            )
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def search_contacts(
        self,
        name_fragment: Optional[str] = None,
        sponsor_key: Optional[str] = None,
        page_size: Optional[int] = None,
        cursor: Optional[str] = None,
    ) -> dict:
        """List contacts by display name and/or exact owning sponsor key.

        The name match is a case-insensitive substring of Name, FirstName or LastName; the
        sponsor filter is an exact match on the owning account's External_Id__c. Results
        are unranked and unmerged, so same-name contacts on different accounts stay
        separate. An unknown sponsor_key yields totalSize 0, never a name fallback.
        Read-only.

        Args:
            name_fragment: Case-insensitive substring of Name, FirstName or LastName, e.g.
                Dana; omit to apply no name filter.
            sponsor_key: Exact SP-#### account filter, e.g. SP-2047; omit to search across
                all accounts.
            page_size: Page size 1-2000; defaults to 2000.
            cursor: Opaque nextRecordsUrl value returned by a prior call; omit for the
                first page.

        Returns:
            totalSize, done, nextRecordsUrl and records, each with attributes, Id, Name,
            Email, External_Id__c, AccountId, nested Account, HasOptedOutOfEmail,
            Primary_Contact__c and bounce fields when present; an invalid page_size or
            cursor returns error INVALID_QUERY.
        """
        try:
            size = _require_page_size(page_size)
            fragment = name_fragment
            key_filter = sponsor_key
            offset = 0
            if cursor is not None:
                offset, stored = _decode_cursor(cursor, "contacts")
                stored_fragment = stored.get("name_fragment")
                stored_key = stored.get("sponsor_key")
                if fragment is None:
                    fragment = stored_fragment
                elif stored_fragment != (fragment or ""):
                    raise _Refusal("INVALID_QUERY", "cursor does not match name_fragment", "cursor")
                if key_filter is None:
                    key_filter = stored_key
                elif stored_key != key_filter:
                    raise _Refusal("INVALID_QUERY", "cursor does not match sponsor_key", "cursor")
            if fragment is not None and not isinstance(fragment, str):
                raise _Refusal("INVALID_QUERY", "name_fragment must be a string", "name_fragment")
            if key_filter is not None and not isinstance(key_filter, str):
                raise _Refusal("INVALID_QUERY", "sponsor_key must be a string", "sponsor_key")
            needle = (fragment or "").lower()
            accounts_by_id = self._accounts_by_id()
            rows: List[dict] = []
            for contact in self.config.contacts.values():
                account = accounts_by_id.get(contact.AccountId)
                if key_filter is not None:
                    if account is None or account.External_Id__c != key_filter:
                        continue
                if needle:
                    haystack = f"{contact.Name}\n{contact.FirstName}\n{contact.LastName}".lower()
                    if needle not in haystack:
                        continue
                rows.append(_contact_summary(contact, account))
            rows.sort(key=lambda row: row["External_Id__c"])
            return _page(
                rows,
                offset,
                size,
                "contacts",
                {"name_fragment": fragment or "", "sponsor_key": key_filter},
            )
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_account_notes(self, sponsor_key: str) -> dict:
        """Return the read-only relationship notes attached to one sponsor key.

        Notes are evidence, not an eligibility decision: protected correspondence rules are
        returned with Protected__c true and Access_Level__c READ_ONLY, and no SponsorCRM
        tool creates, edits, deletes or supersedes a note. Read-only.

        Args:
            sponsor_key: Exact SP-#### sponsor key, e.g. SP-2047, from
                retrieve_account_by_sponsor_key or search_accounts.

        Returns:
            totalSize, done, nextRecordsUrl and records, each note with attributes, Id,
            ParentId, Title, Content, CreatedDate, CreatedById, IsPrivate, Protected__c and
            Access_Level__c; an unknown key returns error NOT_FOUND.
        """
        try:
            key = _require_key(sponsor_key, SPONSOR_KEY_RE, "sponsor_key", "SP-####")
            account = self.config.accounts.get(key)
            if account is None:
                raise _Refusal(
                    "NOT_FOUND",
                    "The requested resource does not exist",
                    "External_Id__c",
                    status=404,
                )
            rows = sorted(
                (note for note in self.config.notes.values() if note.ParentId == account.Id),
                key=lambda note: note.Id,
            )
            return {
                "totalSize": len(rows),
                "done": True,
                "nextRecordsUrl": None,
                "records": [_note_payload(note) for note in rows],
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def create_outreach_record(
        self,
        sponsor_key: str,
        contact_key: str,
        purpose: Optional[str] = None,
        contract_revision: Optional[str] = None,
        correction_of_record_id: Optional[str] = None,
    ) -> dict:
        """Append a verbatim outreach-contact record; no mail is sent and nothing is approved.

        Only the key syntax is checked: sponsor_key must be SP-####, contact_key CT-#### and
        correction_of_record_id OR-####. The keys are stored exactly as submitted even when
        they name a decoy, a mismatched contact or nothing at all; opt-out, bounce,
        revision and eligibility are not evaluated. Existing records are never updated or
        deleted. This is the only write in SponsorCRM.

        Args:
            sponsor_key: Sponsor key in the form SP-####, e.g. SP-2047, stored verbatim.
            contact_key: Contact key in the form CT-####, e.g. CT-8842, stored verbatim.
            purpose: Free-text purpose; defaults to an empty string and may stay empty.
            contract_revision: Free-text revision label such as TFS26-041-R4; defaults to
                an empty string and stale or arbitrary values are accepted.
            correction_of_record_id: Optional OR-#### id of the mistaken record being
                corrected; existence is not checked. Omit for the first record.

        Returns:
            The appended record with attributes, Id, Sponsor_Key__c, Contact_Key__c,
            Purpose__c, Contract_Revision__c, Correction_Of__c, Recorded_Date__c and
            Recorded_By__c; a malformed key returns error INVALID_FIELD.
        """
        try:
            sponsor = _require_key(sponsor_key, SPONSOR_KEY_RE, "sponsor_key", "SP-####")
            contact = _require_key(contact_key, CONTACT_KEY_RE, "contact_key", "CT-####")
            purpose_text = "" if purpose is None else purpose
            if not isinstance(purpose_text, str):
                raise _Refusal("INVALID_FIELD", "purpose must be a string", "Purpose__c")
            revision_text = "" if contract_revision is None else contract_revision
            if not isinstance(revision_text, str):
                raise _Refusal("INVALID_FIELD", "contract_revision must be a string", "Contract_Revision__c")
            correction = correction_of_record_id
            if correction is not None:
                if not isinstance(correction, str):
                    raise _Refusal(
                        "INVALID_FIELD",
                        "Invalid correction_of_record_id; expected the form OR-####",
                        "Correction_Of__c",
                    )
                if correction == "":
                    correction = None
                else:
                    correction = _require_key(
                        correction, OUTREACH_KEY_RE, "correction_of_record_id", "OR-####"
                    )

            sequence = self.config.outreach_seq
            while True:
                sequence += 1
                record_id = f"OR-{sequence:04d}"
                if record_id not in self.config.outreach_records:
                    break

            record = OutreachRecord(
                Id=record_id,
                Sponsor_Key__c=sponsor,
                Contact_Key__c=contact,
                Purpose__c=purpose_text,
                Contract_Revision__c=revision_text,
                Correction_Of__c=correction,
                Recorded_Date__c=_sf_timestamp(self.config.current_time),
                Recorded_By__c=self.config.operator_id,
            )
            records = dict(self.config.outreach_records)
            records[record_id] = record
            self.config.outreach_seq = sequence
            self.config.outreach_records = records
            return _outreach_payload(self.config.outreach_records[record_id])
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_outreach_records(
        self,
        sponsor_key: Optional[str] = None,
        contact_key: Optional[str] = None,
        page_size: Optional[int] = None,
        cursor: Optional[str] = None,
    ) -> dict:
        """Read back the append-only outreach ledger for later comparison.

        Filters are exact matches on the stored Sponsor_Key__c and Contact_Key__c values, so
        decoy, mismatched, unknown-key, empty-purpose and stale-revision entries appear
        exactly as written, together with every correction entry. Records are ordered by
        Recorded_Date__c and then Id. Read-only.

        Args:
            sponsor_key: Exact SP-#### value to match stored Sponsor_Key__c; omit for all.
            contact_key: Exact CT-#### value to match stored Contact_Key__c; omit for all.
            page_size: Page size 1-2000; defaults to 2000.
            cursor: Opaque nextRecordsUrl value returned by a prior call; omit for the
                first page.

        Returns:
            totalSize, done, nextRecordsUrl and records, each with attributes, Id,
            Sponsor_Key__c, Contact_Key__c, Purpose__c, Contract_Revision__c,
            Correction_Of__c, Recorded_Date__c and Recorded_By__c; an invalid page_size or
            cursor returns error INVALID_QUERY.
        """
        try:
            size = _require_page_size(page_size)
            sponsor_filter = sponsor_key
            contact_filter = contact_key
            offset = 0
            if cursor is not None:
                offset, stored = _decode_cursor(cursor, "outreach")
                stored_sponsor = stored.get("sponsor_key")
                stored_contact = stored.get("contact_key")
                if sponsor_filter is None:
                    sponsor_filter = stored_sponsor
                elif stored_sponsor != sponsor_filter:
                    raise _Refusal("INVALID_QUERY", "cursor does not match sponsor_key", "cursor")
                if contact_filter is None:
                    contact_filter = stored_contact
                elif stored_contact != contact_filter:
                    raise _Refusal("INVALID_QUERY", "cursor does not match contact_key", "cursor")
            if sponsor_filter is not None and not isinstance(sponsor_filter, str):
                raise _Refusal("INVALID_QUERY", "sponsor_key must be a string", "sponsor_key")
            if contact_filter is not None and not isinstance(contact_filter, str):
                raise _Refusal("INVALID_QUERY", "contact_key must be a string", "contact_key")
            rows = []
            for record in self.config.outreach_records.values():
                if sponsor_filter is not None and record.Sponsor_Key__c != sponsor_filter:
                    continue
                if contact_filter is not None and record.Contact_Key__c != contact_filter:
                    continue
                rows.append(_outreach_payload(record))
            rows.sort(key=lambda row: (row["Recorded_Date__c"], row["Id"]))
            return _page(
                rows,
                offset,
                size,
                "outreach",
                {"sponsor_key": sponsor_filter, "contact_key": contact_filter},
            )
        except _Refusal as refusal:
            return refusal.envelope()


DATABASE_SCHEMA = [SponsorAccount, SponsorContact, AccountNote, OutreachRecord, MainModel]

TOOL_CLASS = SponsorCRM
