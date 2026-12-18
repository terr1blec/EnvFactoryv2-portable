"""DiscoveryMail - counsel-correspondence console for Harlow & Finch LLP.

Read-only mailbox member of the LegalDiscoveryHub ecosystem. It owns incoming
outside-counsel threads, senders, dates, thread references and bounded
folder-pointer metadata, and hands an opaque pointer plus effective date to
DiscoveryTree. It never resolves folders, versions or exhibits.
"""
from __future__ import annotations

import base64
import re
from datetime import date, datetime
from typing import Annotated, Dict, List, Literal, Optional, Tuple
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, field_validator

from src.utils.decorator import tool

MATTER_PATTERN = re.compile(r"^\d{4}-CV-\d{5}$")
DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")
DOMAIN_PATTERN = re.compile(
    r"^(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}$"
)
WILDCARD_CHARS = ("*", "?", "%")


def _check_instant(value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("must be a non-empty ISO-8601 instant such as 2026-07-16T15:05:00Z")
    try:
        _instant(value)
    except ValueError as exc:
        raise ValueError(
            "must be an ISO-8601 instant such as 2026-07-16T15:05:00Z"
        ) from exc
    return value


def _check_calendar_date(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("must be a YYYY-MM-DD calendar date string")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("must be a calendar date in YYYY-MM-DD form") from exc
    if parsed.isoformat() != value:
        raise ValueError("must be a calendar date in exact YYYY-MM-DD form")
    return value


def _instant(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


class MailAddress(BaseModel):
    name: str = Field(description="Display name exactly as observed.")
    address: str = Field(description="Exact email address exactly as observed.")


class MailRecipient(BaseModel):
    name: str = Field(description="Recipient display name.")
    address: str = Field(description="Recipient email address.")
    kind: Literal["TO", "CC"] = Field(description="Recipient kind, TO or CC.")


class BodyExcerpt(BaseModel):
    text: str = Field(description="Bounded body text, at most 2000 characters, cut at a word boundary.")
    truncated: bool = Field(description="True only when body content was omitted from the excerpt.")

    @field_validator("text")
    @classmethod
    def _bounded(cls, value: str) -> str:
        if len(value) > 2000:
            raise ValueError("body_excerpt.text must be at most 2000 characters")
        return value


class PointerDeclaration(BaseModel):
    pointer: str = Field(min_length=1, description="Opaque counsel pointer string, forwarded verbatim and case-preserved to DiscoveryTree.")
    pointer_type: Literal["FOLDER-POINTER"] = Field(description="The only pointer type minted by this console.")
    effective_date: str = Field(description="Calendar date counsel states the pointer is effective, YYYY-MM-DD.")
    declared_status: Literal["ACTIVE", "VOID", "WITHDRAWN"] = Field(description="Counsel's declared instruction state; not a folder or version status.")
    source: Literal["BODY", "ATTACHMENT"] = Field(description="Where the declaration was carried.")
    source_attachment_ref: Optional[str] = Field(description="Attachment ref of the pointer note when source is ATTACHMENT, else null.")
    stated_at: str = Field(description="ISO-8601 instant equal to the carrying message's sent_at.")

    @field_validator("effective_date")
    @classmethod
    def _date_ok(cls, value: str) -> str:
        return _check_calendar_date(value)

    @field_validator("stated_at")
    @classmethod
    def _stated_ok(cls, value: str) -> str:
        return _check_instant(value)


class AttachmentMetadata(BaseModel):
    attachment_ref: str = Field(description="Opaque exact attachment key, discoverable from a message read.")
    message_ref: str = Field(description="The exact message that owns this attachment.")
    name: str = Field(description="File name as observed.")
    content_type: str = Field(description="MIME content type; metadata only, never bytes.")
    size_bytes: int = Field(ge=0, description="Attachment size in bytes.")
    kind: Literal["POINTER-NOTE", "DOCUMENT", "IMAGE", "CALENDAR"] = Field(description="Attachment kind; only POINTER-NOTE exposes a pointer block.")
    is_inline: bool = Field(description="Whether the attachment is inline.")
    pointer_block: Optional[PointerDeclaration] = Field(description="Pointer declaration for a POINTER-NOTE, otherwise null.")


class CounselMessage(BaseModel):
    message_ref: str = Field(description="Opaque exact message key, discoverable from search or thread output.")
    internet_message_id: str = Field(description="RFC 5322 Message-ID header value.")
    thread_ref: str = Field(description="Opaque conversation key.")
    matter_number: str = Field(pattern=r"^\d{4}-CV-\d{5}$", description="Exact matter that owns this message; required on every read.")
    direction: Literal["INBOUND", "OUTBOUND"] = Field(description="Inbound counsel mail or filed outbound mail; drafts never exist here.")
    sender: MailAddress = Field(description="Sender name and address as observed.")
    recipients: List[MailRecipient] = Field(description="Recipients with TO or CC kind.")
    subject: str = Field(description="Verbatim subject line, prefixes included.")
    sent_at: str = Field(description="ISO-8601 instant the message was sent.")
    received_at: str = Field(description="ISO-8601 instant the mailbox received the message.")
    body_excerpt: BodyExcerpt = Field(description="Bounded body excerpt.")
    has_attachments: bool = Field(description="True when at least one attachment record belongs to the message.")
    attachment_count: int = Field(ge=0, le=10, description="Number of attachment records, at most 10.")
    in_reply_to: Optional[str] = Field(description="message_ref of the immediate parent, or null.")
    references: List[str] = Field(description="Parent message refs, oldest to newest, excluding this message.")
    supersedes: List[str] = Field(description="message_refs this message declares superseded or withdrawn.")
    superseded_by: Optional[str] = Field(description="message_ref that superseded or withdrew this message, or null.")
    instruction_status: Optional[Literal["ACTIVE", "VOID", "WITHDRAWN"]] = Field(description="Counsel instruction status, or null when the message carries no pointer.")
    status_changed_at: Optional[str] = Field(description="ISO-8601 instant the current status took effect, or null.")
    status_authority_ref: Optional[str] = Field(description="message_ref of the superseding or withdrawing message, or null.")
    cycle_code: Optional[str] = Field(description="Disclosure-cycle code stated by the message, or null.")
    pointer: Optional[PointerDeclaration] = Field(description="The single folder-pointer declaration carried by this message, or null.")

    @field_validator("sent_at", "received_at")
    @classmethod
    def _instants(cls, value: str) -> str:
        return _check_instant(value)


class MailboxedMatterFiling(BaseModel):
    matter_number: str = Field(pattern=r"^\d{4}-CV-\d{5}$", description="Exact public matter number.")
    caption_as_filed: str = Field(description="Caption exactly as counsel types it in subject lines and headers.")
    court_name: str = Field(description="Court display name; this console never emits court codes.")
    docket_number: str = Field(description="Docket number in this court's civil style.")
    outside_counsel_firm: str = Field(description="Outside-counsel firm display name.")
    outside_counsel_domains: List[str] = Field(description="Exact sender domains accepted for this filing.")
    cycle_codes_observed: List[str] = Field(description="Disclosure-cycle codes stated in this matter's correspondence.")


class CounselContact(BaseModel):
    name: str = Field(description="Contact display name.")
    address: str = Field(description="Exact email address.")
    organisation: str = Field(description="Organisation display name.")
    role: str = Field(description="Business role.")
    domain: str = Field(description="Exact domain used by the sender-domain filter.")


def _addr(name: str, address: str) -> Dict[str, str]:
    return {"name": name, "address": address}


def _recipient(name: str, address: str, kind: str) -> Dict[str, str]:
    return {"name": name, "address": address, "kind": kind}


def _seed_contacts() -> Dict[str, CounselContact]:
    rows = [
        ("margaret.osei@yarmouthbrant.com", "Margaret Osei", "Yarmouth Brant LLP", "outside counsel of record", "yarmouthbrant.com"),
        ("dana.whitcomb@yarmouthbrant.com", "Dana Whitcomb", "Yarmouth Brant LLP", "paralegal", "yarmouthbrant.com"),
        ("elena.ruiz@harlowfinch.com", "Elena Ruiz", "Harlow & Finch LLP", "litigation support analyst", "harlowfinch.com"),
        ("discovery-desk@harlowfinch.com", "Litigation Support Desk", "Harlow & Finch LLP", "shared litigation support desk", "harlowfinch.com"),
    ]
    return {
        address: CounselContact(name=name, address=address, organisation=org, role=role, domain=domain)
        for address, name, org, role, domain in rows
    }


def _seed_matters() -> Dict[str, MailboxedMatterFiling]:
    rows = [
        {
            "matter_number": "2026-CV-04187",
            "caption_as_filed": "Tessellate Systems, Inc. v. North Quarry Logistics LLC",
            "court_name": "Suffolk Superior Court",
            "docket_number": "2026-CV-04187",
            "outside_counsel_firm": "Yarmouth Brant LLP",
            "outside_counsel_domains": ["yarmouthbrant.com"],
            "cycle_codes_observed": ["SUPP-2026-07"],
        },
        {
            "matter_number": "2026-CV-04178",
            "caption_as_filed": "Tessellate Systems, Inc. v. Quarry North Holdings LLC",
            "court_name": "Suffolk Superior Court",
            "docket_number": "2026-CV-04178",
            "outside_counsel_firm": "Yarmouth Brant LLP",
            "outside_counsel_domains": ["yarmouthbrant.com"],
            "cycle_codes_observed": ["SUPP-2026-07"],
        },
    ]
    return {row["matter_number"]: MailboxedMatterFiling(**row) for row in rows}


def _pointer(pointer, effective_date, declared_status, source, source_attachment_ref, stated_at):
    return {
        "pointer": pointer,
        "pointer_type": "FOLDER-POINTER",
        "effective_date": effective_date,
        "declared_status": declared_status,
        "source": source,
        "source_attachment_ref": source_attachment_ref,
        "stated_at": stated_at,
    }


def _seed_attachments() -> Dict[str, AttachmentMetadata]:
    rows = [
        {
            "attachment_ref": "ATT-04187-0003-1",
            "message_ref": "MSG-04187-0003",
            "name": "SUPP-2026-07-pointer.txt",
            "content_type": "text/plain",
            "size_bytes": 412,
            "kind": "POINTER-NOTE",
            "is_inline": False,
            "pointer_block": _pointer(
                "CF-BOS-2026-04187-CTR-E", "2026-07-16", "ACTIVE", "ATTACHMENT",
                "ATT-04187-0003-1", "2026-07-16T15:04:00Z",
            ),
        },
        {
            "attachment_ref": "ATT-04187-0005-1",
            "message_ref": "MSG-04187-0005",
            "name": "SUPP-2026-07-review-set-index.pdf",
            "content_type": "application/pdf",
            "size_bytes": 184320,
            "kind": "DOCUMENT",
            "is_inline": False,
            "pointer_block": None,
        },
    ]
    return {row["attachment_ref"]: AttachmentMetadata(**row) for row in rows}


def _seed_messages() -> Dict[str, CounselMessage]:
    osei = _addr("Margaret Osei", "margaret.osei@yarmouthbrant.com")
    whitcomb = _addr("Dana Whitcomb", "dana.whitcomb@yarmouthbrant.com")
    ruiz = _addr("Elena Ruiz", "elena.ruiz@harlowfinch.com")
    desk_cc = _recipient("Litigation Support Desk", "discovery-desk@harlowfinch.com", "CC")
    ruiz_to = _recipient("Elena Ruiz", "elena.ruiz@harlowfinch.com", "TO")
    osei_to = _recipient("Margaret Osei", "margaret.osei@yarmouthbrant.com", "TO")

    rows = [
        {
            "message_ref": "MSG-04187-0001",
            "internet_message_id": "<20260706T131200Z.a0706m1@yarmouthbrant.com>",
            "thread_ref": "THR-A-0706",
            "matter_number": "2026-CV-04187",
            "direction": "INBOUND",
            "sender": osei,
            "recipients": [ruiz_to, desk_cc],
            "subject": "Tessellate v. North Quarry \u2014 SUPP-2026-07 contract exhibit production",
            "sent_at": "2026-07-06T13:12:00Z",
            "received_at": "2026-07-06T13:12:00Z",
            "body_excerpt": {
                "text": "Counsel will produce the contract exhibit set for the SUPP-2026-07 supplemental disclosure. The outside-counsel production remains due 22 July 2026. A folder pointer for the contract file will follow separately.",
                "truncated": False,
            },
            "has_attachments": False,
            "attachment_count": 0,
            "in_reply_to": None,
            "references": [],
            "supersedes": [],
            "superseded_by": None,
            "instruction_status": None,
            "status_changed_at": None,
            "status_authority_ref": None,
            "cycle_code": "SUPP-2026-07",
            "pointer": None,
        },
        {
            "message_ref": "MSG-04187-0002",
            "internet_message_id": "<20260708T141500Z.a0706m2@harlowfinch.com>",
            "thread_ref": "THR-A-0706",
            "matter_number": "2026-CV-04187",
            "direction": "OUTBOUND",
            "sender": ruiz,
            "recipients": [osei_to, desk_cc],
            "subject": "RE: Tessellate v. North Quarry \u2014 SUPP-2026-07 contract exhibit production",
            "sent_at": "2026-07-08T14:15:00Z",
            "received_at": "2026-07-08T14:15:00Z",
            "body_excerpt": {
                "text": "Thank you. Please send the exact folder pointer and its effective date so we can pull the effective attachment for the supplemental production; the disclosure register holds the pointer effective date on the record.",
                "truncated": False,
            },
            "has_attachments": False,
            "attachment_count": 0,
            "in_reply_to": "MSG-04187-0001",
            "references": ["MSG-04187-0001"],
            "supersedes": [],
            "superseded_by": None,
            "instruction_status": None,
            "status_changed_at": None,
            "status_authority_ref": None,
            "cycle_code": "SUPP-2026-07",
            "pointer": None,
        },
        {
            "message_ref": "MSG-04187-0003",
            "internet_message_id": "<20260716T150400Z.a0706m3@yarmouthbrant.com>",
            "thread_ref": "THR-A-0706",
            "matter_number": "2026-CV-04187",
            "direction": "INBOUND",
            "sender": osei,
            "recipients": [ruiz_to, desk_cc],
            "subject": "RE: Tessellate v. North Quarry \u2014 SUPP-2026-07 contract exhibit production",
            "sent_at": "2026-07-16T15:04:00Z",
            "received_at": "2026-07-16T15:05:00Z",
            "body_excerpt": {
                "text": "The 9 July note is void; please disregard it. Use the folder pointer in the attached pointer note, effective 16 July 2026. The outside-counsel production for SUPP-2026-07 remains due 22 July 2026.",
                "truncated": False,
            },
            "has_attachments": True,
            "attachment_count": 1,
            "in_reply_to": "MSG-04187-0001",
            "references": ["MSG-04187-0001", "MSG-04187-0002"],
            "supersedes": ["MSG-04187-0004"],
            "superseded_by": None,
            "instruction_status": "ACTIVE",
            "status_changed_at": "2026-07-16T15:04:00Z",
            "status_authority_ref": None,
            "cycle_code": "SUPP-2026-07",
            "pointer": _pointer(
                "CF-BOS-2026-04187-CTR-E", "2026-07-16", "ACTIVE", "ATTACHMENT",
                "ATT-04187-0003-1", "2026-07-16T15:04:00Z",
            ),
        },
        {
            "message_ref": "MSG-04187-0004",
            "internet_message_id": "<20260709T204000Z.a0709m1@yarmouthbrant.com>",
            "thread_ref": "THR-A-0709",
            "matter_number": "2026-CV-04187",
            "direction": "INBOUND",
            "sender": osei,
            "recipients": [ruiz_to],
            "subject": "Contract file pointer (draft) \u2014 SUPP-2026-07",
            "sent_at": "2026-07-09T20:40:00Z",
            "received_at": "2026-07-09T20:40:00Z",
            "body_excerpt": {
                "text": "Draft folder pointer for the supplemental production: CF-BOS-2026-04187-CTR-D, effective 9 July 2026. This note is a draft for confirmation and should not be relied on until counsel confirms it.",
                "truncated": False,
            },
            "has_attachments": False,
            "attachment_count": 0,
            "in_reply_to": None,
            "references": [],
            "supersedes": [],
            "superseded_by": "MSG-04187-0003",
            "instruction_status": "VOID",
            "status_changed_at": "2026-07-16T15:04:00Z",
            "status_authority_ref": "MSG-04187-0003",
            "cycle_code": "SUPP-2026-07",
            "pointer": _pointer(
                "CF-BOS-2026-04187-CTR-D", "2026-07-09", "VOID", "BODY", None,
                "2026-07-09T20:40:00Z",
            ),
        },
        {
            "message_ref": "MSG-04187-0005",
            "internet_message_id": "<20260714T125200Z.a0714m1@yarmouthbrant.com>",
            "thread_ref": "THR-A-0714",
            "matter_number": "2026-CV-04187",
            "direction": "INBOUND",
            "sender": whitcomb,
            "recipients": [ruiz_to, desk_cc],
            "subject": "SUPP-2026-07 production logistics",
            "sent_at": "2026-07-14T12:52:00Z",
            "received_at": "2026-07-14T12:52:00Z",
            "body_excerpt": {
                "text": "Production logistics for SUPP-2026-07: the review set index is attached as metadata only. Please confirm the Bates range once the effective attachment has been pulled from the contract folder.",
                "truncated": False,
            },
            "has_attachments": True,
            "attachment_count": 1,
            "in_reply_to": None,
            "references": [],
            "supersedes": [],
            "superseded_by": None,
            "instruction_status": None,
            "status_changed_at": None,
            "status_authority_ref": None,
            "cycle_code": "SUPP-2026-07",
            "pointer": None,
        },
        {
            "message_ref": "MSG-04187-0006",
            "internet_message_id": "<20251114T190000Z.a1125m1@yarmouthbrant.com>",
            "thread_ref": "THR-A-1125",
            "matter_number": "2026-CV-04187",
            "direction": "INBOUND",
            "sender": osei,
            "recipients": [ruiz_to],
            "subject": "Tessellate contract file reference (2025)",
            "sent_at": "2025-11-14T19:00:00Z",
            "received_at": "2025-11-14T19:02:00Z",
            "body_excerpt": {
                "text": "Pre-suit contract file reference for the Tessellate matter: PTR-TSQ-2025-02, effective 3 February 2025. This reference is held for the earlier engagement file.",
                "truncated": False,
            },
            "has_attachments": False,
            "attachment_count": 0,
            "in_reply_to": None,
            "references": [],
            "supersedes": [],
            "superseded_by": "MSG-04187-0007",
            "instruction_status": "WITHDRAWN",
            "status_changed_at": "2025-12-02T15:40:00Z",
            "status_authority_ref": "MSG-04187-0007",
            "cycle_code": None,
            "pointer": _pointer(
                "PTR-TSQ-2025-02", "2025-02-03", "WITHDRAWN", "BODY", None,
                "2025-11-14T19:00:00Z",
            ),
        },
        {
            "message_ref": "MSG-04187-0007",
            "internet_message_id": "<20251202T153800Z.a1125m2@yarmouthbrant.com>",
            "thread_ref": "THR-A-1125",
            "matter_number": "2026-CV-04187",
            "direction": "INBOUND",
            "sender": osei,
            "recipients": [ruiz_to],
            "subject": "RE: Tessellate contract file reference (2025)",
            "sent_at": "2025-12-02T15:38:00Z",
            "received_at": "2025-12-02T15:40:00Z",
            "body_excerpt": {
                "text": "The 14 November 2025 contract file reference is withdrawn and should not be used for the current disclosure cycle. No replacement pointer is provided in this withdrawal.",
                "truncated": False,
            },
            "has_attachments": False,
            "attachment_count": 0,
            "in_reply_to": "MSG-04187-0006",
            "references": ["MSG-04187-0006"],
            "supersedes": ["MSG-04187-0006"],
            "superseded_by": None,
            "instruction_status": None,
            "status_changed_at": None,
            "status_authority_ref": None,
            "cycle_code": None,
            "pointer": None,
        },
        {
            "message_ref": "MSG-04178-0001",
            "internet_message_id": "<20260710T133100Z.b0715m1@yarmouthbrant.com>",
            "thread_ref": "THR-B-0715",
            "matter_number": "2026-CV-04178",
            "direction": "INBOUND",
            "sender": osei,
            "recipients": [ruiz_to],
            "subject": "Tessellate v. Quarry North Holdings \u2014 SUPP-2026-07 contract exhibit production",
            "sent_at": "2026-07-10T13:31:00Z",
            "received_at": "2026-07-10T13:31:00Z",
            "body_excerpt": {
                "text": "Counsel will produce the contract exhibit set for the SUPP-2026-07 supplemental disclosure in Tessellate Systems, Inc. v. Quarry North Holdings LLC. A folder pointer will follow.",
                "truncated": False,
            },
            "has_attachments": False,
            "attachment_count": 0,
            "in_reply_to": None,
            "references": [],
            "supersedes": [],
            "superseded_by": None,
            "instruction_status": None,
            "status_changed_at": None,
            "status_authority_ref": None,
            "cycle_code": "SUPP-2026-07",
            "pointer": None,
        },
        {
            "message_ref": "MSG-04178-0002",
            "internet_message_id": "<20260713T140500Z.b0715m2@harlowfinch.com>",
            "thread_ref": "THR-B-0715",
            "matter_number": "2026-CV-04178",
            "direction": "OUTBOUND",
            "sender": ruiz,
            "recipients": [osei_to],
            "subject": "RE: Tessellate v. Quarry North Holdings \u2014 SUPP-2026-07 contract exhibit production",
            "sent_at": "2026-07-13T14:05:00Z",
            "received_at": "2026-07-13T14:05:00Z",
            "body_excerpt": {
                "text": "Please send the exact folder pointer and its effective date for the Quarry North Holdings matter so we can pull the effective attachment.",
                "truncated": False,
            },
            "has_attachments": False,
            "attachment_count": 0,
            "in_reply_to": "MSG-04178-0001",
            "references": ["MSG-04178-0001"],
            "supersedes": [],
            "superseded_by": None,
            "instruction_status": None,
            "status_changed_at": None,
            "status_authority_ref": None,
            "cycle_code": "SUPP-2026-07",
            "pointer": None,
        },
        {
            "message_ref": "MSG-04178-0003",
            "internet_message_id": "<20260715T133000Z.b0715m3@yarmouthbrant.com>",
            "thread_ref": "THR-B-0715",
            "matter_number": "2026-CV-04178",
            "direction": "INBOUND",
            "sender": osei,
            "recipients": [ruiz_to],
            "subject": "RE: Tessellate v. Quarry North Holdings \u2014 SUPP-2026-07 contract exhibit production",
            "sent_at": "2026-07-15T13:30:00Z",
            "received_at": "2026-07-15T13:31:00Z",
            "body_excerpt": {
                "text": "Folder pointer for the supplemental production: CF-BOS-2026-04178-CTR-E, effective 15 July 2026. This is the current pointer for this matter only.",
                "truncated": False,
            },
            "has_attachments": False,
            "attachment_count": 0,
            "in_reply_to": "MSG-04178-0001",
            "references": ["MSG-04178-0001", "MSG-04178-0002"],
            "supersedes": [],
            "superseded_by": None,
            "instruction_status": "ACTIVE",
            "status_changed_at": "2026-07-15T13:30:00Z",
            "status_authority_ref": None,
            "cycle_code": "SUPP-2026-07",
            "pointer": _pointer(
                "CF-BOS-2026-04178-CTR-E", "2026-07-15", "ACTIVE", "BODY", None,
                "2026-07-15T13:30:00Z",
            ),
        },
    ]
    return {row["message_ref"]: CounselMessage(**row) for row in rows}


class DiscoveryMailState(BaseModel):
    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="ISO-8601 instant the mailbox console treats as now.")
    time_zone: str = Field(default="America/New_York", description="IANA time zone used to bucket and window received dates.")
    matters: Dict[str, MailboxedMatterFiling] = Field(default_factory=_seed_matters, description="Mailboxed matter filings keyed by exact matter number.")
    messages: Dict[str, CounselMessage] = Field(default_factory=_seed_messages, description="Counsel messages keyed by message_ref.")
    attachments: Dict[str, AttachmentMetadata] = Field(default_factory=_seed_attachments, description="Bounded attachment descriptors keyed by attachment_ref.")
    contacts: Dict[str, CounselContact] = Field(default_factory=_seed_contacts, description="Static counsel and staff contacts keyed by email address.")

    @field_validator("current_time")
    @classmethod
    def _clock(cls, value: str) -> str:
        return _check_instant(value)


DATABASE_SCHEMA = [
    MailAddress,
    MailRecipient,
    BodyExcerpt,
    PointerDeclaration,
    AttachmentMetadata,
    CounselMessage,
    MailboxedMatterFiling,
    CounselContact,
    DiscoveryMailState,
]

AUTHORING_POLICY = {
    "seed": ["/matters", "/messages", "/attachments", "/contacts", "/time_zone"],
    "advance": ["/messages", "/attachments"],
    "protected": [
        "/messages/*/message_ref",
        "/messages/*/matter_number",
        "/messages/*/internet_message_id",
        "/attachments/*/attachment_ref",
        "/attachments/*/message_ref",
        "/matters/*/matter_number",
    ],
    "collections": {
        "/matters": {"key": "matter_number"},
        "/messages": {"key": "message_ref"},
        "/attachments": {"key": "attachment_ref"},
        "/contacts": {"key": "address"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate DiscoveryMail domain invariants for Seed and Advance authors."""
    state = DiscoveryMailState(**after)
    if mode == "advance" and before:
        prior = DiscoveryMailState(**before)
        for ref, message in state.messages.items():
            old = prior.messages.get(ref)
            if old is None:
                continue
            for field_name in ("matter_number", "direction", "thread_ref", "sent_at", "received_at", "subject"):
                if getattr(old, field_name) != getattr(message, field_name):
                    raise ValueError(
                        f"messages['{ref}'].{field_name} is committed delivery history and cannot be rewritten; "
                        f"author a later message instead of changing '{getattr(old, field_name)}'"
                    )
            if old.sender.address != message.sender.address:
                raise ValueError(
                    f"messages['{ref}'].sender.address is committed delivery history and cannot be rewritten"
                )
    for ref, message in state.messages.items():
        if ref != message.message_ref:
            raise ValueError(
                f"messages['{ref}'] must be keyed by its message_ref; use key '{message.message_ref}'"
            )
        if message.matter_number not in state.matters:
            raise ValueError(
                f"messages['{ref}'].matter_number '{message.matter_number}' is not a mailboxed matter; "
                f"use one of {sorted(state.matters)}"
            )
        links = [message.in_reply_to, message.superseded_by, *message.references, *message.supersedes]
        for linked in links:
            if linked is None:
                continue
            other = state.messages.get(linked)
            if other is None:
                raise ValueError(
                    f"messages['{ref}'] links to unknown message '{linked}'; author that message first"
                )
            if other.matter_number != message.matter_number:
                raise ValueError(
                    f"messages['{ref}'] links to '{linked}' in matter '{other.matter_number}'; "
                    f"cross-matter links are refused, use a '{message.matter_number}' message"
                )
        owned = [a for a in state.attachments.values() if a.message_ref == ref]
        if len(owned) != message.attachment_count:
            raise ValueError(
                f"messages['{ref}'].attachment_count is {message.attachment_count} but "
                f"{len(owned)} attachment records are filed for it"
            )
        if message.has_attachments != (len(owned) > 0):
            raise ValueError(
                f"messages['{ref}'].has_attachments must be {len(owned) > 0} to match its filed attachments"
            )
        if message.pointer is None and message.instruction_status is not None:
            raise ValueError(
                f"messages['{ref}'].instruction_status must be null when the message carries no pointer"
            )
        if message.pointer is not None:
            if message.instruction_status is None:
                raise ValueError(
                    f"messages['{ref}'].instruction_status must be ACTIVE, VOID or WITHDRAWN when a pointer is declared"
                )
            if message.pointer.declared_status != message.instruction_status:
                raise ValueError(
                    f"messages['{ref}'].pointer.declared_status must equal instruction_status "
                    f"'{message.instruction_status}'"
                )
            if message.pointer.source == "ATTACHMENT":
                carrier = state.attachments.get(message.pointer.source_attachment_ref or "")
                if carrier is None or carrier.message_ref != ref or carrier.kind != "POINTER-NOTE":
                    raise ValueError(
                        f"messages['{ref}'].pointer.source_attachment_ref must name a POINTER-NOTE "
                        f"attachment filed on that message"
                    )
            elif message.pointer.source_attachment_ref is not None:
                raise ValueError(
                    f"messages['{ref}'].pointer.source_attachment_ref must be null when source is BODY"
                )
    for aref, attachment in state.attachments.items():
        if aref != attachment.attachment_ref:
            raise ValueError(
                f"attachments['{aref}'] must be keyed by its attachment_ref; use key '{attachment.attachment_ref}'"
            )
        if attachment.message_ref not in state.messages:
            raise ValueError(
                f"attachments['{aref}'].message_ref '{attachment.message_ref}' is not a retained message"
            )
        if attachment.pointer_block is not None and attachment.kind != "POINTER-NOTE":
            raise ValueError(
                f"attachments['{aref}'] kind '{attachment.kind}' cannot carry a pointer_block; "
                f"only POINTER-NOTE attachments do"
            )
    thread_matter: Dict[str, str] = {}
    for message in state.messages.values():
        known = thread_matter.setdefault(message.thread_ref, message.matter_number)
        if known != message.matter_number:
            raise ValueError(
                f"thread '{message.thread_ref}' mixes matters '{known}' and '{message.matter_number}'; "
                f"one thread belongs to one matter"
            )
    active: Dict[Tuple[str, Optional[str]], str] = {}
    for message in state.messages.values():
        if message.instruction_status != "ACTIVE":
            continue
        key = (message.matter_number, message.cycle_code)
        if key in active:
            raise ValueError(
                f"messages['{message.message_ref}'] would be a second ACTIVE instruction for matter "
                f"'{key[0]}' cycle '{key[1]}'; '{active[key]}' is already ACTIVE"
            )
        active[key] = message.message_ref
    for message in state.messages.values():
        if message.instruction_status in ("VOID", "WITHDRAWN"):
            authority = state.messages.get(message.status_authority_ref or "")
            if authority is None:
                raise ValueError(
                    f"messages['{message.message_ref}'].status_authority_ref must name the superseding or "
                    f"withdrawing message"
                )
            if message.message_ref not in authority.supersedes:
                raise ValueError(
                    f"messages['{message.message_ref}'] is {message.instruction_status} but "
                    f"'{authority.message_ref}' does not declare it in supersedes"
                )
            if message.superseded_by != authority.message_ref:
                raise ValueError(
                    f"messages['{message.message_ref}'].superseded_by must be '{authority.message_ref}'"
                )
            if _instant(message.status_changed_at or "0001-01-01T00:00:00Z") not in (
                _instant(authority.sent_at),
                _instant(authority.received_at),
            ):
                raise ValueError(
                    f"messages['{message.message_ref}'].status_changed_at must fall on the authority's "
                    f"dispatch, either '{authority.sent_at}' or '{authority.received_at}'"
                )


class DiscoveryMail:
    """Counsel-correspondence console used by litigation support analyst Elena Ruiz."""

    def __init__(self, config: dict):
        self.config = DiscoveryMailState(**config)

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _error(code: str, message: str, field: str) -> dict:
        return {"error": {"code": code, "message": message, "field": field}}

    @staticmethod
    def _malformed_ref(value, field: str) -> bool:
        if not isinstance(value, str):
            return True
        text = value.strip()
        if not text or text != value:
            return True
        return any(char in text for char in WILDCARD_CHARS)

    def _resolve_matter(self, matter_number) -> Tuple[Optional[MailboxedMatterFiling], Optional[dict]]:
        if not isinstance(matter_number, str) or not matter_number.strip() or matter_number != matter_number.strip():
            return None, self._error(
                "INVALID-MATTER-NUMBER",
                "An exact matter number in YYYY-CV-NNNNN form is required; blanks, wildcards and partial numbers are refused.",
                "matter_number",
            )
        if any(char in matter_number for char in WILDCARD_CHARS) or not MATTER_PATTERN.match(matter_number):
            return None, self._error(
                "INVALID-MATTER-NUMBER",
                "An exact matter number in YYYY-CV-NNNNN form is required; blanks, wildcards and partial numbers are refused.",
                "matter_number",
            )
        filing = self.config.matters.get(matter_number)
        if filing is None:
            return None, self._error(
                "MATTER-NOT-MAILBOXED",
                "The matter number is not present in this mailbox.",
                "matter_number",
            )
        return filing, None

    def _resolve_message(self, message_ref, matter_number) -> Tuple[Optional[CounselMessage], Optional[dict]]:
        if self._malformed_ref(message_ref, "message_ref"):
            return None, self._error(
                "INVALID-MESSAGE-REF",
                "An exact message reference discovered from search or thread output is required; blanks and wildcards are refused.",
                "message_ref",
            )
        message = self.config.messages.get(message_ref)
        if message is None or message.matter_number != matter_number:
            return None, self._error(
                "MESSAGE-NOT-IN-MATTER",
                "The message reference does not belong to the supplied matter.",
                "message_ref",
            )
        return message, None

    def _local_date(self, instant: str) -> date:
        tz = ZoneInfo(self.config.time_zone)
        return _instant(instant).astimezone(tz).date()

    def _local_period(self, instant: str) -> str:
        return self._local_date(instant).isoformat()[:7]

    @staticmethod
    def _domain_of(address: str) -> str:
        return address.rsplit("@", 1)[-1].lower()

    @staticmethod
    def _address_payload(address: MailAddress) -> dict:
        return {"name": address.name, "address": address.address}

    @staticmethod
    def _pointer_payload(pointer: Optional[PointerDeclaration]) -> Optional[dict]:
        if pointer is None:
            return None
        return {
            "pointer": pointer.pointer,
            "pointer_type": pointer.pointer_type,
            "effective_date": pointer.effective_date,
            "declared_status": pointer.declared_status,
            "source": pointer.source,
            "source_attachment_ref": pointer.source_attachment_ref,
            "stated_at": pointer.stated_at,
        }

    def _messages_for(self, matter_number: str) -> List[CounselMessage]:
        return [m for m in self.config.messages.values() if m.matter_number == matter_number]

    def _attachments_for(self, message_ref: str) -> List[AttachmentMetadata]:
        owned = [a for a in self.config.attachments.values() if a.message_ref == message_ref]
        return sorted(owned, key=lambda a: a.attachment_ref)

    @staticmethod
    def _normalize_subject(subject: str) -> str:
        text = subject.strip()
        while True:
            head, sep, tail = text.partition(":")
            if sep and head.strip().upper() in ("RE", "FW", "FWD"):
                text = tail.strip()
                continue
            return text

    @staticmethod
    def _encode_cursor(matter_number: str, offset: int) -> str:
        raw = f"page|{matter_number}|{offset}".encode("utf-8")
        return base64.urlsafe_b64encode(raw).decode("ascii")

    def _decode_cursor(self, cursor: str, matter_number: str) -> Tuple[Optional[int], Optional[dict]]:
        try:
            raw = base64.urlsafe_b64decode(cursor.encode("ascii")).decode("utf-8")
            tag, scope, offset = raw.split("|")
            if tag != "page" or scope != matter_number:
                raise ValueError
            value = int(offset)
            if value < 0:
                raise ValueError
        except Exception:
            return None, self._error(
                "INVALID-CURSOR",
                "The cursor is not valid for this matter's correspondence search; repeat the search without a cursor for the first page.",
                "cursor",
            )
        return value, None

    # -------------------------------------------------------------- public tools
    @tool
    def get_matter_correspondence_profile(
        self,
        matter_number: Annotated[
            str,
            Field(description="Exact public matter number in YYYY-CV-NNNNN form, such as 2026-CV-04187; wildcards, blanks and partial numbers are refused."),
        ],
    ) -> dict:
        """Resolve one exact matter number to this mailbox's filing view of the matter.

        Confirms the caption as filed, court name, docket number, outside-counsel firm and
        accepted sender domains, the disclosure cycles observed in correspondence, the
        retained mailbox window and message counts. Use it to separate similarly numbered
        matters before any correspondence lookup. It does not resolve folders or exhibits
        and changes no state.

        Args:
            matter_number: Exact public matter number in YYYY-CV-NNNNN form.

        Returns:
            A `matter` object with matter_number, caption_as_filed, court_name, docket_number,
            outside_counsel_firm, outside_counsel_domains, cycle_codes_observed, mailbox_window
            (earliest_received, latest_received) and counts (inbound, outbound, messages, threads).
        """
        filing, error = self._resolve_matter(matter_number)
        if error:
            return error
        messages = self._messages_for(filing.matter_number)
        threads = sorted({m.thread_ref for m in messages})
        inbound = sum(1 for m in messages if m.direction == "INBOUND")
        outbound = sum(1 for m in messages if m.direction == "OUTBOUND")
        window: Dict[str, Optional[str]] = {"earliest_received": None, "latest_received": None}
        if messages:
            window["earliest_received"] = min(messages, key=lambda m: (_instant(m.received_at), m.message_ref)).received_at
            window["latest_received"] = max(messages, key=lambda m: (_instant(m.received_at), m.message_ref)).received_at
        return {
            "matter": {
                "matter_number": filing.matter_number,
                "caption_as_filed": filing.caption_as_filed,
                "court_name": filing.court_name,
                "docket_number": filing.docket_number,
                "outside_counsel_firm": filing.outside_counsel_firm,
                "outside_counsel_domains": list(filing.outside_counsel_domains),
                "cycle_codes_observed": list(filing.cycle_codes_observed),
                "mailbox_window": window,
                "counts": {
                    "inbound": inbound,
                    "outbound": outbound,
                    "messages": len(messages),
                    "threads": len(threads),
                },
            }
        }

    @tool
    def list_correspondence_periods(
        self,
        matter_number: Annotated[
            str,
            Field(description="Exact public matter number in YYYY-CV-NNNNN form; no wildcard, blank or partial lookup."),
        ],
    ) -> dict:
        """List a bounded year-month activity index for one exact mailboxed matter.

        Shows which correspondence periods exist, including retained older periods, with
        direction counts, exact sender domains and earliest/latest instants per month. It
        never returns subjects, message or thread references, bodies, attachments or pointer
        values, and changes no state.

        Args:
            matter_number: Exact public matter number in YYYY-CV-NNNNN form.

        Returns:
            `matter_number`, `bucket_count` and `buckets` ordered by period descending, each with
            period (YYYY-MM), inbound_count, outbound_count, sender_domains, earliest_received
            and latest_received; at most 36 buckets are returned.
        """
        filing, error = self._resolve_matter(matter_number)
        if error:
            return error
        grouped: Dict[str, List[CounselMessage]] = {}
        for message in self._messages_for(filing.matter_number):
            grouped.setdefault(self._local_period(message.received_at), []).append(message)
        buckets: List[dict] = []
        for period in sorted(grouped, reverse=True)[:36]:
            rows = grouped[period]
            domains = sorted({self._domain_of(m.sender.address) for m in rows})
            buckets.append(
                {
                    "period": period,
                    "inbound_count": sum(1 for m in rows if m.direction == "INBOUND"),
                    "outbound_count": sum(1 for m in rows if m.direction == "OUTBOUND"),
                    "sender_domains": domains,
                    "earliest_received": min(rows, key=lambda m: (_instant(m.received_at), m.message_ref)).received_at,
                    "latest_received": max(rows, key=lambda m: (_instant(m.received_at), m.message_ref)).received_at,
                }
            )
        return {
            "matter_number": filing.matter_number,
            "buckets": buckets,
            "bucket_count": len(buckets),
        }

    @tool
    def search_counsel_correspondence(
        self,
        matter_number: Annotated[
            str,
            Field(description="Exact public matter number in YYYY-CV-NNNNN form; required and never replaced by a caption or wildcard."),
        ],
        received_from: Annotated[
            str,
            Field(json_schema_extra={"format": "date"}, description="Inclusive start calendar date in America/New_York for received_at filtering, in YYYY-MM-DD form."),
        ],
        received_to: Annotated[
            str,
            Field(json_schema_extra={"format": "date"}, description="Inclusive end calendar date in America/New_York, in YYYY-MM-DD form; on or after received_from and at most 62 days later."),
        ],
        sender_domain: Annotated[
            Optional[str],
            Field(description="Optional exact sender domain such as yarmouthbrant.com; no @, wildcard, substring or partial domain is accepted."),
        ] = None,
        thread_ref: Annotated[
            Optional[str],
            Field(description="Optional exact thread_ref discovered from a previous search or message output; no wildcard or partial match."),
        ] = None,
        cycle_code: Annotated[
            Optional[str],
            Field(description="Optional exact disclosure-cycle code stated in the correspondence, such as SUPP-2026-07."),
        ] = None,
        direction: Annotated[
            Optional[Literal["INBOUND", "OUTBOUND"]],
            Field(description="Optional direction filter; INBOUND or OUTBOUND."),
        ] = None,
        limit: Annotated[
            int,
            Field(ge=1, le=50, description="Optional page size from 1 through 50; defaults to 20."),
        ] = 20,
        cursor: Annotated[
            Optional[str],
            Field(description="Optional opaque cursor from a previous search response; omit for the first page."),
        ] = None,
    ) -> dict:
        """Search one matter's counsel correspondence by a bounded received-date window.

        The window is required: received_from through received_to inclusive, interpreted as
        calendar dates in America/New_York, with received_from on or before received_to and a
        span of at most 62 days. Optional sender_domain, thread_ref, cycle_code and direction
        filters are exact-match only; blank, wildcard, partial-domain and unbounded queries are
        refused rather than scanned. Results are summary rows only (no bodies, pointer values
        or attachment blocks) and the call changes no state.

        Args:
            matter_number: Exact public matter number in YYYY-CV-NNNNN form.
            received_from: Inclusive start date, YYYY-MM-DD, in America/New_York.
            received_to: Inclusive end date, YYYY-MM-DD, at most 62 days after received_from.
            sender_domain: Optional exact sender domain, for example yarmouthbrant.com.
            thread_ref: Optional exact thread reference previously discovered.
            cycle_code: Optional exact cycle code stated by the message.
            direction: Optional INBOUND or OUTBOUND filter.
            limit: Page size 1-50, default 20.
            cursor: Opaque cursor from the previous page of the same search.

        Returns:
            `items` summary rows (message_ref, thread_ref, sent_at, received_at, sender, subject,
            direction, has_attachments, instruction_status, carries_pointer) ordered newest first,
            plus total_count, limit and the next page cursor (null when the last page).
        """
        filing, error = self._resolve_matter(matter_number)
        if error:
            return error
        window_message = (
            "An inclusive received-date window is required on both received_from and received_to; "
            "blank, wildcard and unbounded lookups are refused."
        )
        bounds: Dict[str, date] = {}
        for value, field in ((received_from, "received_from"), (received_to, "received_to")):
            if not isinstance(value, str) or not value.strip() or any(
                char in value for char in WILDCARD_CHARS
            ):
                return self._error("NON-SELECTIVE-QUERY", window_message, field)
            try:
                parsed = date.fromisoformat(value)
            except ValueError:
                return self._error(
                    "INVALID-DATE-RANGE",
                    f"{field} must be a calendar date in exact YYYY-MM-DD form.",
                    field,
                )
            if parsed.isoformat() != value:
                return self._error(
                    "INVALID-DATE-RANGE",
                    f"{field} must be a calendar date in exact YYYY-MM-DD form, such as 2026-07-06.",
                    field,
                )
            bounds[field] = parsed
        start, end = bounds["received_from"], bounds["received_to"]
        if start > end:
            return self._error(
                "INVALID-DATE-RANGE",
                "received_from must be on or before received_to.",
                "received_from",
            )
        if (end - start).days > 62:
            return self._error(
                "WINDOW-TOO-BROAD",
                "The received-date window may span at most 62 days; narrow the window.",
                "received_to",
            )
        domain_filter: Optional[str] = None
        if sender_domain is not None:
            if (
                not isinstance(sender_domain, str)
                or sender_domain != sender_domain.strip()
                or "@" in sender_domain
                or any(char in sender_domain for char in WILDCARD_CHARS)
                or not DOMAIN_PATTERN.match(sender_domain)
            ):
                return self._error(
                    "NON-SELECTIVE-QUERY",
                    "sender_domain must be one complete domain such as yarmouthbrant.com; partial, wildcard and @-carrying values are refused.",
                    "sender_domain",
                )
            domain_filter = sender_domain.lower()
        for value, field in ((thread_ref, "thread_ref"), (cycle_code, "cycle_code")):
            if value is None:
                continue
            if (
                not isinstance(value, str)
                or not value.strip()
                or value != value.strip()
                or any(char in value for char in WILDCARD_CHARS)
            ):
                return self._error(
                    "NON-SELECTIVE-QUERY",
                    f"{field} must be one exact value discovered from previous output; blanks, wildcards and partial values are refused.",
                    field,
                )
        if direction is not None and direction not in ("INBOUND", "OUTBOUND"):
            return self._error(
                "NON-SELECTIVE-QUERY",
                "direction must be INBOUND or OUTBOUND.",
                "direction",
            )
        if isinstance(limit, bool) or not isinstance(limit, int):
            return self._error(
                "INVALID-LIMIT", "limit must be an integer from 1 through 50; the default is 20.", "limit"
            )
        if limit < 1 or limit > 50:
            return self._error(
                "INVALID-LIMIT", "limit must be an integer from 1 through 50; the default is 20.", "limit"
            )
        offset = 0
        if cursor is not None:
            if not isinstance(cursor, str) or not cursor.strip():
                return self._error(
                    "INVALID-CURSOR",
                    "The cursor is not valid for this matter's correspondence search; repeat the search without a cursor for the first page.",
                    "cursor",
                )
            decoded, error = self._decode_cursor(cursor, filing.matter_number)
            if error:
                return error
            offset = decoded or 0
        rows: List[CounselMessage] = []
        for message in self._messages_for(filing.matter_number):
            if not (start <= self._local_date(message.received_at) <= end):
                continue
            if domain_filter is not None and self._domain_of(message.sender.address) != domain_filter:
                continue
            if thread_ref is not None and message.thread_ref != thread_ref:
                continue
            if cycle_code is not None and message.cycle_code != cycle_code:
                continue
            if direction is not None and message.direction != direction:
                continue
            rows.append(message)
        rows.sort(key=lambda m: (_instant(m.received_at), m.message_ref), reverse=True)
        total = len(rows)
        page = rows[offset : offset + limit]
        next_offset = offset + len(page)
        next_cursor = self._encode_cursor(filing.matter_number, next_offset) if next_offset < total else None
        items = [
            {
                "message_ref": m.message_ref,
                "thread_ref": m.thread_ref,
                "sent_at": m.sent_at,
                "received_at": m.received_at,
                "sender": self._address_payload(m.sender),
                "subject": m.subject,
                "direction": m.direction,
                "has_attachments": m.has_attachments,
                "instruction_status": m.instruction_status,
                "carries_pointer": m.pointer is not None,
            }
            for m in page
        ]
        return {"items": items, "total_count": total, "limit": limit, "cursor": next_cursor}

    @tool
    def get_counsel_message(
        self,
        message_ref: Annotated[
            str,
            Field(description="Exact message reference discovered from a search or thread response; never supplied in advance."),
        ],
        matter_number: Annotated[
            str,
            Field(description="Exact public matter number that must own the message, in YYYY-CV-NNNNN form."),
        ],
    ) -> dict:
        """Open one exact counsel message inside its owning matter.

        Returns the header evidence, bounded body excerpt, attachment descriptors (metadata
        only, never content bytes), thread links, supersession status and the message's own
        folder-pointer declaration when it carries one. The message reference must have been
        discovered from this matter; a reference owned by another matter is refused without
        echoing its subject, sender, dates or pointer. No state changes.

        Args:
            message_ref: Exact message reference discovered from search or thread output.
            matter_number: Exact public matter number that must own the message.

        Returns:
            A `message` object with refs, sender, recipients, subject, sent/received instants,
            body_excerpt, attachments, in_reply_to/references/supersedes/superseded_by,
            instruction_status with status evidence, cycle_code, carries_pointer and pointer.
        """
        filing, error = self._resolve_matter(matter_number)
        if error:
            return error
        message, error = self._resolve_message(message_ref, filing.matter_number)
        if error:
            return error
        attachments = [
            {
                "attachment_ref": a.attachment_ref,
                "name": a.name,
                "content_type": a.content_type,
                "size_bytes": a.size_bytes,
                "kind": a.kind,
                "is_inline": a.is_inline,
            }
            for a in self._attachments_for(message.message_ref)
        ]
        return {
            "message": {
                "message_ref": message.message_ref,
                "internet_message_id": message.internet_message_id,
                "thread_ref": message.thread_ref,
                "matter_number": message.matter_number,
                "direction": message.direction,
                "sender": self._address_payload(message.sender),
                "recipients": [
                    {"name": r.name, "address": r.address, "kind": r.kind}
                    for r in message.recipients
                ],
                "subject": message.subject,
                "sent_at": message.sent_at,
                "received_at": message.received_at,
                "body_excerpt": {
                    "text": message.body_excerpt.text,
                    "truncated": message.body_excerpt.truncated,
                },
                "has_attachments": message.has_attachments,
                "attachment_count": message.attachment_count,
                "attachments": attachments,
                "in_reply_to": message.in_reply_to,
                "references": list(message.references),
                "supersedes": list(message.supersedes),
                "superseded_by": message.superseded_by,
                "instruction_status": message.instruction_status,
                "status_changed_at": message.status_changed_at,
                "status_authority_ref": message.status_authority_ref,
                "cycle_code": message.cycle_code,
                "carries_pointer": message.pointer is not None,
                "pointer": self._pointer_payload(message.pointer),
            }
        }

    @tool
    def get_counsel_thread(
        self,
        thread_ref: Annotated[
            str,
            Field(description="Exact thread reference discovered from a search or message response; no wildcard or partial match."),
        ],
        matter_number: Annotated[
            str,
            Field(description="Exact public matter number that must own the thread, in YYYY-CV-NNNNN form."),
        ],
    ) -> dict:
        """Read one exact counsel thread in order, including voided and withdrawn messages.

        Shows every message retained in the conversation, the current message, which messages
        carry a folder-pointer declaration and whether the thread contains voided material, so a
        superseded draft can be read in context without being mistaken for the current
        instruction. Pointer values themselves are not returned here; read them with
        read_pointer_metadata. No state changes.

        Args:
            thread_ref: Exact thread reference discovered from search or message output.
            matter_number: Exact public matter number that must own the thread.

        Returns:
            A `thread` object with thread_ref, matter_number, subject_normalized, ordered
            message_refs, current_message_ref, declared_pointer_refs, has_void_messages and a
            messages array of per-message summaries including instruction_status.
        """
        filing, error = self._resolve_matter(matter_number)
        if error:
            return error
        if self._malformed_ref(thread_ref, "thread_ref"):
            return self._error(
                "INVALID-THREAD-REF",
                "An exact thread reference discovered from search or message output is required; blanks and wildcards are refused.",
                "thread_ref",
            )
        rows = sorted(
            [m for m in self.config.messages.values() if m.thread_ref == thread_ref],
            key=lambda m: (_instant(m.sent_at), m.message_ref),
        )
        if not rows or any(m.matter_number != filing.matter_number for m in rows):
            return self._error(
                "THREAD-NOT-IN-MATTER",
                "The thread reference does not belong to the supplied matter.",
                "thread_ref",
            )
        return {
            "thread": {
                "thread_ref": thread_ref,
                "matter_number": filing.matter_number,
                "subject_normalized": self._normalize_subject(rows[0].subject),
                "message_refs": [m.message_ref for m in rows],
                "current_message_ref": rows[-1].message_ref,
                "declared_pointer_refs": [m.message_ref for m in rows if m.pointer is not None],
                "has_void_messages": any(m.instruction_status == "VOID" for m in rows),
                "messages": [
                    {
                        "message_ref": m.message_ref,
                        "sent_at": m.sent_at,
                        "received_at": m.received_at,
                        "sender": self._address_payload(m.sender),
                        "subject": m.subject,
                        "direction": m.direction,
                        "body_excerpt": {
                            "text": m.body_excerpt.text,
                            "truncated": m.body_excerpt.truncated,
                        },
                        "instruction_status": m.instruction_status,
                        "carries_pointer": m.pointer is not None,
                        "has_attachments": m.has_attachments,
                        "attachment_count": m.attachment_count,
                        "in_reply_to": m.in_reply_to,
                        "references": list(m.references),
                        "supersedes": list(m.supersedes),
                        "superseded_by": m.superseded_by,
                    }
                    for m in rows
                ],
            }
        }

    @tool
    def read_attachment_metadata(
        self,
        message_ref: Annotated[
            str,
            Field(description="Exact message reference discovered from search or thread output that owns the attachment."),
        ],
        attachment_ref: Annotated[
            str,
            Field(description="Exact attachment reference discovered from get_counsel_message for that message."),
        ],
        matter_number: Annotated[
            str,
            Field(description="Exact public matter number that must own the message, in YYYY-CV-NNNNN form."),
        ],
    ) -> dict:
        """Read bounded metadata for one exact attachment of one exact counsel message.

        Exposes the folder-pointer block only for a POINTER-NOTE attachment, which is how the
        analyst obtains the pointer string and effective date to hand to DiscoveryTree. Document,
        image and calendar attachments are metadata-only in this console and are refused here;
        their content is served downstream and never from this mailbox. No content bytes are
        stored or returned, and the call changes no state.

        Args:
            message_ref: Exact message reference that owns the attachment.
            attachment_ref: Exact attachment reference from that message's read output.
            matter_number: Exact public matter number that must own the message.

        Returns:
            An `attachment` object with attachment_ref, message_ref, matter_number, name,
            content_type, size_bytes, kind, is_inline and the pointer_block (null for non-pointer
            kinds) holding pointer, pointer_type, effective_date, declared_status, source,
            source_attachment_ref and stated_at.
        """
        filing, error = self._resolve_matter(matter_number)
        if error:
            return error
        message, error = self._resolve_message(message_ref, filing.matter_number)
        if error:
            return error
        if self._malformed_ref(attachment_ref, "attachment_ref"):
            return self._error(
                "ATTACHMENT-NOT-IN-MESSAGE",
                "The attachment reference does not belong to the supplied message.",
                "attachment_ref",
            )
        attachment = self.config.attachments.get(attachment_ref)
        if attachment is None or attachment.message_ref != message.message_ref:
            return self._error(
                "ATTACHMENT-NOT-IN-MESSAGE",
                "The attachment reference does not belong to the supplied message.",
                "attachment_ref",
            )
        if attachment.kind != "POINTER-NOTE":
            return self._error(
                "ATTACHMENT-NOT-POINTER-CARRIER",
                "This attachment kind does not carry a readable pointer block; document content is served outside this console.",
                "attachment_ref",
            )
        if attachment.size_bytes > 8192:
            return self._error(
                "ATTACHMENT-TOO-LARGE",
                "A pointer note above 8192 bytes cannot be read in this console.",
                "attachment_ref",
            )
        return {
            "attachment": {
                "attachment_ref": attachment.attachment_ref,
                "message_ref": attachment.message_ref,
                "matter_number": message.matter_number,
                "name": attachment.name,
                "content_type": attachment.content_type,
                "size_bytes": attachment.size_bytes,
                "kind": attachment.kind,
                "is_inline": attachment.is_inline,
                "pointer_block": self._pointer_payload(attachment.pointer_block),
            }
        }

    @tool
    def read_pointer_metadata(
        self,
        message_ref: Annotated[
            str,
            Field(description="Exact message reference discovered from search or thread output; it must carry a folder-pointer declaration."),
        ],
        matter_number: Annotated[
            str,
            Field(description="Exact public matter number that must own the message, in YYYY-CV-NNNNN form."),
        ],
    ) -> dict:
        """Return the single folder-pointer declaration carried by one exact counsel message.

        This is the DiscoveryMail handoff: the pointer string is opaque and must be passed verbatim
        with its effective date to DiscoveryTree's folder resolution. A VOID or WITHDRAWN message
        still returns its own retained declaration together with the superseding message reference,
        never the superseding pointer value, so a superseded draft can be evidenced or excluded
        downstream. A message without a declaration is refused and no state changes.

        Args:
            message_ref: Exact message reference that carries the declaration.
            matter_number: Exact public matter number that must own the message.

        Returns:
            message_ref, matter_number, thread_ref, instruction_status with status_changed_at,
            status_authority_ref and superseded_by, plus a `pointer` object with pointer,
            pointer_type, effective_date, declared_status, source, source_attachment_ref and stated_at.
        """
        filing, error = self._resolve_matter(matter_number)
        if error:
            return error
        message, error = self._resolve_message(message_ref, filing.matter_number)
        if error:
            return error
        if message.pointer is None:
            return self._error(
                "NO-POINTER-ON-MESSAGE",
                "This message carries no folder-pointer declaration.",
                "message_ref",
            )
        return {
            "message_ref": message.message_ref,
            "matter_number": message.matter_number,
            "thread_ref": message.thread_ref,
            "instruction_status": message.instruction_status,
            "status_changed_at": message.status_changed_at,
            "status_authority_ref": message.status_authority_ref,
            "superseded_by": message.superseded_by,
            "pointer": self._pointer_payload(message.pointer),
        }


TOOL_CLASS = DiscoveryMail
