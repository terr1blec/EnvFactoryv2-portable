"""TransferInbox - HR transfer coordinator case correspondence console for PeopleTransferHub.

Exact-match correspondence surface for one transfer case thread. The mailbox lists the
dated letters of a case and returns one letter by its exact reference, so the coordinator
can carry the shared-folder transfer-slip path each letter cites into the records console.
It never resolves or validates a cited path, never carries a personnel key, and never
mutates received correspondence beyond the mailbox ``isRead`` flag.
"""

import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Tuple

from pydantic import BaseModel, Field, model_validator

from src.utils.decorator import tool

# --------------------------------------------------------------------------------------
# Shared opening facts for this member
# --------------------------------------------------------------------------------------

OPENING_TIME = "2026-07-20T14:00:00+00:00"
CASE_REFERENCE = "HR-TRF-26-0716-042"
DRAFT_MESSAGE_REFERENCE = "MSG-26-0618-02"
SIGNED_MESSAGE_REFERENCE = "MSG-26-0716-01"
OBSOLETE_SLIP_PATH = "Transfers/2026/HR-TRF-26-0716-042/current/2026-06-18/transfer-slip.txt"
CURRENT_SLIP_PATH = "Transfers/2026/HR-TRF-26-0716-042/current/2026-07-16/transfer-slip.txt"
SHARED_SERVICES_NAME = "HR Shared Services, North Quay"
SHARED_SERVICES_ADDRESS = "sharedservices@northquay.example"
COORDINATOR_NAME = "Transfer Coordinator"
COORDINATOR_ADDRESS = "transfers@northquay.example"

DRAFT_SUBJECT = f"{CASE_REFERENCE} - draft transfer slip filed"
SIGNED_SUBJECT = f"{CASE_REFERENCE} - reissued signed transfer slip"

DRAFT_BODY = (
    f"The draft transfer slip for case {CASE_REFERENCE} has been filed for the North Quay to "
    f"Elmfield move.\n\nThe slip is stored at {OBSOLETE_SLIP_PATH}. Please use this path when "
    "preparing the handover.\n\nHR Shared Services, North Quay"
)

SIGNED_BODY = (
    f"The signed transfer slip for case {CASE_REFERENCE} has been reissued and replaces the draft "
    "filed on 2026-06-18, which is now superseded and must not be used.\n\n"
    f"The signed slip is stored at {CURRENT_SLIP_PATH}. Read the nested slip itself before "
    "preparing the handover.\n\nHR Shared Services, North Quay"
)

CASE_REFERENCE_PATTERN = re.compile(r"^HR-TRF-\d{2}-\d{4}-\d{3}$")
MESSAGE_REFERENCE_PATTERN = re.compile(r"^MSG-\d{2}-\d{4}-\d{2}$")

_FORBIDDEN_PATTERNS: Tuple[Tuple[str, "re.Pattern[str]"], ...] = (
    ("staff key", re.compile(r"SN-\d{7}")),
    ("approval reference", re.compile(r"APR-\d{2}-\d{4}-\d{3}-\d{2}")),
    ("notice reference", re.compile(r"NOT-\d{2}-\d{4}-\d{3}-\d{2}")),
    ("approval outcome", re.compile(r"\b(?:APPROVED|DECLINED)\b")),
    (
        "reason code",
        re.compile(r"\b(?:DESTINATION_CONFIRMED|DESTINATION_NO_VACANCY|EFFECTIVE_DATE_CONFLICT)\b"),
    ),
)

# --------------------------------------------------------------------------------------
# State models
# --------------------------------------------------------------------------------------


class EmailAddress(BaseModel):
    """A mail address pair as returned inside a recipient object."""

    name: str = Field(description="Display name of the mailbox owner or sender.")
    address: str = Field(description="SMTP address of the mailbox owner or sender.")


class Recipient(BaseModel):
    """Microsoft Graph style recipient wrapper ``{emailAddress: {name, address}}``."""

    email_address: EmailAddress = Field(description="Wrapped address of this recipient.")


class ItemBody(BaseModel):
    """Body of a received item: a content type and the verbatim content."""

    content_type: Literal["text", "html"] = Field(
        default="text", description="Body content type; both opening letters are plain text."
    )
    content: str = Field(description="Verbatim body text, including any cited shared-folder path.")


class MailMessage(BaseModel):
    """One received correspondence item held in the transfer coordinator's mailbox."""

    id: str = Field(
        pattern=r"^MSG-\d{2}-\d{4}-\d{2}$",
        description="Stable message reference MSG-YY-MMDD-NN; the only value passed between members.",
    )
    conversation_id: str = Field(
        pattern=r"^HR-TRF-\d{2}-\d{4}-\d{3}$",
        description="Parent thread key, equal to the case reference of the correspondence.",
    )
    subject: str = Field(description="Case-prefixed subject line; never carries a personnel key.")
    body: ItemBody = Field(description="Body object holding the cited transfer-slip path verbatim.")
    body_preview: str = Field(
        description="First 255 characters of body.content with whitespace runs collapsed, for the listing."
    )
    sender: Recipient = Field(description="Sender recipient object of the received item.")
    to_recipients: List[Recipient] = Field(
        default_factory=list, description="Recipient objects of the coordinator's shared mailbox."
    )
    received_date_time: str = Field(description="Received instant as an ISO-8601 date-time string.")
    sent_date_time: str = Field(description="Sent instant as an ISO-8601 date-time string; null only on drafts.")
    is_read: bool = Field(default=False, description="Mailbox read flag; writable only by mark_message_read.")
    is_draft: bool = Field(default=False, description="Always false here: the mailbox holds received items only.")
    has_attachments: bool = Field(
        default=False, description="Always false here: the slip is cited as a path, never attached."
    )


class CaseCorrespondence(BaseModel):
    """Addressable correspondence container for one transfer case thread."""

    conversation_id: str = Field(
        pattern=r"^HR-TRF-\d{2}-\d{4}-\d{3}$",
        description="Exact thread key in the form HR-TRF-YY-MMDD-NNN.",
    )
    message_references: List[str] = Field(
        default_factory=list,
        description="Exact message references of the thread ordered by received time ascending.",
    )
    message_count: int = Field(
        ge=0, description="Number of messages in the thread; both opening threads hold two letters."
    )


# --------------------------------------------------------------------------------------
# Fixture builders
# --------------------------------------------------------------------------------------


def _preview(content: str) -> str:
    """Derive a message preview: whitespace runs collapsed, first 255 characters."""
    return " ".join(content.split())[:255]


def _recipient(name: str, address: str) -> Recipient:
    return Recipient(email_address=EmailAddress(name=name, address=address))


def _default_messages() -> Dict[str, MailMessage]:
    draft = MailMessage(
        id=DRAFT_MESSAGE_REFERENCE,
        conversation_id=CASE_REFERENCE,
        subject=DRAFT_SUBJECT,
        body=ItemBody(content_type="text", content=DRAFT_BODY),
        body_preview=_preview(DRAFT_BODY),
        sender=_recipient(SHARED_SERVICES_NAME, SHARED_SERVICES_ADDRESS),
        to_recipients=[_recipient(COORDINATOR_NAME, COORDINATOR_ADDRESS)],
        received_date_time="2026-06-18T08:41:00Z",
        sent_date_time="2026-06-18T08:40:55Z",
    )
    signed = MailMessage(
        id=SIGNED_MESSAGE_REFERENCE,
        conversation_id=CASE_REFERENCE,
        subject=SIGNED_SUBJECT,
        body=ItemBody(content_type="text", content=SIGNED_BODY),
        body_preview=_preview(SIGNED_BODY),
        sender=_recipient(SHARED_SERVICES_NAME, SHARED_SERVICES_ADDRESS),
        to_recipients=[_recipient(COORDINATOR_NAME, COORDINATOR_ADDRESS)],
        received_date_time="2026-07-16T09:12:00Z",
        sent_date_time="2026-07-16T09:11:58Z",
    )
    return {draft.id: draft, signed.id: signed}


def _default_threads() -> Dict[str, CaseCorrespondence]:
    return {
        CASE_REFERENCE: CaseCorrespondence(
            conversation_id=CASE_REFERENCE,
            message_references=[DRAFT_MESSAGE_REFERENCE, SIGNED_MESSAGE_REFERENCE],
            message_count=2,
        )
    }


class TransferInboxState(BaseModel):
    """Complete in-memory state of the transfer coordinator's correspondence console."""

    current_time: str = Field(
        default=OPENING_TIME, description="Current business instant; the runtime owns this clock."
    )
    case_threads: Dict[str, CaseCorrespondence] = Field(
        default_factory=_default_threads, description="Case threads keyed by their exact case reference."
    )
    messages: Dict[str, MailMessage] = Field(
        default_factory=_default_messages, description="Received correspondence keyed by its exact message reference."
    )

    @model_validator(mode="after")
    def _keys_match_records(self) -> "TransferInboxState":
        for key, thread in self.case_threads.items():
            if thread.conversation_id != key:
                raise ValueError(f"case_threads['{key}'].conversation_id must equal its key")
        for key, message in self.messages.items():
            if message.id != key:
                raise ValueError(f"messages['{key}'].id must equal its key")
        return self


# --------------------------------------------------------------------------------------
# Pure helpers
# --------------------------------------------------------------------------------------


def _instant(value: str) -> datetime:
    """Parse an ISO-8601 instant, normalising the trailing ``Z`` spelling."""
    if not isinstance(value, str):
        raise ValueError("value is not an ISO-8601 instant string")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _recipient_payload(recipient: Recipient) -> Dict[str, Any]:
    return {"emailAddress": {"name": recipient.email_address.name, "address": recipient.email_address.address}}


def _message_summary(message: MailMessage) -> Dict[str, Any]:
    return {
        "id": message.id,
        "conversationId": message.conversation_id,
        "subject": message.subject,
        "receivedDateTime": message.received_date_time,
        "isRead": message.is_read,
        "isDraft": message.is_draft,
        "hasAttachments": message.has_attachments,
        "from": _recipient_payload(message.sender),
        "bodyPreview": message.body_preview,
    }


def _message_resource(message: MailMessage) -> Dict[str, Any]:
    return {
        "id": message.id,
        "conversationId": message.conversation_id,
        "subject": message.subject,
        "body": {"contentType": message.body.content_type, "content": message.body.content},
        "bodyPreview": message.body_preview,
        "from": _recipient_payload(message.sender),
        "toRecipients": [_recipient_payload(recipient) for recipient in message.to_recipients],
        "receivedDateTime": message.received_date_time,
        "sentDateTime": message.sent_date_time,
        "isRead": message.is_read,
        "isDraft": message.is_draft,
        "hasAttachments": message.has_attachments,
    }


def _item_not_found() -> Dict[str, Any]:
    return {"error": {"code": "ErrorItemNotFound", "message": "The specified object was not found in the store."}}


def _malformed_case_reference() -> Dict[str, Any]:
    return {
        "error": {
            "code": "ErrorInvalidIdMalformed",
            "message": "The provided case reference is not in the exact required format.",
        }
    }


def _malformed_message_reference() -> Dict[str, Any]:
    return {
        "error": {
            "code": "ErrorInvalidIdMalformed",
            "message": "The provided message reference is not in the exact required format.",
        }
    }


def _string_leaves(value: Any, prefix: str) -> List[Tuple[str, str]]:
    found: List[Tuple[str, str]] = []
    if isinstance(value, str):
        found.append((prefix, value))
    elif isinstance(value, dict):
        for key in sorted(value):
            found.extend(_string_leaves(value[key], f"{prefix}.{key}" if prefix else str(key)))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            found.extend(_string_leaves(item, f"{prefix}[{index}]"))
    return found


# --------------------------------------------------------------------------------------
# Authoring policy and validation hook
# --------------------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": ["/case_threads", "/messages"],
    "advance": [],
    "protected": [
        "/current_time",
        "/case_threads/*/conversation_id",
        "/messages/*/id",
        "/messages/*/conversation_id",
        "/messages/*/subject",
        "/messages/*/body",
        "/messages/*/body_preview",
        "/messages/*/sender",
        "/messages/*/to_recipients",
        "/messages/*/received_date_time",
        "/messages/*/sent_date_time",
        "/messages/*/is_draft",
        "/messages/*/has_attachments",
    ],
    "collections": {
        "/case_threads": {"key": "conversation_id"},
        "/messages": {"key": "id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check domain invariants for Seed/Advance authors of this mailbox fixture."""
    messages = after.get("messages") or {}
    threads = after.get("case_threads") or {}
    current_time = after.get("current_time")
    if not isinstance(current_time, str):
        raise ValueError("current_time: must be an ISO-8601 instant string")
    try:
        now = _instant(current_time)
    except ValueError as exc:
        raise ValueError(f"current_time: '{current_time}' is not an ISO-8601 instant ({exc})") from exc

    for key in sorted(messages):
        message = messages[key]
        if not isinstance(message, dict):
            raise ValueError(f"messages[{key}]: must be an object describing one received letter")
        if message.get("id") != key:
            raise ValueError(
                f"messages[{key}].id: must equal its key; accepted value '{key}', found '{message.get('id')}'"
            )
        conversation_id = message.get("conversation_id")
        if conversation_id not in threads:
            raise ValueError(
                f"messages[{key}].conversation_id: '{conversation_id}' has no case thread; "
                f"existing thread keys are {sorted(threads)}"
            )
        received = message.get("received_date_time")
        sent = message.get("sent_date_time")
        try:
            received_at = _instant(received)
            sent_at = _instant(sent)
        except ValueError as exc:
            raise ValueError(
                f"messages[{key}]: received_date_time '{received}' and sent_date_time '{sent}' "
                f"must both be ISO-8601 instants ({exc})"
            ) from exc
        if received_at > now:
            raise ValueError(
                f"messages[{key}].received_date_time: '{received}' is after current_time "
                f"'{current_time}'; received mail cannot be dated in the future"
            )
        if sent_at > received_at:
            raise ValueError(
                f"messages[{key}].sent_date_time: '{sent}' must not be after received_date_time '{received}'"
            )
        for path, text in _string_leaves(message, ""):
            for label, pattern in _FORBIDDEN_PATTERNS:
                if pattern.search(text):
                    raise ValueError(
                        f"messages[{key}].{path}: correspondence must stay key-less and decision-free; "
                        f"remove the {label} from this value"
                    )

    for key in sorted(threads):
        thread = threads[key]
        if not isinstance(thread, dict):
            raise ValueError(f"case_threads[{key}]: must be an object describing one case thread")
        if thread.get("conversation_id") != key:
            raise ValueError(
                f"case_threads[{key}].conversation_id: must equal its key; found '{thread.get('conversation_id')}'"
            )
        references = thread.get("message_references")
        if not isinstance(references, list) or any(not isinstance(ref, str) for ref in references):
            raise ValueError(
                f"case_threads[{key}].message_references: must be a list of message reference strings"
            )
        expected = [
            message_id
            for message_id, message in sorted(
                (
                    (message_id, message)
                    for message_id, message in messages.items()
                    if isinstance(message, dict) and message.get("conversation_id") == key
                ),
                key=lambda pair: (_instant(pair[1].get("received_date_time")), pair[0]),
            )
        ]
        if references != expected:
            raise ValueError(
                f"case_threads[{key}].message_references: must list exactly the messages whose "
                f"conversation_id is '{key}', oldest first: {expected}; found {references}"
            )
        count = thread.get("message_count")
        if count != len(expected):
            raise ValueError(
                f"case_threads[{key}].message_count: must be {len(expected)} to match "
                f"message_references; found {count}"
            )


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------


class TransferInbox:
    """HR transfer coordinator's correspondence console for one transfer case thread.

    The operator opens an exact case thread, takes the exact message references it lists,
    and reads a letter to obtain the shared-folder transfer-slip path it cites. The mailbox
    holds no personnel, approval or notice data and never resolves a cited path.
    """

    def __init__(self, config: dict):
        self.config = TransferInboxState(**config)

    @tool
    def get_case_thread(self, case_reference: str) -> Dict[str, Any]:
        """Open the exact case correspondence thread and list its dated messages.

        Read-only: nothing is created, re-dated or marked read, and no cited path is
        resolved or validated here.

        Args:
            case_reference: Exact case and thread reference in the format
                HR-TRF-YY-MMDD-NNN, matched character for character. Blank, partial,
                wildcard, pattern-character or name-based values are refused, and an
                unknown case is refused without naming any other case.

        Returns:
            conversationId, messageCount and value[] message summaries ordered oldest first,
            each with id, conversationId, subject, receivedDateTime, isRead, isDraft,
            hasAttachments, from.emailAddress and bodyPreview; each id is the reference to
            pass to get_message.
        """
        if not isinstance(case_reference, str) or CASE_REFERENCE_PATTERN.fullmatch(case_reference) is None:
            return _malformed_case_reference()
        thread = self.config.case_threads.get(case_reference)
        if thread is None:
            return _item_not_found()
        ordered = sorted(
            (self.config.messages[ref] for ref in thread.message_references if ref in self.config.messages),
            key=lambda message: (_instant(message.received_date_time), message.id),
        )
        rows = [_message_summary(message) for message in ordered]
        return {
            "conversationId": thread.conversation_id,
            "messageCount": len(rows),
            "value": rows,
        }

    @tool
    def get_message(self, message_reference: str) -> Dict[str, Any]:
        """Read one received message by its exact reference.

        Read-only: the read flag is untouched and no cited path is extracted, normalised,
        validated or looked up.

        Args:
            message_reference: Exact message reference in the format MSG-YY-MMDD-NN, taken
                from the id of a get_case_thread row. Blank, partial, wildcard and
                pattern-character values are refused; an unknown reference is refused
                without listing existing references.

        Returns:
            The full message: id, conversationId, subject, body {contentType, content} with the
            cited shared-folder slip path verbatim, bodyPreview, from, toRecipients,
            receivedDateTime, sentDateTime, isRead, isDraft and hasAttachments. Carry the path
            to the records console; this console never resolves it.
        """
        if not isinstance(message_reference, str) or MESSAGE_REFERENCE_PATTERN.fullmatch(message_reference) is None:
            return _malformed_message_reference()
        message = self.config.messages.get(message_reference)
        if message is None:
            return _item_not_found()
        return _message_resource(message)

    @tool
    def mark_message_read(self, message_reference: str) -> Dict[str, Any]:
        """Mark one exact received message as read so the thread listing shows it as read.

        Only the mailbox read flag changes. Subject, body, sender, recipients and
        received/sent times stay fixed, no letter is created, moved or recalled, and no
        approval, notice or handover step depends on this flag.

        Args:
            message_reference: Exact message reference in the format MSG-YY-MMDD-NN, taken
                from get_case_thread or a prior get_message call. Blank, partial, wildcard
                and pattern-character values are refused; an unknown reference is refused
                without listing existing references.

        Returns:
            The updated message in the same shape as get_message with isRead true; an
            already-read message is returned unchanged with no second read event.
        """
        if not isinstance(message_reference, str) or MESSAGE_REFERENCE_PATTERN.fullmatch(message_reference) is None:
            return _malformed_message_reference()
        message = self.config.messages.get(message_reference)
        if message is None:
            return _item_not_found()
        if not message.is_read:
            updated = self.config.model_dump()
            updated["messages"][message_reference]["is_read"] = True
            self.config = TransferInboxState(**updated)
        return _message_resource(self.config.messages[message_reference])


DATABASE_SCHEMA = [
    EmailAddress,
    Recipient,
    ItemBody,
    MailMessage,
    CaseCorrespondence,
    TransferInboxState,
]

TOOL_CLASS = TransferInbox
