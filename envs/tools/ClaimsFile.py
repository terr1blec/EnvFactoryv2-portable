"""ClaimsFile — claims-administration workspace.

Claims are the parent container; documents and notes are always attached to a
claim. The environment exposes 22 tools for intake, document filing, notes,
tagging, search, and bulk operations, all implemented deterministically.
"""

from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------

class PersonRef(BaseModel):
    """A lightweight reference to a user or party."""
    id: str = Field(default="", description="Resource id of the person or party")
    display_name: str = Field(default="", description="Display name")


class LossLocation(BaseModel):
    """Loss address for a claim."""
    address_line1: str = Field(default="", description="Street address line 1")
    address_line2: Optional[str] = Field(default=None, description="Street address line 2")
    city: str = Field(default="", description="City")
    state: str = Field(default="", description="State or province code")
    postal_code: str = Field(default="", description="Postal code")
    country: str = Field(default="", description="Country code, e.g. US")


class MoneyAmount(BaseModel):
    """A monetary amount with a currency code."""
    currency: str = Field(default="usd", description="Currency code, e.g. usd or cad")
    amount: float = Field(default=0.0, ge=0, description="Monetary amount (non-negative)")


class RelatedParty(BaseModel):
    """A party related to a claim (insured, claimant, additional insured, company)."""
    entity_type: str = Field(default="", description="Party type: insured, claimant, addinsured, or company")
    name: str = Field(default="", description="Party name")
    role_types: List[str] = Field(default=[], description="Role codes for the party")
    phone_number: Optional[str] = Field(default=None, description="Optional phone number")
    email: Optional[str] = Field(default=None, description="Optional email address")


class RelatedToRef(BaseModel):
    """Reference to a child object a note relates to."""
    id: str = Field(default="", description="Child object resource id")
    type: str = Field(default="", description="Child object type")


class Claim(BaseModel):
    """A claim: the parent container for documents and notes."""
    id: str = Field(default="", description="Resource id, e.g. cc:33")
    claim_number: str = Field(default="", description="Unique claim number; draft starts 999, open starts 000")
    status: str = Field(default="open", description="Lifecycle code: draft, open, closed, reopened")
    title: str = Field(default="", description="Claim title")
    loss_type: str = Field(default="other", description="LossType code, e.g. auto, property, liability")
    loss_date: str = Field(default="", description="Date of loss in YYYY-MM-DD format")
    loss_description: str = Field(default="", description="Free-text loss description")
    reported_date: str = Field(default="", description="Server-set ISO timestamp for when the claim was reported")
    policy_number: Optional[str] = Field(default=None, description="Policy the claim is filed against")
    claim_type: Optional[str] = Field(default=None, description="ClaimType category code")
    insured: Optional[PersonRef] = Field(default=None, description="Named insured")
    assigned_adjuster: Optional[PersonRef] = Field(default=None, description="Assigned adjuster; null while draft")
    assigned_group: Optional[str] = Field(default=None, description="Group the claim routes to")
    loss_location: LossLocation = Field(default_factory=LossLocation, description="Loss address")
    loss_amount: MoneyAmount = Field(default_factory=MoneyAmount, description="Estimated loss amount")
    total_incurred: float = Field(default=0.0, ge=0, description="Total incurred amount")
    total_paid: float = Field(default=0.0, ge=0, description="Total paid amount")
    flagged: bool = Field(default=False, description="Adjuster flag")
    tags: List[str] = Field(default=[], description="ClaimTag names applied to the claim")
    created_date: str = Field(default="", description="Server-set ISO creation timestamp")
    closed_date: Optional[str] = Field(default=None, description="Date the claim was closed")
    closed_outcome: Optional[str] = Field(default=None, description="ClaimClosedOutcomeType code")
    reopen_reason: Optional[str] = Field(default=None, description="ClaimReopenedReason code")
    reopen_note: Optional[str] = Field(default=None, description="Free-text reopen note")
    exposures: List[str] = Field(default=[], description="Always empty; exposures are out of scope")
    related_parties: List[RelatedParty] = Field(default=[], description="Parties from intake; used for search")
    claimants: List[str] = Field(default=[], description="Claimant display names")


class Document(BaseModel):
    """A file in the claim file attached to exactly one claim."""
    id: str = Field(default="", description="Resource id, e.g. doc:11-31")
    claim_id: str = Field(default="", description="Parent claim resource id")
    name: str = Field(default="", description="Document name")
    type: str = Field(default="", description="DocumentType typecode")
    status: str = Field(default="draft", description="DocumentStatusType code: draft or final")
    author: Optional[str] = Field(default=None, description="Optional metadata author")
    mime_type: Optional[str] = Field(default=None, description="MIME type of uploaded content")
    content: Optional[str] = Field(default=None, description="Stored file bytes")
    doc_uid: Optional[str] = Field(default=None, description="DMS identifier; mutually exclusive with pending_doc_uid/content")
    pending_doc_uid: Optional[str] = Field(default=None, description="Pending-storage identifier")
    dms: bool = Field(default=False, description="Whether the document is managed by a DMS")
    visibility: str = Field(default="public", description="public or private")
    uploaded_date: str = Field(default="", description="Server-set upload timestamp")
    uploaded_by: Optional[PersonRef] = Field(default=None, description="Uploader user")
    size_bytes: Optional[int] = Field(default=None, description="File size when content is stored")


class Note(BaseModel):
    """A free-form file note on a claim."""
    id: str = Field(default="", description="Resource id, e.g. cc:101")
    claim_id: str = Field(default="", description="Parent claim resource id")
    body: str = Field(default="", description="Note text; the only required field")
    subject: Optional[str] = Field(default=None, description="Optional note subject")
    topic: str = Field(default="general", description="NoteTopicType code")
    confidential: bool = Field(default=False, description="Whether the note is confidential")
    security_type: Optional[str] = Field(default=None, description="NoteSecurityType code")
    related_to: Optional[RelatedToRef] = Field(default=None, description="Optional child object reference")
    tags: List[str] = Field(default=[], description="Internal hidden ClaimTag names")
    author: Optional[PersonRef] = Field(default=None, description="Creating user")
    created_time: str = Field(default="", description="Server-set ISO creation timestamp")
    updated_time: str = Field(default="", description="Server-set ISO last-update timestamp")


class Tag(BaseModel):
    """A workspace-level label vocabulary entry."""
    name: str = Field(default="", description="Unique lowercase tag code")
    scope: str = Field(default="all", description="claim, note, or all")
    description: str = Field(default="", description="Display text for the tag")
    usage_count: int = Field(default=0, ge=0, description="Computed count of claims/notes carrying the tag")


class User(BaseModel):
    """Lightweight adjuster identity."""
    id: str = Field(default="", description="User resource id")
    display_name: str = Field(default="", description="Display name")
    group: Optional[str] = Field(default=None, description="Workspace group")


class Policy(BaseModel):
    """A seeded policy used for FNOL validation."""
    policy_number: str = Field(default="", description="Policy number")
    insured_name: str = Field(default="", description="Named insured on the policy")
    loss_type: str = Field(default="other", description="Line of business loss type")
    state: str = Field(default="", description="Policy state")
    country: str = Field(default="US", description="Policy country")


class Typecode(BaseModel):
    """A single reference-data typecode."""
    code: str = Field(default="", description="Typecode value")
    name: str = Field(default="", description="Display name")
    description: str = Field(default="", description="Description")
    priority: int = Field(default=-1, description="Display priority")
    sort_order: int = Field(default=0, description="Sort order")
    retired: bool = Field(default=False, description="Whether the typecode is retired")


class Typelist(BaseModel):
    """A named reference-data typelist."""
    name: str = Field(default="", description="Typelist name")
    codes: Dict[str, Typecode] = Field(default={}, description="Typecodes keyed by code")


# ---------------------------------------------------------------------------
# Seed data builders
# ---------------------------------------------------------------------------

_ALLOWED_MIME = [
    "image/jpeg",
    "image/png",
    "image/heic",
    "application/pdf",
    "application/msword",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "text/plain",
]


def _default_users() -> Dict[str, User]:
    return {
        "demo_sample:1": User(id="demo_sample:1", display_name="Andy Applegate", group="Auto1 - TeamA"),
        "demo_sample:2": User(id="demo_sample:2", display_name="Maria Chen", group="Auto1 - TeamA"),
        "demo_sample:3": User(id="demo_sample:3", display_name="David Ortiz", group="Property TeamB"),
        "demo_sample:4": User(id="demo_sample:4", display_name="Priya Nair", group="Property TeamB"),
        "demo_sample:5": User(id="demo_sample:5", display_name="Sam Whitfield", group="SIU"),
        "demo_sample:6": User(id="demo_sample:6", display_name="Janet Kim", group="FNOL Intake"),
    }


def _default_tags() -> Dict[str, Tag]:
    return {
        "investigation": Tag(name="investigation", scope="note", description="Investigation notes"),
        "coverage": Tag(name="coverage", scope="note", description="Coverage analysis notes"),
        "settlement": Tag(name="settlement", scope="note", description="Settlement discussions"),
        "follow_up": Tag(name="follow_up", scope="all", description="Needs follow-up"),
        "payment": Tag(name="payment", scope="all", description="Payment-related"),
        "subrogation": Tag(name="subrogation", scope="all", description="Recovery/subrogation"),
        "litigation": Tag(name="litigation", scope="all", description="In litigation"),
        "medical": Tag(name="medical", scope="all", description="Medical/injury"),
        "fraud_review": Tag(name="fraud_review", scope="all", description="SIU/fraud review"),
        "salvage": Tag(name="salvage", scope="all", description="Salvage recovery"),
    }


def _default_policies() -> Dict[str, Policy]:
    return {
        "4775949863-02": Policy(policy_number="4775949863-02", insured_name="Bill Kinman", loss_type="auto", state="OR", country="US"),
        "54-123456": Policy(policy_number="54-123456", insured_name="Amanda Johnson", loss_type="property", state="CA", country="US"),
        "88-765432": Policy(policy_number="88-765432", insured_name="Robert Sanchez", loss_type="auto", state="TX", country="US"),
        "123-987654": Policy(policy_number="123-987654", insured_name="Susan Miller", loss_type="liability", state="NY", country="US"),
        "P-2024-0001": Policy(policy_number="P-2024-0001", insured_name="Greenfield Properties LLC", loss_type="property", state="WA", country="US"),
        "CA-2024-0182": Policy(policy_number="CA-2024-0182", insured_name="Michelle Tremblay", loss_type="auto", state="ON", country="CA"),
    }


def _default_state_country() -> Dict[str, str]:
    mapping = {}
    us = [
        "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL", "GA", "HI", "ID", "IL", "IN", "IA",
        "KS", "KY", "LA", "ME", "MD", "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ",
        "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI", "SC", "SD", "TN", "TX", "UT", "VT",
        "VA", "WA", "WV", "WI", "WY", "DC",
    ]
    ca = ["ON", "QC", "NS", "NB", "MB", "BC", "PE", "SK", "AB", "NL", "NT", "YT", "NU"]
    for s in us:
        mapping[s] = "US"
    for s in ca:
        mapping[s] = "CA"
    return mapping


def _default_typelists() -> Dict[str, Typelist]:
    def tl(name, items):
        codes = {}
        for i, (code, cname, desc) in enumerate(items, start=1):
            codes[code] = Typecode(code=code, name=cname, description=desc, priority=-1, sort_order=i, retired=False)
        return Typelist(name=name, codes=codes)

    return {
        "DocumentType": tl("DocumentType", [
            ("letter_received", "Letter Received", "Letter received from a party"),
            ("letter_sent", "Letter Sent", "Letter sent to a party"),
            ("email_received", "Email Received", "Email received from a party"),
            ("email_sent", "Email Sent", "Email sent to a party"),
            ("photo", "Field Photo", "Photograph taken during the field inspection"),
            ("estimate", "Repair Estimate", "Repair or damage estimate"),
            ("invoice", "Invoice", "Invoice for covered goods or services"),
            ("signed_form", "Signed Form", "Signed claim form or authorization"),
            ("proof_of_loss", "Proof of Loss", "Proof of loss statement"),
            ("police_report", "Police Report", "Police accident report"),
            ("medical_report", "Medical Report", "Medical evaluation or records"),
            ("memo", "Memo", "Internal memo"),
            ("notice", "Notice", "Notice related to the claim"),
            ("other", "Other", "Other document type"),
        ]),
        "DocumentStatusType": tl("DocumentStatusType", [
            ("draft", "Draft", "Document is a draft"),
            ("final", "Final", "Document is final"),
        ]),
        "NoteTopicType": tl("NoteTopicType", [
            ("first_notice_of_loss", "First notice of loss", "First notice of loss"),
            ("coverage", "Coverage", "Coverage analysis"),
            ("medical_issues", "Medical issues", "Medical issues"),
            ("litigation", "Litigation", "Litigation matters"),
            ("denial", "Denial", "Denial matters"),
            ("general", "General", "General note"),
        ]),
        "NoteSecurityType": tl("NoteSecurityType", [
            ("public", "Public", "Visible to all users"),
            ("private", "Private", "Visible to authorized users"),
            ("confidential", "Confidential", "Confidential note"),
            ("internal", "Internal", "Internal note"),
        ]),
        "ClaimStatus": tl("ClaimStatus", [
            ("draft", "Draft", "Saved but not yet in adjudication"),
            ("open", "Open", "In adjudication"),
            ("closed", "Closed", "Closed claim"),
            ("reopened", "Reopened", "Reopened claim"),
        ]),
        "ClaimClosedOutcomeType": tl("ClaimClosedOutcomeType", [
            ("completed", "Completed", "Claim completed"),
            ("duplicate", "Duplicate", "Claim was a duplicate"),
            ("settled", "Settled", "Claim settled"),
            ("withdrawn", "Withdrawn", "Claim withdrawn"),
        ]),
        "ClaimReopenedReason": tl("ClaimReopenedReason", [
            ("mistake", "Mistake", "Closed by mistake"),
            ("paymentdenied", "Payment denied", "Payment was denied"),
            ("supplemental_loss", "Supplemental loss", "Supplemental loss reported"),
            ("new_information", "New information", "New information received"),
        ]),
        "ClaimSearchNameSearchType": tl("ClaimSearchNameSearchType", [
            ("addinsured", "Additional insured", "Search additional insured names"),
            ("any", "Any", "Search any contact name"),
            ("claimant", "Claimant", "Search claimant names"),
            ("insured", "Insured", "Search insured names"),
        ]),
        "LossType": tl("LossType", [
            ("auto", "Auto", "Automobile loss"),
            ("property", "Property", "Property loss"),
            ("liability", "Liability", "General liability loss"),
            ("workers_comp", "Workers compensation", "Workers compensation loss"),
            ("marine", "Marine", "Marine loss"),
            ("other", "Other", "Other loss type"),
        ]),
        "ClaimType": tl("ClaimType", [
            ("auto_physical_damage", "Auto Physical Damage", "Auto physical damage claim"),
            ("auto_liability", "Auto Liability", "Auto liability claim"),
            ("property", "Property", "Property claim"),
            ("general_liability", "General Liability", "General liability claim"),
            ("workers_comp", "Workers Compensation", "Workers compensation claim"),
            ("other", "Other", "Other claim type"),
        ]),
        "ClaimTag": tl("ClaimTag", [
            ("investigation", "Investigation", "Investigation notes"),
            ("coverage", "Coverage", "Coverage analysis notes"),
            ("settlement", "Settlement", "Settlement discussions"),
            ("follow_up", "Follow up", "Needs follow-up"),
            ("payment", "Payment", "Payment-related"),
            ("subrogation", "Subrogation", "Recovery/subrogation"),
            ("litigation", "Litigation", "In litigation"),
            ("medical", "Medical", "Medical/injury"),
            ("fraud_review", "Fraud review", "SIU/fraud review"),
            ("salvage", "Salvage", "Salvage recovery"),
        ]),
    }


def _default_claims() -> Dict[str, Claim]:
    kinman = PersonRef(id="cc:101", display_name="Bill Kinman")
    johnson = PersonRef(id="cc:102", display_name="Amanda Johnson")
    miller = PersonRef(id="cc:103", display_name="Susan Miller")
    sanchez = PersonRef(id="cc:104", display_name="Robert Sanchez")
    greenfield = PersonRef(id="cc:105", display_name="Greenfield Properties LLC")
    tremblay = PersonRef(id="cc:106", display_name="Michelle Tremblay")
    andy = PersonRef(id="demo_sample:1", display_name="Andy Applegate")
    david = PersonRef(id="demo_sample:3", display_name="David Ortiz")
    maria = PersonRef(id="demo_sample:2", display_name="Maria Chen")

    return {
        "cc:33": Claim(
            id="cc:33", claim_number="000-12-345678", status="open",
            title="Rear-end collision - Kinman", loss_type="auto",
            loss_date="2024-03-29", loss_description="Rear-end collision at intersection",
            reported_date="2024-03-29T19:48:24.983Z", policy_number="4775949863-02",
            insured=kinman, assigned_adjuster=andy, assigned_group="Auto1 - TeamA",
            loss_location=LossLocation(address_line1="12 Main St", city="Portland", state="OR",
                                       postal_code="97201", country="US"),
            loss_amount=MoneyAmount(currency="usd", amount=2500.0),
            total_incurred=1321.30, total_paid=1034.58, flagged=False,
            tags=["coverage"], created_date="2024-03-29T13:36:33.161Z",
            related_parties=[RelatedParty(entity_type="insured", name="Bill Kinman", role_types=["insured", "claimant"])],
            claimants=["Bill Kinman"],
        ),
        "cc:34": Claim(
            id="cc:34", claim_number="000-12-345670", status="open",
            title="Water damage - Johnson", loss_type="property",
            loss_date="2024-11-02", loss_description="Burst pipe in kitchen",
            reported_date="2024-11-02T18:22:10.000Z", policy_number="54-123456",
            insured=johnson, assigned_adjuster=david, assigned_group="Property TeamB",
            loss_location=LossLocation(address_line1="88 Oak Ave", city="Sacramento", state="CA",
                                       postal_code="95814", country="US"),
            loss_amount=MoneyAmount(currency="usd", amount=8700.0),
            total_incurred=5120.00, total_paid=2100.00, flagged=True,
            tags=["follow_up"], created_date="2024-11-02T14:05:00.000Z",
            related_parties=[RelatedParty(entity_type="insured", name="Amanda Johnson", role_types=["insured", "claimant"])],
            claimants=["Amanda Johnson"],
        ),
        "cc:35": Claim(
            id="cc:35", claim_number="000-12-345671", status="closed",
            title="Slip and fall - Miller", loss_type="liability",
            loss_date="2023-08-14", loss_description="Slip and fall at retail location",
            reported_date="2023-08-14T20:10:00.000Z", policy_number="123-987654",
            insured=miller, assigned_adjuster=maria, assigned_group="Auto1 - TeamA",
            loss_location=LossLocation(address_line1="5 Liberty St", city="Albany", state="NY",
                                       postal_code="12207", country="US"),
            loss_amount=MoneyAmount(currency="usd", amount=15000.0),
            total_incurred=9400.00, total_paid=9400.00, flagged=False,
            tags=[], created_date="2023-08-14T15:00:00.000Z",
            closed_date="2024-02-20", closed_outcome="completed",
            related_parties=[RelatedParty(entity_type="insured", name="Susan Miller", role_types=["insured", "claimant"])],
            claimants=["Susan Miller"],
        ),
        "cc:36": Claim(
            id="cc:36", claim_number="000-12-345672", status="reopened",
            title="Rear-end collision - Sanchez", loss_type="auto",
            loss_date="2023-05-06", loss_description="Rear-end collision on I-35",
            reported_date="2023-05-06T17:45:00.000Z", policy_number="88-765432",
            insured=sanchez, assigned_adjuster=andy, assigned_group="Auto1 - TeamA",
            loss_location=LossLocation(address_line1="220 Congress Ave", city="Austin", state="TX",
                                       postal_code="78701", country="US"),
            loss_amount=MoneyAmount(currency="usd", amount=6200.0),
            total_incurred=2100.00, total_paid=1500.00, flagged=False,
            tags=["payment"], created_date="2023-05-06T12:00:00.000Z",
            closed_date="2024-09-30", closed_outcome="completed",
            reopen_reason="paymentdenied", reopen_note="Payment denied by carrier; reopening for review",
            related_parties=[RelatedParty(entity_type="insured", name="Robert Sanchez", role_types=["insured", "claimant"])],
            claimants=["Robert Sanchez"],
        ),
        "cc:37": Claim(
            id="cc:37", claim_number="999-12-345673", status="draft",
            title="Draft property claim - Greenfield", loss_type="property",
            loss_date="2025-03-15", loss_description="Hail damage to roof - assessment pending",
            reported_date="2025-03-15T10:00:00.000Z", policy_number="P-2024-0001",
            insured=greenfield, assigned_adjuster=None, assigned_group=None,
            loss_location=LossLocation(address_line1="400 Pine St", city="Seattle", state="WA",
                                       postal_code="98101", country="US"),
            loss_amount=MoneyAmount(currency="usd", amount=0.0),
            total_incurred=0.0, total_paid=0.0, flagged=False,
            tags=[], created_date="2025-03-15T10:00:00.000Z",
            related_parties=[RelatedParty(entity_type="insured", name="Greenfield Properties LLC", role_types=["insured"])],
            claimants=[],
        ),
        "cc:38": Claim(
            id="cc:38", claim_number="000-12-345674", status="open",
            title="Collision damage - Tremblay", loss_type="auto",
            loss_date="2025-01-22", loss_description="Collision with guardrail",
            reported_date="2025-01-22T09:30:00.000Z", policy_number="CA-2024-0182",
            insured=tremblay, assigned_adjuster=maria, assigned_group="Auto1 - TeamA",
            loss_location=LossLocation(address_line1="100 King St W", city="Toronto", state="ON",
                                       postal_code="M5H 2N2", country="CA"),
            loss_amount=MoneyAmount(currency="cad", amount=4800.0),
            total_incurred=900.0, total_paid=0.0, flagged=False,
            tags=["subrogation"], created_date="2025-01-22T09:30:00.000Z",
            related_parties=[RelatedParty(entity_type="insured", name="Michelle Tremblay", role_types=["insured", "claimant"])],
            claimants=["Michelle Tremblay"],
        ),
    }


def _default_documents() -> Dict[str, Document]:
    andy = PersonRef(id="demo_sample:1", display_name="Andy Applegate")
    david = PersonRef(id="demo_sample:3", display_name="David Ortiz")
    maria = PersonRef(id="demo_sample:2", display_name="Maria Chen")
    return {
        "doc:11-1": Document(id="doc:11-1", claim_id="cc:33", name="Property Assessment Report",
                             type="letter_received", status="draft", author="Andy Applegate",
                             mime_type="application/pdf", content="JVBERi0xLjQgMSAwIG9iag==",
                             visibility="public", uploaded_date="2025-04-01T10:00:00.000Z",
                             uploaded_by=andy, size_bytes=20480),
        "doc:11-2": Document(id="doc:11-2", claim_id="cc:33", name="IMG_2041_front.jpg",
                             type="photo", status="draft", author="Andy Applegate",
                             mime_type="image/jpeg", content="cGhvdG9fZnJvbnQ=",
                             visibility="public", uploaded_date="2025-03-30T15:00:00.000Z",
                             uploaded_by=andy, size_bytes=409600),
        "doc:11-3": Document(id="doc:11-3", claim_id="cc:33", name="Signed_Proof_of_Loss.pdf",
                             type="proof_of_loss", status="final", author="Andy Applegate",
                             mime_type="application/pdf", content="c2lnbmVkX3BvbA==",
                             visibility="private", uploaded_date="2025-04-01T11:00:00.000Z",
                             uploaded_by=andy, size_bytes=65536),
        "doc:11-4": Document(id="doc:11-4", claim_id="cc:34", name="Plumber_Invoice_8821.pdf",
                             type="invoice", status="final", author="David Ortiz",
                             mime_type="application/pdf", content="aW52b2ljZV84ODIx",
                             visibility="public", uploaded_date="2024-11-10T09:00:00.000Z",
                             uploaded_by=david, size_bytes=123456),
        "doc:11-5": Document(id="doc:11-5", claim_id="cc:34", name="Water_Damage_Estimate.pdf",
                             type="estimate", status="draft", author="David Ortiz",
                             mime_type="application/pdf", content="ZXN0aW1hdGU=",
                             visibility="public", uploaded_date="2024-11-12T10:00:00.000Z",
                             uploaded_by=david, size_bytes=98765),
        "doc:11-6": Document(id="doc:11-6", claim_id="cc:35", name="Surveillance_Report.docx",
                             type="memo", status="final", author="Maria Chen",
                             mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                             content="c3VydmVpbGxhbmNl", visibility="private",
                             uploaded_date="2023-09-01T12:00:00.000Z", uploaded_by=maria, size_bytes=30000),
        "doc:11-7": Document(id="doc:11-7", claim_id="cc:36", name="Police_Report_35.pdf",
                             type="police_report", status="final", author="Andy Applegate",
                             mime_type="application/pdf", content="cG9saWNlX3JlcG9ydA==",
                             visibility="public", uploaded_date="2023-05-10T08:00:00.000Z",
                             uploaded_by=andy, size_bytes=89012),
        "doc:11-8": Document(id="doc:11-8", claim_id="cc:38", name="Guardrail_Photo_001.jpg",
                             type="photo", status="draft", author="Maria Chen",
                             mime_type="image/jpeg", content="Z3VhcmRyYWls",
                             visibility="public", uploaded_date="2025-01-23T10:00:00.000Z",
                             uploaded_by=maria, size_bytes=512000),
    }


def _default_notes() -> Dict[str, Note]:
    andy = PersonRef(id="demo_sample:1", display_name="Andy Applegate")
    david = PersonRef(id="demo_sample:3", display_name="David Ortiz")
    return {
        "cc:50": Note(id="cc:50", claim_id="cc:33",
                      body="The insured's last name, Kinman, is pronounced 'KIN-man'.",
                      subject="Pronunciation note", topic="general", confidential=False,
                      security_type="public", tags=["coverage", "follow_up"], author=andy,
                      created_time="2025-04-01T10:00:00.000Z", updated_time="2025-04-01T10:00:00.000Z"),
        "cc:51": Note(id="cc:51", claim_id="cc:33",
                      body="Waiting on repair estimate from preferred shop.",
                      subject="Estimate follow-up", topic="coverage", confidential=False,
                      security_type="public", tags=["follow_up"], author=andy,
                      created_time="2025-04-01T11:00:00.000Z", updated_time="2025-04-01T11:00:00.000Z"),
        "cc:52": Note(id="cc:52", claim_id="cc:34",
                      body="Plumber invoice received; verify coverage before payment.",
                      subject="Invoice review", topic="coverage", confidential=False,
                      security_type="public", tags=["coverage", "follow_up"], author=david,
                      created_time="2024-11-10T09:30:00.000Z", updated_time="2024-11-10T09:30:00.000Z"),
        "cc:53": Note(id="cc:53", claim_id="cc:36",
                      body="Payment denial received; investigating subrogation options.",
                      subject="Payment denial", topic="denial", confidential=True,
                      security_type="confidential", tags=["payment", "subrogation"], author=andy,
                      created_time="2024-10-01T10:00:00.000Z", updated_time="2024-10-01T10:00:00.000Z"),
    }


class ClaimsFileState(BaseModel):
    """Top-level model holding the complete claims workspace state."""
    current_time: str = Field(default="2025-04-01T10:00:00.000Z",
                              description="Base current time as an ISO-8601 string")
    time_tick: int = Field(default=0, ge=0,
                           description="Monotonic tick used to advance current_time deterministically")
    next_claim_id: int = Field(default=39, ge=0, description="Next claim resource id number")
    next_claim_seq: int = Field(default=345679, ge=0, description="Next claim number sequence")
    next_doc_seq: int = Field(default=31, ge=0, description="Next document id number")
    next_note_id: int = Field(default=101, ge=0, description="Next note resource id number")
    next_party_id: int = Field(default=107, ge=0, description="Next party/insured resource id number")
    claims: Dict[str, Claim] = Field(default_factory=_default_claims, description="Claims keyed by resource id")
    documents: Dict[str, Document] = Field(default_factory=_default_documents, description="Documents keyed by resource id")
    notes: Dict[str, Note] = Field(default_factory=_default_notes, description="Notes keyed by resource id")
    tags: Dict[str, Tag] = Field(default_factory=_default_tags, description="ClaimTag catalog keyed by tag name")
    users: Dict[str, User] = Field(default_factory=_default_users, description="Adjuster users keyed by user id")
    policies: Dict[str, Policy] = Field(default_factory=_default_policies, description="Seeded policies keyed by policy number")
    typelists: Dict[str, Typelist] = Field(default_factory=_default_typelists,
                                           description="Reference typecode data keyed by typelist name")
    allowed_mime_types: List[str] = Field(default_factory=lambda: list(_ALLOWED_MIME),
                                          description="MIME types allowed at upload")
    state_country: Dict[str, str] = Field(default_factory=_default_state_country,
                                          description="State/province code to country code mapping")


DATABASE_SCHEMA = [
    PersonRef, LossLocation, MoneyAmount, RelatedParty, RelatedToRef,
    Claim, Document, Note, Tag, User, Policy, Typecode, Typelist,
    ClaimsFileState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class ClaimsFile:
    """Claims-administration workspace."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = ClaimsFileState(**config)

    # ---- helpers ----------------------------------------------------------

    def _error(self, status: int, error_code: str, message: Optional[str] = None,
               field: Optional[str] = None, user_message: Optional[str] = None) -> dict:
        result = {"status": status, "errorCode": error_code, "error": error_code}
        if message is not None:
            result["message"] = message
        if field is not None:
            result["field"] = field
        if user_message is not None:
            result["userMessage"] = user_message
        return result

    def _not_found(self, resource: str) -> dict:
        return self._error(
            404,
            "com.guidewire.pl.modules.rest.framework.v1.exceptions.NotFoundException",
            user_message=f"{resource} not found",
        )

    def _op_not_allowed(self) -> dict:
        return self._error(
            422,
            "com.guidewire.pl.modules.rest.framework.v1.exceptions.OperationNotCurrentlyAllowedException",
            user_message="The operation is not currently allowed for this resource",
        )

    def _timestamp(self) -> str:
        base = datetime.fromisoformat(self.config.current_time.replace("Z", "+00:00"))
        tick = self.config.time_tick
        self.config.time_tick = tick + 1
        ts = base + timedelta(seconds=tick)
        return ts.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"

    def _is_date(self, value) -> bool:
        if not isinstance(value, str):
            return False
        try:
            datetime.strptime(value, "%Y-%m-%d")
            return True
        except ValueError:
            return False

    def _resolve_claim(self, key: str):
        if not isinstance(key, str):
            return None
        if key in self.config.claims:
            return self.config.claims[key]
        for claim in self.config.claims.values():
            if claim.claim_number == key:
                return claim
        return None

    def _code_exists(self, typelist_name: str, code: str) -> bool:
        if not isinstance(typelist_name, str) or not isinstance(code, str):
            return False
        tl = self.config.typelists.get(typelist_name)
        return bool(tl and code in tl.codes)

    def _tag_valid(self, name: str, scope: str) -> bool:
        if not isinstance(name, str) or not isinstance(scope, str):
            return False
        tag = self.config.tags.get(name)
        if not tag:
            return False
        return tag.scope == "all" or tag.scope == scope

    def _user(self, user_id: str):
        if not isinstance(user_id, str):
            return None
        return self.config.users.get(user_id)

    def _status_name(self, status: str) -> str:
        tl = self.config.typelists.get("ClaimStatus")
        if tl and status in tl.codes:
            return tl.codes[status].name
        return status.capitalize()

    def _doc_key(self, doc_id: str) -> int:
        try:
            return int(doc_id.split("-")[-1])
        except (ValueError, IndexError):
            return 0

    def _note_key(self, note_id: str) -> int:
        try:
            return int(note_id.split(":")[-1])
        except (ValueError, IndexError):
            return 0

    def _person(self, ref: Optional[PersonRef]):
        if ref is None:
            return None
        return {"id": ref.id, "displayName": ref.display_name}

    # ---- serialization helpers --------------------------------------------

    def _claim_full(self, claim: Claim) -> dict:
        return {
            "id": claim.id,
            "claimNumber": claim.claim_number,
            "status": self._status_name(claim.status),
            "title": claim.title,
            "lossType": claim.loss_type,
            "lossDate": claim.loss_date,
            "lossDescription": claim.loss_description,
            "reportedDate": claim.reported_date,
            "policyNumber": claim.policy_number,
            "claimType": claim.claim_type,
            "insured": self._person(claim.insured),
            "assignedAdjuster": self._person(claim.assigned_adjuster),
            "assignedGroup": claim.assigned_group,
            "lossLocation": {
                "address_line1": claim.loss_location.address_line1,
                "address_line2": claim.loss_location.address_line2,
                "city": claim.loss_location.city,
                "state": claim.loss_location.state,
                "postal_code": claim.loss_location.postal_code,
                "country": claim.loss_location.country,
            },
            "lossAmount": {"currency": claim.loss_amount.currency, "amount": claim.loss_amount.amount},
            "totalIncurred": claim.total_incurred,
            "totalPaid": claim.total_paid,
            "flagged": claim.flagged,
            "tags": list(claim.tags),
            "createdDate": claim.created_date,
            "closedDate": claim.closed_date,
            "closedOutcome": claim.closed_outcome,
            "reopenReason": claim.reopen_reason,
            "reopenNote": claim.reopen_note,
            "exposures": list(claim.exposures),
        }

    def _claim_summary(self, claim: Claim) -> dict:
        return {
            "id": claim.id,
            "claimNumber": claim.claim_number,
            "status": self._status_name(claim.status),
            "lossType": claim.loss_type,
            "lossDate": claim.loss_date,
            "lossDescription": claim.loss_description,
            "reportedDate": claim.reported_date,
            "policyNumber": claim.policy_number,
            "insured": self._person(claim.insured),
            "assignedAdjuster": self._person(claim.assigned_adjuster),
            "totalIncurred": claim.total_incurred,
            "totalPaid": claim.total_paid,
            "flagged": claim.flagged,
            "tags": list(claim.tags),
            "exposures": list(claim.exposures),
            "createdDate": claim.created_date,
            "closedDate": claim.closed_date,
        }

    def _doc_type(self, code: str) -> dict:
        tl = self.config.typelists.get("DocumentType")
        if tl and code in tl.codes:
            return {"code": code, "name": tl.codes[code].name}
        return {"code": code, "name": code}

    def _doc_status(self, code: str) -> dict:
        tl = self.config.typelists.get("DocumentStatusType")
        if tl and code in tl.codes:
            return {"code": code, "name": tl.codes[code].name}
        return {"code": code, "name": code}

    def _doc_full(self, doc: Document, include_content: bool = False) -> dict:
        return {
            "id": doc.id,
            "claim_id": doc.claim_id,
            "name": doc.name,
            "type": self._doc_type(doc.type),
            "status": self._doc_status(doc.status),
            "author": doc.author,
            "mime_type": doc.mime_type,
            "content": doc.content if include_content else None,
            "doc_uid": doc.doc_uid,
            "pending_doc_uid": doc.pending_doc_uid,
            "dms": doc.dms,
            "visibility": doc.visibility,
            "uploaded_date": doc.uploaded_date,
            "uploaded_by": self._person(doc.uploaded_by),
            "size_bytes": doc.size_bytes,
        }

    def _doc_summary(self, doc: Document, with_claim_number: bool = False) -> dict:
        result = {
            "id": doc.id,
            "claim_id": doc.claim_id,
            "name": doc.name,
            "type": self._doc_type(doc.type),
            "status": self._doc_status(doc.status),
            "visibility": doc.visibility,
            "uploaded_date": doc.uploaded_date,
            "uploaded_by": self._person(doc.uploaded_by),
        }
        if with_claim_number:
            claim = self.config.claims.get(doc.claim_id)
            result["claim_number"] = claim.claim_number if claim else None
        return result

    def _note_topic(self, code: str) -> dict:
        tl = self.config.typelists.get("NoteTopicType")
        if tl and code in tl.codes:
            return {"code": code, "name": tl.codes[code].name}
        return {"code": code, "name": code}

    def _note_security(self, code: Optional[str]):
        if code is None:
            return None
        tl = self.config.typelists.get("NoteSecurityType")
        if tl and code in tl.codes:
            return {"code": code, "name": tl.codes[code].name}
        return {"code": code, "name": code}

    def _note_full(self, note: Note) -> dict:
        return {
            "id": note.id,
            "claim_id": note.claim_id,
            "body": note.body,
            "subject": note.subject,
            "topic": self._note_topic(note.topic),
            "confidential": note.confidential,
            "security_type": self._note_security(note.security_type),
            "related_to": {"id": note.related_to.id, "type": note.related_to.type} if note.related_to else None,
            "tags": list(note.tags),
            "author": self._person(note.author),
            "created_time": note.created_time,
            "updated_time": note.updated_time,
        }

    def _note_list_item(self, note: Note, include_body: bool = False) -> dict:
        result = {
            "id": note.id,
            "claim_id": note.claim_id,
            "subject": note.subject,
            "topic": self._note_topic(note.topic),
            "confidential": note.confidential,
            "security_type": self._note_security(note.security_type),
            "tags": list(note.tags),
            "author": self._person(note.author),
            "created_time": note.created_time,
            "updated_time": note.updated_time,
        }
        if include_body:
            result["body"] = note.body
        return result

    def _tag_usage(self, name: str) -> int:
        tag = self.config.tags.get(name)
        count = 0
        if tag and tag.scope in ("claim", "all"):
            count += sum(1 for c in self.config.claims.values() if name in c.tags)
        if tag and tag.scope in ("note", "all"):
            count += sum(1 for n in self.config.notes.values() if name in n.tags)
        return count

    def _snippet(self, body: str, query: Optional[str]) -> str:
        if query:
            idx = body.lower().find(query.lower())
            if idx >= 0:
                start = max(0, idx - 30)
                end = min(len(body), idx + len(query) + 30)
                prefix = "..." if start > 0 else ""
                suffix = "..." if end < len(body) else ""
                return prefix + body[start:end] + suffix
        if len(body) <= 60:
            return body
        return body[:60] + "..."

    def _party_in_scope(self, party: RelatedParty, search_type: str) -> bool:
        roles = set(party.role_types) | {party.entity_type}
        if search_type == "any":
            return True
        if search_type == "claimant":
            return "claimant" in roles
        if search_type == "insured":
            return "insured" in roles
        if search_type == "addinsured":
            return "addinsured" in roles
        return True

    def _matches_name(self, claim: Claim, first_name: str, last_name: str, search_type: str) -> bool:
        for party in claim.related_parties:
            if not self._party_in_scope(party, search_type):
                continue
            parts = party.name.split()
            if not parts:
                continue
            if len(parts) == 1:
                if parts[0].lower() == last_name.lower() and first_name.lower() == last_name.lower():
                    return True
                continue
            if parts[0].lower() == first_name.lower() and parts[-1].lower() == last_name.lower():
                return True
        return False

    def _search_claim_result(self, claim: Claim) -> dict:
        return {
            "attributes": {
                "adjusterName": claim.assigned_adjuster.display_name if claim.assigned_adjuster else None,
                "assignedGroup": claim.assigned_group,
                "claimId": claim.id,
                "claimNumber": claim.claim_number,
                "claimants": list(claim.claimants),
                "flagged": claim.flagged,
                "futurePayments": {"amount": "0.00", "currency": "usd"},
                "insuredName": claim.insured.display_name if claim.insured else None,
                "lossDate": f"{claim.loss_date}T00:00:00.000Z",
                "paid": {"amount": f"{claim.total_paid:.2f}", "currency": "usd"},
                "policyNumber": claim.policy_number,
                "remainingReserves": {"amount": "0.00", "currency": "usd"},
                "status": {"code": claim.status, "name": self._status_name(claim.status)},
            }
        }

    def _validate_document_upload(self, name, dtype, status, content, mime_type, visibility):
        if not isinstance(name, str) or not name.strip():
            return ("MISSING_REQUIRED_FIELD", "name is required")
        if not isinstance(dtype, str) or not self._code_exists("DocumentType", dtype):
            return ("INVALID_CODE", "type is not a valid DocumentType code")
        if not isinstance(status, str) or not self._code_exists("DocumentStatusType", status):
            return ("INVALID_CODE", "status is not a valid DocumentStatusType code")
        if not isinstance(visibility, str) or visibility not in ("public", "private"):
            return ("INVALID_CODE", "visibility must be public or private")
        if content is not None:
            if not isinstance(content, str):
                return ("INVALID_CODE", "content must be a string")
            if not mime_type:
                return ("MISSING_REQUIRED_FIELD", "mimeType is required when content is uploaded")
            if not isinstance(mime_type, str) or mime_type not in self.config.allowed_mime_types:
                return ("DATA_INTEGRITY_VIOLATION", "Unsupported MIME type")
        return None

    def _apply_document_update(self, doc: Document, updates: dict) -> Optional[str]:
        if "status" in updates and updates["status"] is not None:
            new_status = updates["status"]
            if doc.status == "final" and new_status == "draft":
                return "Cannot move a final document back to draft"
            if new_status == "final" and doc.pending_doc_uid:
                return "A final document cannot carry a pendingDocUID"
            doc.status = new_status
        if "type" in updates and updates["type"] is not None:
            doc.type = updates["type"]
        if "visibility" in updates and updates["visibility"] is not None:
            doc.visibility = updates["visibility"]
        return None

    def _apply_claim_update(self, claim: Claim, updates: dict) -> Optional[str]:
        if "assigned_adjuster" in updates and updates["assigned_adjuster"] is not None:
            if claim.status == "draft":
                return "A draft claim cannot be assigned to an adjuster"
        if "tags" in updates and updates["tags"] is not None:
            for t in updates["tags"]:
                if not self._tag_valid(t, "claim"):
                    return f"Tag {t} is not valid for claims"
        if "title" in updates and updates["title"] is not None:
            if not isinstance(updates["title"], str) or not updates["title"].strip():
                return "title must be a non-empty string"
        if "flagged" in updates and updates["flagged"] is not None and not isinstance(updates["flagged"], bool):
            return "flagged must be a boolean"
        if "assigned_adjuster" in updates and updates["assigned_adjuster"] is not None:
            user = self.config.users[updates["assigned_adjuster"]]
            claim.assigned_adjuster = PersonRef(id=user.id, display_name=user.display_name)
            claim.assigned_group = user.group
        if "tags" in updates and updates["tags"] is not None:
            claim.tags = [str(t) for t in updates["tags"]]
        if "flagged" in updates and updates["flagged"] is not None:
            claim.flagged = updates["flagged"]
        if "title" in updates and updates["title"] is not None:
            claim.title = updates["title"].strip()
        return None

    # ---- claim tools --------------------------------------------------------

    @tool
    def create_claim(self, title: str, loss_date: str, loss_description: str,
                     loss_location: dict, loss_amount: dict, related_parties: list,
                     policy_number: Optional[str] = None, claim_type: Optional[str] = None,
                     loss_type: Optional[str] = None) -> dict:
        """Create a new open claim (FNOL intake) that becomes the parent for documents and notes.

        Args:
            title: Claim title.
            loss_date: Date of loss in YYYY-MM-DD format.
            loss_description: Free-text loss description.
            loss_location: Loss address object with address_line1, address_line2 (optional), city, state, postal_code, country.
            loss_amount: Loss amount object with currency and amount.
            related_parties: Array of {entity_type, name, role_types[], phone_number?, email?}.
            policy_number: Policy number; cannot be combined with claim_type.
            claim_type: ClaimType code; cannot be combined with policy_number.
            loss_type: Optional LossType code.

        Returns:
            The created claim, or a controlled refusal that leaves state unchanged.
        """
        if not isinstance(title, str) or not title.strip():
            return self._error(400, "MISSING_REQUIRED_FIELD", "title is required", "title")
        if not loss_date or not self._is_date(loss_date):
            return self._error(400, "INVALID_CODE", "lossDate must be a valid YYYY-MM-DD date", "lossDate")
        if not isinstance(loss_description, str) or not loss_description.strip():
            return self._error(400, "MISSING_REQUIRED_FIELD", "lossDescription is required", "lossDescription")
        if not isinstance(loss_location, dict):
            return self._error(400, "MISSING_REQUIRED_FIELD", "lossLocation is required", "lossLocation")
        for required in ("address_line1", "city", "state", "postal_code", "country"):
            value = loss_location.get(required)
            if not isinstance(value, str) or not value.strip():
                return self._error(400, "MISSING_REQUIRED_FIELD",
                                   f"{required} is required in lossLocation", f"lossLocation.{required}")
        if loss_location.get("address_line2") is not None and not isinstance(loss_location.get("address_line2"), str):
            return self._error(400, "INVALID_CODE", "lossLocation.addressLine2 must be a string", "lossLocation.address_line2")
        if not isinstance(loss_amount, dict) or "currency" not in loss_amount or "amount" not in loss_amount:
            return self._error(400, "MISSING_REQUIRED_FIELD",
                               "lossAmount must include currency and amount", "lossAmount")
        currency = loss_amount.get("currency")
        if not isinstance(currency, str):
            return self._error(400, "INVALID_CODE", "lossAmount.currency must be a string", "lossAmount.currency")
        amount = loss_amount.get("amount")
        if not isinstance(amount, (int, float)) or amount < 0:
            return self._error(400, "INVALID_CODE", "lossAmount.amount must be a non-negative number", "lossAmount.amount")
        if not isinstance(related_parties, list) or len(related_parties) == 0:
            return self._error(400, "MISSING_REQUIRED_FIELD",
                               "relatedParties must contain at least one party", "relatedParties")

        parties = []
        for i, rp in enumerate(related_parties):
            if not isinstance(rp, dict):
                return self._error(400, "INVALID_CODE", f"relatedParties[{i}] must be an object", "relatedParties")
            entity_type = rp.get("entity_type")
            name = rp.get("name")
            if not isinstance(entity_type, str) or not entity_type.strip():
                return self._error(400, "MISSING_REQUIRED_FIELD",
                                   f"relatedParties[{i}] requires entity_type and name", "relatedParties")
            if not isinstance(name, str) or not name.strip():
                return self._error(400, "MISSING_REQUIRED_FIELD",
                                   f"relatedParties[{i}] requires entity_type and name", "relatedParties")
            phone_number = rp.get("phone_number")
            email = rp.get("email")
            if phone_number is not None and not isinstance(phone_number, str):
                return self._error(400, "INVALID_CODE", f"relatedParties[{i}].phoneNumber must be a string", "relatedParties")
            if email is not None and not isinstance(email, str):
                return self._error(400, "INVALID_CODE", f"relatedParties[{i}].email must be a string", "relatedParties")
            roles = rp.get("role_types") or []
            if not isinstance(roles, list):
                roles = [roles]
            parties.append(RelatedParty(
                entity_type=entity_type, name=name,
                role_types=[str(r) for r in roles],
                phone_number=phone_number, email=email,
            ))

        if policy_number and claim_type:
            return self._error(400, "DATA_INTEGRITY_VIOLATION",
                               "claimType and policyNumber cannot both be provided", "policyNumber")
        policy = None
        if policy_number:
            if not isinstance(policy_number, str):
                return self._error(400, "INVALID_CODE", "policyNumber must be a string", "policyNumber")
            policy = self.config.policies.get(policy_number)
            if policy is None:
                return self._error(404,
                                   "com.guidewire.pl.modules.rest.framework.v1.exceptions.NotFoundException",
                                   user_message="Policy not found")
        if claim_type and not self._code_exists("ClaimType", claim_type):
            return self._error(400, "INVALID_CODE", "claimType is not a valid code", "claimType")
        if loss_type and not self._code_exists("LossType", loss_type):
            return self._error(400, "INVALID_CODE", "lossType is not a valid code", "lossType")

        state = loss_location.get("state")
        country = loss_location.get("country")
        if state not in self.config.state_country or self.config.state_country[state] != country:
            return self._error(400, "DATA_INTEGRITY_VIOLATION", "The state does not match the country", "state")

        final_loss_type = loss_type if loss_type else (policy.loss_type if policy else "other")
        insured_party = next((p for p in parties if p.entity_type == "insured" or "insured" in p.role_types), None)
        if insured_party is None:
            insured_party = parties[0]
        claimants = [p.name for p in parties if p.entity_type == "claimant" or "claimant" in p.role_types]

        routing = {
            "auto": ("demo_sample:1", "Auto1 - TeamA"),
            "liability": ("demo_sample:2", "Auto1 - TeamA"),
            "property": ("demo_sample:3", "Property TeamB"),
            "workers_comp": ("demo_sample:4", "Property TeamB"),
            "marine": ("demo_sample:6", "FNOL Intake"),
            "other": ("demo_sample:6", "FNOL Intake"),
        }
        adjuster_id, group = routing.get(final_loss_type, ("demo_sample:6", "FNOL Intake"))
        adjuster = self.config.users[adjuster_id]

        now = self._timestamp()
        claim_id = f"cc:{self.config.next_claim_id}"
        self.config.next_claim_id += 1
        claim_number = f"000-12-{self.config.next_claim_seq:06d}"
        self.config.next_claim_seq += 1
        insured_id = f"cc:{self.config.next_party_id}"
        self.config.next_party_id += 1

        claim = Claim(
            id=claim_id, claim_number=claim_number, status="open",
            title=title.strip(), loss_type=final_loss_type,
            loss_date=loss_date, loss_description=loss_description.strip(),
            reported_date=now, policy_number=policy_number, claim_type=claim_type,
            insured=PersonRef(id=insured_id, display_name=insured_party.name),
            assigned_adjuster=PersonRef(id=adjuster.id, display_name=adjuster.display_name),
            assigned_group=group,
            loss_location=LossLocation(
                address_line1=loss_location.get("address_line1"),
                address_line2=loss_location.get("address_line2"),
                city=loss_location.get("city"), state=state,
                postal_code=loss_location.get("postal_code"), country=country,
            ),
            loss_amount=MoneyAmount(currency=currency, amount=float(amount)),
            total_incurred=0.0, total_paid=0.0, flagged=False, tags=[],
            created_date=now, claimants=claimants, related_parties=parties,
        )
        self.config.claims[claim_id] = claim
        return {"data": self._claim_full(claim)}

    @tool
    def get_claim(self, claim_id: str) -> dict:
        """Verify a claim and retrieve its full current state by resource id or claim number.

        Args:
            claim_id: Claim resource id (cc:N) or public claim number.

        Returns:
            The full claim, or 404 if not found.
        """
        claim = self._resolve_claim(claim_id)
        if claim is None:
            return self._not_found("Claim")
        return {"data": self._claim_full(claim)}

    @tool
    def list_claims(self, status: Optional[str] = None, claim_number: Optional[str] = None,
                    policy_number: Optional[str] = None, loss_date_from: Optional[str] = None,
                    loss_date_to: Optional[str] = None, tag: Optional[str] = None,
                    adjuster: Optional[str] = None, page_size: int = 25,
                    page_number: int = 1) -> dict:
        """Browse and filter claims with pagination, sorted by claim number.

        Args:
            status: Filter by status code: draft, open, closed, reopened.
            claim_number: Filter by exact claim number.
            policy_number: Filter by policy number.
            loss_date_from: Include claims with loss_date on or after this YYYY-MM-DD date.
            loss_date_to: Include claims with loss_date on or before this YYYY-MM-DD date.
            tag: Filter by ClaimTag name.
            adjuster: Filter by assigned adjuster display name or user id.
            page_size: Number of claims per page.
            page_number: One-based page number.

        Returns:
            Paginated claim summaries plus total.
        """
        if status is not None and not self._code_exists("ClaimStatus", status):
            return self._error(400, "INVALID_CODE", "status is not a valid code", "status")
        if claim_number is not None and not isinstance(claim_number, str):
            return self._error(400, "INVALID_CODE", "claimNumber must be a string", "claimNumber")
        if policy_number is not None and not isinstance(policy_number, str):
            return self._error(400, "INVALID_CODE", "policyNumber must be a string", "policyNumber")
        if loss_date_from is not None and not self._is_date(loss_date_from):
            return self._error(400, "INVALID_CODE", "lossDateFrom must be a valid YYYY-MM-DD date", "lossDateFrom")
        if loss_date_to is not None and not self._is_date(loss_date_to):
            return self._error(400, "INVALID_CODE", "lossDateTo must be a valid YYYY-MM-DD date", "lossDateTo")
        if tag is not None and not self._tag_valid(tag, "claim"):
            return self._error(400, "INVALID_CODE", "tag is not a valid ClaimTag for claims", "tag")
        if adjuster is not None:
            user = self._user(adjuster)
            if user is None:
                user = next((u for u in self.config.users.values() if u.display_name == adjuster), None)
            if user is None:
                return self._error(400, "INVALID_CODE", "adjuster is not a valid user", "adjuster")
        if not isinstance(page_size, int) or page_size <= 0:
            return self._error(400, "INVALID_CODE", "pageSize must be a positive integer", "pageSize")
        if not isinstance(page_number, int) or page_number <= 0:
            return self._error(400, "INVALID_CODE", "pageNumber must be a positive integer", "pageNumber")

        matched = []
        for claim in self.config.claims.values():
            if status is not None and claim.status != status:
                continue
            if claim_number is not None and claim.claim_number != claim_number:
                continue
            if policy_number is not None and claim.policy_number != policy_number:
                continue
            if loss_date_from is not None and claim.loss_date < loss_date_from:
                continue
            if loss_date_to is not None and claim.loss_date > loss_date_to:
                continue
            if tag is not None and tag not in claim.tags:
                continue
            if adjuster is not None:
                adj = claim.assigned_adjuster
                if adj is None or (adj.id != adjuster and adj.display_name != adjuster):
                    continue
            matched.append(claim)
        matched.sort(key=lambda c: c.claim_number)
        total = len(matched)
        start = (page_number - 1) * page_size
        page = matched[start:start + page_size]
        return {
            "data": [self._claim_summary(c) for c in page],
            "total": total,
            "pageNumber": page_number,
            "pageSize": page_size,
        }

    @tool
    def search_claims(self, claim_number: Optional[str] = None, policy_number: Optional[str] = None,
                      first_name: Optional[str] = None, last_name: Optional[str] = None,
                      company_name: Optional[str] = None, name_search_type: str = "claimant",
                      tax_id: Optional[str] = None) -> dict:
        """Find claims by known identifiers or contact data.

        Args:
            claim_number: Claim number to search for.
            policy_number: Policy number to search for.
            first_name: Contact first name; must be paired with last_name.
            last_name: Contact last name; must be paired with first_name.
            company_name: Company contact name; cannot be combined with first_name/last_name.
            name_search_type: ClaimSearchNameSearchType code.
            tax_id: Tax id to search for.

        Returns:
            Search-specific result objects with count.
        """
        if not isinstance(name_search_type, str) or not self._code_exists("ClaimSearchNameSearchType", name_search_type):
            return self._error(400, "INVALID_CODE", "nameSearchType is not a valid code", "nameSearchType")
        for fname, value in (
            ("claimNumber", claim_number),
            ("policyNumber", policy_number),
            ("firstName", first_name),
            ("lastName", last_name),
            ("companyName", company_name),
            ("taxId", tax_id),
        ):
            if value is not None and not isinstance(value, str):
                return self._error(400, "INVALID_CODE", f"{fname} must be a string", fname)
        criteria = [claim_number, policy_number, company_name, tax_id, first_name, last_name]
        if not any(criteria):
            return self._error(400, "INVALID_SEARCH_CRITERIA",
                               user_message="Please specify Claim #, Policy #, any Contact field, Assigned To Group, Assigned To User, Created By, Cat #, VIN or License Plate")
        if (first_name and not last_name) or (last_name and not first_name):
            return self._error(400, "INVALID_SEARCH_CRITERIA",
                               "firstName and lastName must be provided together", "name")
        if company_name and (first_name or last_name):
            return self._error(400, "INVALID_SEARCH_CRITERIA",
                               "companyName cannot be combined with firstName/lastName", "companyName")

        matched = []
        for claim in self.config.claims.values():
            if claim_number and claim_number.lower() not in claim.claim_number.lower():
                continue
            if policy_number and claim.policy_number and policy_number.lower() not in claim.policy_number.lower():
                continue
            if company_name:
                names = [p.name for p in claim.related_parties]
                if claim.insured:
                    names.append(claim.insured.display_name)
                if not any(company_name.lower() in n.lower() for n in names):
                    continue
            if first_name and last_name:
                if not self._matches_name(claim, first_name, last_name, name_search_type):
                    continue
            if tax_id:
                # No tax ids are stored in this environment.
                continue
            matched.append(claim)
        matched.sort(key=lambda c: c.claim_number)
        data = [self._search_claim_result(c) for c in matched]
        return {"count": len(data), "data": data}

    @tool
    def update_claim(self, claim_id: str, assigned_adjuster: Optional[str] = None,
                     flagged: Optional[bool] = None, tags: Optional[list] = None,
                     title: Optional[str] = None, loss_description: Optional[str] = None) -> dict:
        """Update assignee, flag, tags, title, or loss description of a claim.

        Args:
            claim_id: Claim resource id (cc:N) to update.
            assigned_adjuster: Seeded adjuster user id to assign.
            flagged: Set or clear the adjuster flag.
            tags: Complete replacement ClaimTag list.
            title: New claim title.
            loss_description: New loss description text.

        Returns:
            The updated claim, or a refusal that leaves state unchanged.
        """
        claim = self._resolve_claim(claim_id)
        if claim is None:
            return self._not_found("Claim")
        if assigned_adjuster is not None:
            user = self._user(assigned_adjuster)
            if user is None:
                return self._error(400, "INVALID_CODE", "assignedAdjuster is not a valid user id", "assignedAdjuster")
            if claim.status == "draft":
                return self._op_not_allowed()
        if flagged is not None and not isinstance(flagged, bool):
            return self._error(400, "INVALID_CODE", "flagged must be a boolean", "flagged")
        if tags is not None:
            if not isinstance(tags, list):
                return self._error(400, "INVALID_CODE", "tags must be a list", "tags")
            for t in tags:
                if not self._tag_valid(t, "claim"):
                    return self._error(400, "INVALID_CODE", f"Tag {t} is not valid for claims", "tags")
        if title is not None and (not isinstance(title, str) or not title.strip()):
            return self._error(400, "MISSING_REQUIRED_FIELD", "title must be a non-empty string", "title")
        if loss_description is not None and (not isinstance(loss_description, str) or not loss_description.strip()):
            return self._error(400, "MISSING_REQUIRED_FIELD", "lossDescription must be a non-empty string", "lossDescription")

        if assigned_adjuster is not None:
            user = self.config.users[assigned_adjuster]
            claim.assigned_adjuster = PersonRef(id=user.id, display_name=user.display_name)
            claim.assigned_group = user.group
        if flagged is not None:
            claim.flagged = flagged
        if tags is not None:
            claim.tags = [str(t) for t in tags]
        if title is not None:
            claim.title = title.strip()
        if loss_description is not None:
            claim.loss_description = loss_description.strip()
        return {"data": self._claim_full(claim)}

    @tool
    def close_claim(self, claim_id: str, closed_outcome: str) -> dict:
        """Close an open or reopened claim and record the closed outcome.

        Args:
            claim_id: Claim resource id (cc:N) to close.
            closed_outcome: ClaimClosedOutcomeType code, e.g. completed or duplicate.

        Returns:
            The updated claim, or a refusal for draft/closed claims.
        """
        claim = self._resolve_claim(claim_id)
        if claim is None:
            return self._not_found("Claim")
        if claim.status not in ("open", "reopened"):
            return self._op_not_allowed()
        if not self._code_exists("ClaimClosedOutcomeType", closed_outcome):
            return self._error(400, "INVALID_CODE", "closedOutcome is not a valid code", "closedOutcome")
        claim.status = "closed"
        claim.closed_date = self._timestamp().split("T")[0]
        claim.closed_outcome = closed_outcome
        return {"data": self._claim_full(claim)}

    @tool
    def reopen_claim(self, claim_id: str, note: Optional[str] = None, reason: Optional[str] = None) -> dict:
        """Reopen a closed claim and record the reopen reason or note.

        Args:
            claim_id: Claim resource id (cc:N) to reopen.
            note: Optional free-text note explaining the reopen.
            reason: ClaimReopenedReason code.

        Returns:
            The updated claim, or a refusal for non-closed claims.
        """
        claim = self._resolve_claim(claim_id)
        if claim is None:
            return self._not_found("Claim")
        if claim.status != "closed":
            return self._op_not_allowed()
        if not note and not reason:
            return self._error(400, "MISSING_REQUIRED_FIELD",
                               "At least one of reason or note must be provided", "reason")
        if reason is not None and not self._code_exists("ClaimReopenedReason", reason):
            return self._error(400, "INVALID_CODE", "reason is not a valid code", "reason")
        claim.status = "reopened"
        claim.reopen_reason = reason
        claim.reopen_note = note
        return {"data": self._claim_full(claim)}

    # ---- document tools -----------------------------------------------------

    @tool
    def upload_document(self, claim_id: str, name: str, type: str, status: str = "draft",
                        content: Optional[str] = None, mime_type: Optional[str] = None,
                        author: Optional[str] = None, doc_uid: Optional[str] = None,
                        pending_doc_uid: Optional[str] = None, dms: bool = False,
                        visibility: str = "public") -> dict:
        """File a single document to an existing claim.

        Args:
            claim_id: Parent claim resource id (cc:N).
            name: Document name.
            type: DocumentType code, e.g. photo, signed_form, letter_received.
            status: DocumentStatusType code; defaults to draft.
            content: Optional file bytes as a string.
            mime_type: Required when content is provided; must be in the allowed MIME list.
            author: Optional metadata author.
            doc_uid: DMS identifier for an already-stored document.
            pending_doc_uid: Pending-storage identifier.
            dms: Whether the document is managed by a DMS.
            visibility: public or private; defaults to public.

        Returns:
            The created Document, or a refusal that leaves state unchanged.
        """
        claim = self._resolve_claim(claim_id)
        if claim is None:
            return self._error(400, "DATA_INTEGRITY_VIOLATION", "Invalid claim id", "claimId")
        if not isinstance(name, str) or not name.strip():
            return self._error(400, "MISSING_REQUIRED_FIELD", "name is required", "name")
        if not isinstance(type, str) or not type or not self._code_exists("DocumentType", type):
            return self._error(400, "INVALID_CODE", "type is not a valid DocumentType code", "type")
        if not isinstance(status, str) or not self._code_exists("DocumentStatusType", status):
            return self._error(400, "INVALID_CODE", "status is not a valid DocumentStatusType code", "status")
        if not isinstance(visibility, str) or visibility not in ("public", "private"):
            return self._error(400, "INVALID_CODE", "visibility must be public or private", "visibility")
        if content is not None:
            if not isinstance(content, str):
                return self._error(400, "INVALID_CODE", "content must be a string", "content")
            if not mime_type:
                return self._error(400, "MISSING_REQUIRED_FIELD", "mimeType is required when content is uploaded", "mimeType")
            if not isinstance(mime_type, str) or mime_type not in self.config.allowed_mime_types:
                return self._error(400, "DATA_INTEGRITY_VIOLATION", "Unsupported MIME type", "mimeType")
        if doc_uid is not None and not isinstance(doc_uid, str):
            return self._error(400, "INVALID_CODE", "docUID must be a string", "docUID")
        if pending_doc_uid is not None and not isinstance(pending_doc_uid, str):
            return self._error(400, "INVALID_CODE", "pendingDocUID must be a string", "pendingDocUID")
        if author is not None and not isinstance(author, str):
            return self._error(400, "INVALID_CODE", "author must be a string", "author")
        if not isinstance(dms, bool):
            return self._error(400, "INVALID_CODE", "dms must be a boolean", "dms")
        if doc_uid and pending_doc_uid:
            return self._error(400, "DATA_INTEGRITY_VIOLATION",
                               "docUID and pendingDocUID are mutually exclusive", "docUID")
        if content is not None and (doc_uid or pending_doc_uid):
            return self._error(400, "DATA_INTEGRITY_VIOLATION",
                               "Document content cannot be combined with docUID/pendingDocUID", "docUID")
        if pending_doc_uid and dms:
            return self._error(400, "DATA_INTEGRITY_VIOLATION",
                               "pendingDocUID cannot be set when dms is true", "pendingDocUID")
        if pending_doc_uid and status == "final":
            return self._error(400, "DATA_INTEGRITY_VIOLATION",
                               "A final document cannot carry a pendingDocUID", "pendingDocUID")

        doc_id = f"doc:11-{self.config.next_doc_seq}"
        self.config.next_doc_seq += 1
        uploader = claim.assigned_adjuster or self.config.users["demo_sample:1"]
        final_author = author if author is not None else uploader.display_name
        doc = Document(
            id=doc_id, claim_id=claim.id, name=name.strip(), type=type, status=status,
            author=final_author,
            mime_type=mime_type if content is not None else None,
            content=content if content is not None else None,
            doc_uid=doc_uid, pending_doc_uid=pending_doc_uid, dms=dms,
            visibility=visibility, uploaded_date=self._timestamp(),
            uploaded_by=PersonRef(id=uploader.id, display_name=uploader.display_name),
            size_bytes=len(content) if content is not None else None,
        )
        self.config.documents[doc_id] = doc
        return {"data": self._doc_full(doc)}

    @tool
    def list_documents(self, claim_id: str, type: Optional[str] = None, status: Optional[str] = None,
                       visibility: Optional[str] = None, uploaded_by: Optional[str] = None) -> dict:
        """List a claim's documents with optional filters; content is never included.

        Args:
            claim_id: Claim resource id (cc:N).
            type: Filter by DocumentType code.
            status: Filter by DocumentStatusType code.
            visibility: Filter by public or private.
            uploaded_by: Filter by uploader user id.

        Returns:
            Document summary list.
        """
        claim = self._resolve_claim(claim_id)
        if claim is None:
            return self._error(400, "DATA_INTEGRITY_VIOLATION", "Invalid claim id", "claimId")
        if type is not None and not self._code_exists("DocumentType", type):
            return self._error(400, "INVALID_CODE", "type is not a valid DocumentType code", "type")
        if status is not None and not self._code_exists("DocumentStatusType", status):
            return self._error(400, "INVALID_CODE", "status is not a valid DocumentStatusType code", "status")
        if visibility is not None and visibility not in ("public", "private"):
            return self._error(400, "INVALID_CODE", "visibility must be public or private", "visibility")
        if uploaded_by is not None and self._user(uploaded_by) is None:
            return self._error(400, "INVALID_CODE", "uploadedBy is not a valid user id", "uploadedBy")

        docs = [d for d in self.config.documents.values() if d.claim_id == claim.id]
        if type is not None:
            docs = [d for d in docs if d.type == type]
        if status is not None:
            docs = [d for d in docs if d.status == status]
        if visibility is not None:
            docs = [d for d in docs if d.visibility == visibility]
        if uploaded_by is not None:
            docs = [d for d in docs if d.uploaded_by and d.uploaded_by.id == uploaded_by]
        docs.sort(key=lambda d: self._doc_key(d.id))
        return {"data": [self._doc_summary(d) for d in docs]}

    @tool
    def get_document(self, document_id: str, include_content: bool = False) -> dict:
        """Fetch a document's full metadata and, when requested, its stored content.

        Args:
            document_id: Document resource id (doc:N-N).
            include_content: When true, include stored content bytes.

        Returns:
            The full Document, or 404 if not found.
        """
        if not isinstance(include_content, bool):
            return self._error(400, "INVALID_CODE", "includeContent must be a boolean", "includeContent")
        if not isinstance(document_id, str):
            return self._not_found("Document")
        doc = self.config.documents.get(document_id)
        if doc is None:
            return self._not_found("Document")
        return {"data": self._doc_full(doc, include_content=include_content)}

    @tool
    def update_document(self, document_id: str, name: Optional[str] = None, type: Optional[str] = None,
                        status: Optional[str] = None, visibility: Optional[str] = None,
                        doc_uid: Optional[str] = None, pending_doc_uid: Optional[str] = None) -> dict:
        """Correct or advance a document's metadata.

        Args:
            document_id: Document resource id (doc:N-N) to update.
            name: New document name.
            type: New DocumentType code.
            status: New DocumentStatusType code; draft to final only.
            visibility: New visibility: public or private.
            doc_uid: New DMS identifier (empty string clears it).
            pending_doc_uid: New pending-storage identifier (empty string clears it).

        Returns:
            The updated Document, or a refusal that leaves state unchanged.
        """
        if not isinstance(document_id, str):
            return self._not_found("Document")
        doc = self.config.documents.get(document_id)
        if doc is None:
            return self._not_found("Document")
        if name is not None and (not isinstance(name, str) or not name.strip()):
            return self._error(400, "MISSING_REQUIRED_FIELD", "name must be a non-empty string", "name")
        if type is not None and not self._code_exists("DocumentType", type):
            return self._error(400, "INVALID_CODE", "type is not a valid DocumentType code", "type")
        if status is not None and not self._code_exists("DocumentStatusType", status):
            return self._error(400, "INVALID_CODE", "status is not a valid DocumentStatusType code", "status")
        if status is not None and doc.status == "final" and status == "draft":
            return self._error(400, "DATA_INTEGRITY_VIOLATION", "Cannot move a final document back to draft", "status")
        if visibility is not None and not isinstance(visibility, str):
            return self._error(400, "INVALID_CODE", "visibility must be public or private", "visibility")
        if visibility is not None and visibility not in ("public", "private"):
            return self._error(400, "INVALID_CODE", "visibility must be public or private", "visibility")
        if doc_uid is not None and not isinstance(doc_uid, str):
            return self._error(400, "INVALID_CODE", "docUID must be a string", "docUID")
        if pending_doc_uid is not None and not isinstance(pending_doc_uid, str):
            return self._error(400, "INVALID_CODE", "pendingDocUID must be a string", "pendingDocUID")

        new_doc_uid = doc_uid if doc_uid is not None else doc.doc_uid
        new_pending = pending_doc_uid if pending_doc_uid is not None else doc.pending_doc_uid
        if isinstance(new_doc_uid, str) and new_doc_uid == "":
            new_doc_uid = None
        if isinstance(new_pending, str) and new_pending == "":
            new_pending = None
        new_status = status if status is not None else doc.status

        if new_doc_uid and new_pending:
            return self._error(400, "DATA_INTEGRITY_VIOLATION",
                               "docUID and pendingDocUID are mutually exclusive", "docUID")
        if doc.content is not None and (new_doc_uid or new_pending):
            return self._error(400, "DATA_INTEGRITY_VIOLATION",
                               "A document with stored content cannot carry docUID/pendingDocUID", "docUID")
        if new_pending and doc.dms:
            return self._error(400, "DATA_INTEGRITY_VIOLATION",
                               "pendingDocUID cannot be set when dms is true", "pendingDocUID")
        if new_pending and new_status == "final":
            return self._error(400, "DATA_INTEGRITY_VIOLATION",
                               "A final document cannot carry a pendingDocUID", "pendingDocUID")

        if name is not None:
            doc.name = name.strip()
        if type is not None:
            doc.type = type
        if status is not None:
            doc.status = status
        if visibility is not None:
            doc.visibility = visibility
        doc.doc_uid = new_doc_uid
        doc.pending_doc_uid = new_pending
        return {"data": self._doc_full(doc)}

    # ---- note tools ----------------------------------------------------------

    @tool
    def create_note(self, claim_id: str, body: str, subject: Optional[str] = None,
                    topic: str = "general", confidential: bool = False,
                    security_type: Optional[str] = None, related_to: Optional[dict] = None,
                    tags: Optional[list] = None) -> dict:
        """Take a free-form file note on a claim.

        Args:
            claim_id: Parent claim resource id (cc:N).
            body: Note text; the only required field.
            subject: Optional note subject.
            topic: NoteTopicType code; defaults to general.
            confidential: Whether the note is confidential.
            security_type: NoteSecurityType code.
            related_to: Optional child object reference {id, type}.
            tags: Internal hidden ClaimTag list; defaults to empty.

        Returns:
            The created Note, or a refusal that leaves state unchanged.
        """
        claim = self._resolve_claim(claim_id)
        if claim is None:
            return self._error(400, "DATA_INTEGRITY_VIOLATION", "Invalid claim id", "claimId")
        if not isinstance(body, str) or not body.strip():
            return self._error(400, "MISSING_REQUIRED_FIELD", "body is required", "body")
        if subject is not None and not isinstance(subject, str):
            return self._error(400, "INVALID_CODE", "subject must be a string", "subject")
        if not isinstance(topic, str) or not self._code_exists("NoteTopicType", topic):
            return self._error(400, "INVALID_CODE", "topic is not a valid NoteTopicType code", "topic")
        if not isinstance(confidential, bool):
            return self._error(400, "INVALID_CODE", "confidential must be a boolean", "confidential")
        if security_type is not None:
            if not isinstance(security_type, str) or not self._code_exists("NoteSecurityType", security_type):
                return self._error(400, "INVALID_CODE", "securityType is not a valid NoteSecurityType code", "securityType")
        if related_to is not None:
            if not isinstance(related_to, dict) or not isinstance(related_to.get("id"), str) or not related_to.get("id") \
               or not isinstance(related_to.get("type"), str) or not related_to.get("type"):
                return self._error(400, "INVALID_CODE", "relatedTo must include id and type", "relatedTo")
        if tags is None:
            tags = []
        if not isinstance(tags, list):
            return self._error(400, "INVALID_CODE", "tags must be a list", "tags")
        for t in tags:
            if not self._tag_valid(t, "note"):
                return self._error(400, "INVALID_CODE", f"Tag {t} is not valid for notes", "tags")

        note_id = f"cc:{self.config.next_note_id}"
        self.config.next_note_id += 1
        author = claim.assigned_adjuster or self.config.users["demo_sample:1"]
        now = self._timestamp()
        note = Note(
            id=note_id, claim_id=claim.id, body=body.strip(), subject=subject,
            topic=topic, confidential=confidential, security_type=security_type,
            related_to=RelatedToRef(id=related_to["id"], type=related_to["type"]) if related_to else None,
            tags=[str(t) for t in tags],
            author=PersonRef(id=author.id, display_name=author.display_name),
            created_time=now, updated_time=now,
        )
        self.config.notes[note_id] = note
        return {"data": self._note_full(note)}

    @tool
    def list_notes(self, claim_id: str, include_body: bool = False, topic: Optional[str] = None,
                   tag: Optional[str] = None, author: Optional[str] = None) -> dict:
        """List a claim's file notes, optionally including bodies.

        Args:
            claim_id: Claim resource id (cc:N).
            include_body: When true, include note body in each result.
            topic: Filter by NoteTopicType code.
            tag: Filter by ClaimTag name.
            author: Filter by author user id.

        Returns:
            Note list (body omitted unless include_body is true).
        """
        claim = self._resolve_claim(claim_id)
        if claim is None:
            return self._error(400, "DATA_INTEGRITY_VIOLATION", "Invalid claim id", "claimId")
        if not isinstance(include_body, bool):
            return self._error(400, "INVALID_CODE", "includeBody must be a boolean", "includeBody")
        if topic is not None and not self._code_exists("NoteTopicType", topic):
            return self._error(400, "INVALID_CODE", "topic is not a valid NoteTopicType code", "topic")
        if tag is not None and not self._tag_valid(tag, "note"):
            return self._error(400, "INVALID_CODE", "tag is not a valid ClaimTag for notes", "tag")
        if author is not None and self._user(author) is None:
            return self._error(400, "INVALID_CODE", "author is not a valid user id", "author")

        notes = [n for n in self.config.notes.values() if n.claim_id == claim.id]
        if topic is not None:
            notes = [n for n in notes if n.topic == topic]
        if tag is not None:
            notes = [n for n in notes if tag in n.tags]
        if author is not None:
            notes = [n for n in notes if n.author and n.author.id == author]
        notes.sort(key=lambda n: self._note_key(n.id))
        return {"data": [self._note_list_item(n, include_body=include_body) for n in notes]}

    @tool
    def get_note(self, note_id: str) -> dict:
        """Retrieve one note with its full body text.

        Args:
            note_id: Note resource id (cc:N).

        Returns:
            The full Note, or 404 if not found.
        """
        if not isinstance(note_id, str):
            return self._not_found("Note")
        note = self.config.notes.get(note_id)
        if note is None:
            return self._not_found("Note")
        return {"data": self._note_full(note)}

    @tool
    def update_note(self, note_id: str, body: Optional[str] = None, subject: Optional[str] = None,
                    topic: Optional[str] = None, confidential: Optional[bool] = None,
                    tags: Optional[list] = None) -> dict:
        """Correct a file note and optionally replace its complete tag set.

        Args:
            note_id: Note resource id (cc:N) to update.
            body: New note body.
            subject: New note subject.
            topic: New NoteTopicType code.
            confidential: New confidential flag.
            tags: Complete replacement ClaimTag list.

        Returns:
            The updated Note, or a refusal that leaves state unchanged.
        """
        if not isinstance(note_id, str):
            return self._not_found("Note")
        note = self.config.notes.get(note_id)
        if note is None:
            return self._not_found("Note")
        if body is not None and (not isinstance(body, str) or not body.strip()):
            return self._error(400, "MISSING_REQUIRED_FIELD", "body must be a non-empty string", "body")
        if subject is not None and not isinstance(subject, str):
            return self._error(400, "INVALID_CODE", "subject must be a string", "subject")
        if topic is not None and not self._code_exists("NoteTopicType", topic):
            return self._error(400, "INVALID_CODE", "topic is not a valid NoteTopicType code", "topic")
        if confidential is not None and not isinstance(confidential, bool):
            return self._error(400, "INVALID_CODE", "confidential must be a boolean", "confidential")
        if tags is not None:
            if not isinstance(tags, list):
                return self._error(400, "INVALID_CODE", "tags must be a list", "tags")
            for t in tags:
                if not self._tag_valid(t, "note"):
                    return self._error(400, "INVALID_CODE", f"Tag {t} is not valid for notes", "tags")

        changed = False
        if body is not None and body.strip() != note.body:
            note.body = body.strip()
            changed = True
        if subject is not None and subject != note.subject:
            note.subject = subject
            changed = True
        if topic is not None and topic != note.topic:
            note.topic = topic
            changed = True
        if confidential is not None and confidential != note.confidential:
            note.confidential = confidential
            changed = True
        if tags is not None:
            new_tags = [str(t) for t in tags]
            if new_tags != note.tags:
                note.tags = new_tags
                changed = True
        if changed:
            note.updated_time = self._timestamp()
        return {"data": self._note_full(note)}

    # ---- tag tools -----------------------------------------------------------

    @tool
    def list_tags(self, scope: str = "all", search: Optional[str] = None) -> dict:
        """Browse the ClaimTag catalog with live usage counts.

        Args:
            scope: Filter by tag scope: claim, note, or all.
            search: Substring match on tag name.

        Returns:
            Tag catalog entries with computed usage counts.
        """
        if scope not in ("claim", "note", "all"):
            return self._error(400, "INVALID_CODE", "scope must be claim, note, or all", "scope")
        if search is not None and not isinstance(search, str):
            return self._error(400, "INVALID_CODE", "search must be a string", "search")
        result = []
        for name in sorted(self.config.tags.keys()):
            tag = self.config.tags[name]
            if scope != "all" and tag.scope != scope and tag.scope != "all":
                continue
            if search is not None and search.lower() not in name.lower():
                continue
            result.append({
                "name": tag.name,
                "scope": tag.scope,
                "description": tag.description,
                "usage_count": self._tag_usage(name),
            })
        return {"data": result}

    # ---- search tools ----------------------------------------------------------

    @tool
    def search_documents(self, query: Optional[str] = None, claim_number: Optional[str] = None,
                         claim_id: Optional[str] = None, type: Optional[str] = None,
                         status: Optional[str] = None, visibility: Optional[str] = None,
                         page_size: int = 25, page_number: int = 1) -> dict:
        """Keyword-search across claim files with filters and pagination.

        Args:
            query: Free-text keyword over document name/type.
            claim_number: Restrict search to one claim number.
            claim_id: Restrict search to one claim id.
            type: Filter by DocumentType code.
            status: Filter by DocumentStatusType code.
            visibility: Filter by public or private.
            page_size: Page size.
            page_number: One-based page number.

        Returns:
            Paginated document summaries plus total.
        """
        target_claim_ids = None
        if claim_id is not None:
            claim = self._resolve_claim(claim_id)
            if claim is None:
                return self._error(400, "DATA_INTEGRITY_VIOLATION", "Invalid claim id", "claimId")
            target_claim_ids = {claim.id}
        if claim_number is not None:
            claim = self._resolve_claim(claim_number)
            if claim is None:
                return self._error(400, "DATA_INTEGRITY_VIOLATION", "Invalid claim number", "claimNumber")
            target_claim_ids = (target_claim_ids or set()) | {claim.id}
        if type is not None and not self._code_exists("DocumentType", type):
            return self._error(400, "INVALID_CODE", "type is not a valid DocumentType code", "type")
        if status is not None and not self._code_exists("DocumentStatusType", status):
            return self._error(400, "INVALID_CODE", "status is not a valid DocumentStatusType code", "status")
        if visibility is not None and visibility not in ("public", "private"):
            return self._error(400, "INVALID_CODE", "visibility must be public or private", "visibility")
        if not isinstance(page_size, int) or page_size <= 0:
            return self._error(400, "INVALID_CODE", "pageSize must be a positive integer", "pageSize")
        if not isinstance(page_number, int) or page_number <= 0:
            return self._error(400, "INVALID_CODE", "pageNumber must be a positive integer", "pageNumber")
        if query is not None and not isinstance(query, str):
            return self._error(400, "INVALID_CODE", "query must be a string", "query")

        docs = list(self.config.documents.values())
        if target_claim_ids is not None:
            docs = [d for d in docs if d.claim_id in target_claim_ids]
        if type is not None:
            docs = [d for d in docs if d.type == type]
        if status is not None:
            docs = [d for d in docs if d.status == status]
        if visibility is not None:
            docs = [d for d in docs if d.visibility == visibility]
        if query:
            q = query.lower()
            docs = [d for d in docs
                    if q in d.name.lower() or q in d.type.lower() or q in self._doc_type(d.type)["name"].lower()]
        docs.sort(key=lambda d: self._doc_key(d.id))
        total = len(docs)
        start = (page_number - 1) * page_size
        page = docs[start:start + page_size]
        return {"data": [self._doc_summary(d, with_claim_number=True) for d in page], "total": total}

    @tool
    def search_notes(self, query: Optional[str] = None, claim_number: Optional[str] = None,
                     claim_id: Optional[str] = None, topic: Optional[str] = None,
                     tag: Optional[str] = None, author: Optional[str] = None,
                     page_size: int = 25, page_number: int = 1) -> dict:
        """Keyword-search across file notes with filters; returns snippets only.

        Args:
            query: Free-text keyword over note body/subject.
            claim_number: Restrict search to one claim number.
            claim_id: Restrict search to one claim id.
            topic: Filter by NoteTopicType code.
            tag: Filter by ClaimTag name.
            author: Filter by author user id.
            page_size: Page size.
            page_number: One-based page number.

        Returns:
            Paginated notes with body_snippet plus total.
        """
        target_claim_ids = None
        if claim_id is not None:
            claim = self._resolve_claim(claim_id)
            if claim is None:
                return self._error(400, "DATA_INTEGRITY_VIOLATION", "Invalid claim id", "claimId")
            target_claim_ids = {claim.id}
        if claim_number is not None:
            claim = self._resolve_claim(claim_number)
            if claim is None:
                return self._error(400, "DATA_INTEGRITY_VIOLATION", "Invalid claim number", "claimNumber")
            target_claim_ids = (target_claim_ids or set()) | {claim.id}
        if topic is not None and not self._code_exists("NoteTopicType", topic):
            return self._error(400, "INVALID_CODE", "topic is not a valid NoteTopicType code", "topic")
        if tag is not None and not self._tag_valid(tag, "note"):
            return self._error(400, "INVALID_CODE", "tag is not a valid ClaimTag for notes", "tag")
        if author is not None and self._user(author) is None:
            return self._error(400, "INVALID_CODE", "author is not a valid user id", "author")
        if not isinstance(page_size, int) or page_size <= 0:
            return self._error(400, "INVALID_CODE", "pageSize must be a positive integer", "pageSize")
        if not isinstance(page_number, int) or page_number <= 0:
            return self._error(400, "INVALID_CODE", "pageNumber must be a positive integer", "pageNumber")
        if query is not None and not isinstance(query, str):
            return self._error(400, "INVALID_CODE", "query must be a string", "query")

        notes = list(self.config.notes.values())
        if target_claim_ids is not None:
            notes = [n for n in notes if n.claim_id in target_claim_ids]
        if topic is not None:
            notes = [n for n in notes if n.topic == topic]
        if tag is not None:
            notes = [n for n in notes if tag in n.tags]
        if author is not None:
            notes = [n for n in notes if n.author and n.author.id == author]
        if query:
            q = query.lower()
            notes = [n for n in notes if q in n.body.lower() or (n.subject and q in n.subject.lower())]
        notes.sort(key=lambda n: self._note_key(n.id))
        total = len(notes)
        start = (page_number - 1) * page_size
        page = notes[start:start + page_size]
        data = []
        for n in page:
            claim = self.config.claims.get(n.claim_id)
            data.append({
                "id": n.id,
                "claim_id": n.claim_id,
                "claim_number": claim.claim_number if claim else None,
                "subject": n.subject,
                "topic": n.topic,
                "body_snippet": self._snippet(n.body, query),
                "tags": list(n.tags),
                "author": n.author.display_name if n.author else None,
                "created_time": n.created_time,
            })
        return {"data": data, "total": total}

    # ---- bulk tools -----------------------------------------------------------

    @tool
    def bulk_file_documents(self, claim_id: str, documents: list, default_visibility: str = "public") -> dict:
        """Bulk-file 1-100 documents to one claim in a single batch operation.

        Args:
            claim_id: Parent claim resource id (cc:N).
            documents: Array of 1-100 upload objects: {name, type, status?, content?, mime_type?, visibility?}.
            default_visibility: Visibility applied to items that do not specify one.

        Returns:
            Filed document references and per-item failures.
        """
        claim = self._resolve_claim(claim_id)
        if claim is None:
            return self._error(400, "DATA_INTEGRITY_VIOLATION", "Invalid claim id", "claimId")
        if not isinstance(documents, list) or not (1 <= len(documents) <= 100):
            return self._error(400, "INVALID_CODE", "documents must contain between 1 and 100 items", "documents")
        if default_visibility not in ("public", "private"):
            return self._error(400, "INVALID_CODE", "defaultVisibility must be public or private", "defaultVisibility")

        filed = []
        failures = []
        uploader = claim.assigned_adjuster or self.config.users["demo_sample:1"]
        for idx, item in enumerate(documents):
            if not isinstance(item, dict):
                failures.append({"index": idx, "name": "", "error_code": "INVALID_CODE",
                                 "message": "Document item must be an object"})
                continue
            name = item.get("name")
            dtype = item.get("type")
            status = item.get("status", "draft")
            content = item.get("content")
            mime_type = item.get("mime_type")
            visibility = item.get("visibility", default_visibility)
            error = self._validate_document_upload(name, dtype, status, content, mime_type, visibility)
            if error is not None:
                failures.append({"index": idx, "name": name if isinstance(name, str) else "",
                                 "error_code": error[0], "message": error[1]})
                continue
            doc_id = f"doc:11-{self.config.next_doc_seq}"
            self.config.next_doc_seq += 1
            doc = Document(
                id=doc_id, claim_id=claim.id, name=name.strip(), type=dtype, status=status,
                author=uploader.display_name,
                mime_type=mime_type if content is not None else None,
                content=content if content is not None else None,
                visibility=visibility, uploaded_date=self._timestamp(),
                uploaded_by=PersonRef(id=uploader.id, display_name=uploader.display_name),
                size_bytes=len(content) if content is not None else None,
            )
            self.config.documents[doc_id] = doc
            filed.append({"document_id": doc_id, "name": doc.name, "claim_id": claim.id})
        return {"data": {"filed": filed, "failures": failures}}

    @tool
    def bulk_update_documents(self, document_ids: list, updates: dict) -> dict:
        """Bulk-update document type, status, or visibility across a selected set.

        Args:
            document_ids: Document resource ids to update.
            updates: Object with optional type, status, and visibility fields.

        Returns:
            Updated document ids and per-item failures.
        """
        if not isinstance(document_ids, list) or len(document_ids) == 0:
            return self._error(400, "MISSING_REQUIRED_FIELD",
                               "documentIds must contain at least one document id", "documentIds")
        if not isinstance(updates, dict) or len(updates) == 0:
            return self._error(400, "MISSING_REQUIRED_FIELD",
                               "updates must contain at least one field", "updates")
        allowed_update_keys = {"type", "status", "visibility"}
        unknown_keys = [k for k in updates.keys() if k not in allowed_update_keys]
        if unknown_keys:
            return self._error(400, "INVALID_CODE",
                               f"Unsupported update field: {sorted(unknown_keys)[0]}", "updates")
        if "type" in updates and updates["type"] is not None and not self._code_exists("DocumentType", updates["type"]):
            return self._error(400, "INVALID_CODE", "type is not a valid DocumentType code", "type")
        if "status" in updates and updates["status"] is not None and not self._code_exists("DocumentStatusType", updates["status"]):
            return self._error(400, "INVALID_CODE", "status is not a valid DocumentStatusType code", "status")
        if "visibility" in updates and updates["visibility"] is not None and not isinstance(updates["visibility"], str):
            return self._error(400, "INVALID_CODE", "visibility must be public or private", "visibility")
        if "visibility" in updates and updates["visibility"] is not None and updates["visibility"] not in ("public", "private"):
            return self._error(400, "INVALID_CODE", "visibility must be public or private", "visibility")

        updated = []
        failures = []
        for doc_id in document_ids:
            if not isinstance(doc_id, str):
                failures.append({"document_id": doc_id, "error": "Document not found"})
                continue
            doc = self.config.documents.get(doc_id)
            if doc is None:
                failures.append({"document_id": doc_id, "error": "Document not found"})
                continue
            error = self._apply_document_update(doc, updates)
            if error is not None:
                failures.append({"document_id": doc_id, "error": error})
                continue
            updated.append(doc_id)
        return {"data": {"updated": updated, "failures": failures}}

    @tool
    def bulk_update_claims(self, claim_ids: list, updates: dict) -> dict:
        """Bulk-update assignee, tags, flag, or title across a selected set of claims.

        Args:
            claim_ids: Claim resource ids to update.
            updates: Object with optional assigned_adjuster, tags, flagged, and title fields.

        Returns:
            Updated claim ids and per-item failures.
        """
        if not isinstance(claim_ids, list) or len(claim_ids) == 0:
            return self._error(400, "MISSING_REQUIRED_FIELD",
                               "claimIds must contain at least one claim id", "claimIds")
        if not isinstance(updates, dict) or len(updates) == 0:
            return self._error(400, "MISSING_REQUIRED_FIELD",
                               "updates must contain at least one field", "updates")
        allowed_update_keys = {"assigned_adjuster", "tags", "flagged", "title"}
        unknown_keys = [k for k in updates.keys() if k not in allowed_update_keys]
        if unknown_keys:
            return self._error(400, "INVALID_CODE",
                               f"Unsupported update field: {sorted(unknown_keys)[0]}", "updates")
        if "assigned_adjuster" in updates and updates["assigned_adjuster"] is not None and self._user(updates["assigned_adjuster"]) is None:
            return self._error(400, "INVALID_CODE", "assignedAdjuster is not a valid user id", "assignedAdjuster")
        if "tags" in updates and updates["tags"] is not None and not isinstance(updates["tags"], list):
            return self._error(400, "INVALID_CODE", "tags must be a list", "tags")
        if "flagged" in updates and updates["flagged"] is not None and not isinstance(updates["flagged"], bool):
            return self._error(400, "INVALID_CODE", "flagged must be a boolean", "flagged")
        if "title" in updates and updates["title"] is not None and (not isinstance(updates["title"], str) or not updates["title"].strip()):
            return self._error(400, "MISSING_REQUIRED_FIELD", "title must be a non-empty string", "title")

        updated = []
        failures = []
        for claim_id in claim_ids:
            claim = self._resolve_claim(claim_id)
            if claim is None:
                failures.append({"claim_id": claim_id, "error": "Claim not found"})
                continue
            error = self._apply_claim_update(claim, updates)
            if error is not None:
                failures.append({"claim_id": claim_id, "error": error})
                continue
            updated.append(claim.id)
        return {"data": {"updated": updated, "failures": failures}}

    # ---- reference tools --------------------------------------------------------

    @tool
    def get_typelist(self, typelist_name: str, include_retired: bool = False) -> dict:
        """Retrieve reference typecode metadata for a recognized typelist.

        Args:
            typelist_name: Name of the typelist to retrieve.
            include_retired: When true, include retired typecodes.

        Returns:
            Typecode entries.
        """
        if not isinstance(include_retired, bool):
            return self._error(400, "INVALID_CODE", "includeRetired must be a boolean", "includeRetired")
        recognized = [
            "DocumentType", "DocumentStatusType", "NoteTopicType", "NoteSecurityType",
            "ClaimStatus", "ClaimClosedOutcomeType", "ClaimReopenedReason",
            "ClaimSearchNameSearchType", "LossType", "ClaimTag",
        ]
        if typelist_name not in recognized:
            return self._error(400, "INVALID_CODE", "typelistName is not a valid typelist", "typelistName")
        tl = self.config.typelists[typelist_name]
        codes = [c for c in tl.codes.values() if include_retired or not c.retired]
        codes.sort(key=lambda c: c.sort_order)
        data = [{
            "code": c.code,
            "name": c.name,
            "description": c.description,
            "priority": c.priority,
            "sortOrder": c.sort_order,
            "retired": c.retired,
        } for c in codes]
        return {"data": data}


TOOL_CLASS = ClaimsFile
