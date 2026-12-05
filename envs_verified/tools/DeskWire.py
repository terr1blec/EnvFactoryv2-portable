"""DeskWire: the internal newsroom message channel of Arden Falls' city newsroom.

Threads keyed to a TipLine assignment or StoryDesk story reference carry
verification questions, answers, notes and correction assignments between
newsroom staff, with operator-recorded read state, message edits and tombstones.
Nothing here is public or citable.
"""

from datetime import datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

UTC = timezone.utc

try:  # the story runs on America/New_York (EDT, UTC-4)
    from zoneinfo import ZoneInfo

    DISPLAY_TZ = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover - tzdata-less fallback for the story window
    DISPLAY_TZ = timezone(timedelta(hours=-4))

CHANNEL_NAME = "spaces/AAQAnewsroom"
DISPLAY_TIME_ZONE = "America/New_York"

CHANNEL = {
    "name": CHANNEL_NAME,
    "displayName": "DeskWire - Arden Falls city newsroom",
    "spaceType": "SPACE",
    "spaceThreadingState": "THREADED_MESSAGES",
}

MESSAGE_KINDS = [
    "verification_question",
    "answer",
    "note",
    "correction_assignment",
    "correction_completion",
]
DISCUSSION_KINDS = ["verification_question", "answer", "note"]
REFERENCE_TYPES = ["assignment", "story"]
EDITION_LABELS = ["English", "Spanish"]
CORRECTION_STATUSES = ["open", "completed", "withdrawn"]

StaffRole = Literal[
    "day_editor", "librarian", "reporter", "translator", "assigning_editor", "audience_editor"
]
MessageKind = Literal[
    "verification_question", "answer", "note", "correction_assignment", "correction_completion"
]
DiscussionKind = Literal["verification_question", "answer", "note"]
ReferenceType = Literal["assignment", "story"]
Edition = Literal["English", "Spanish"]
CorrectionStatus = Literal["open", "completed", "withdrawn"]
DeletionType = Literal["PURGED", "TRASHED"]
SenderType = Literal["HUMAN", "BOT"]


class StaffMember(BaseModel):
    """Directory record every message is attributed to and every read state names."""

    staff_id: str = Field(description="Local staff identifier in users/{id} form.")
    display_name: str = Field(description="Human name copied into message sender.displayName.")
    role: StaffRole = Field(description="Closed role vocabulary; only assigning_editor assigns corrections.")
    active: bool = Field(default=True, description="Whether the member may post, be assigned or read.")
    sender_type: SenderType = Field(default="HUMAN", description="Sender kind copied to sender.type.")


class Thread(BaseModel):
    """One internal conversation keyed to exactly one carried peer reference."""

    name: str = Field(description="Thread reference spaces/AAQAnewsroom/threads/{id}.")
    thread_key: str = Field(description="Peer-owned reference recorded verbatim and unverified.")
    reference_type: ReferenceType = Field(description="assignment or story.")
    subject: Optional[str] = Field(default=None, description="Optional short subject line.")
    create_time: str = Field(description="RFC 3339 UTC time the thread was opened.")
    created_by_staff_id: str = Field(description="Staff member who opened the thread.")
    latest_activity_time: str = Field(description="createTime of the most recently posted message.")
    message_count: int = Field(default=0, description="Messages ever posted, tombstones included.")
    latest_reply_time: Optional[str] = Field(default=None, description="createTime of the newest message.")


class Sender(BaseModel):
    """Chat-shaped author object copied from StaffMember at posting time."""

    name: str = Field(description="users/{id} of the author.")
    display_name: str = Field(description="Display name of the author at posting time.")
    type: SenderType = Field(default="HUMAN", description="HUMAN or BOT.")


class Message(BaseModel):
    """One internal utterance in a thread."""

    name: str = Field(description="Message reference spaces/AAQAnewsroom/messages/{id}.")
    thread_name: str = Field(description="Owning thread; a message never moves between threads.")
    thread_key: str = Field(description="Copy of the owning thread's reference key.")
    sender: Sender = Field(description="Immutable author attribution.")
    kind: MessageKind = Field(description="Closed message-kind vocabulary.")
    text: Optional[str] = Field(default=None, description="Plain-text body; null once tombstoned.")
    create_time: str = Field(description="RFC 3339 UTC posting time taken from current_time.")
    last_update_time: Optional[str] = Field(default=None, description="Time of the latest edit.")
    quoted_message_name: Optional[str] = Field(default=None, description="Message being replied to.")
    thread_reply: bool = Field(default=False, description="True when posted after the opening message.")
    client_assigned_message_id: Optional[str] = Field(default=None, description="Caller posting identifier.")
    delete_time: Optional[str] = Field(default=None, description="Tombstone time; null while live.")
    deletion_type: Optional[DeletionType] = Field(default=None, description="PURGED or TRASHED.")
    correction_assignment_ref: Optional[str] = Field(default=None, description="Bound CorrectionAssignment name.")


class MessageRevision(BaseModel):
    """Append-only record of superseded message wording and kind."""

    message_name: str = Field(description="The message whose wording was superseded.")
    superseded_text: Optional[str] = Field(default=None, description="Text carried before this edit.")
    superseded_kind: MessageKind = Field(description="Kind carried before this edit.")
    superseded_at: str = Field(description="RFC 3339 UTC time of the replacing edit.")
    edited_by_staff_id: str = Field(description="Staff member credited with the edit.")


class ReadState(BaseModel):
    """Per-(thread, staff) read horizon recorded by the operator."""

    thread_name: str = Field(description="Thread the receipt belongs to.")
    staff_id: str = Field(description="Staff member whose reading is recorded.")
    last_read_time: str = Field(description="Horizon, always a message createTime in that thread.")
    update_time: str = Field(description="RFC 3339 UTC time the horizon last advanced.")


class CorrectionAssignment(BaseModel):
    """Local record of an editor-approved correction hand-off."""

    name: str = Field(description="spaces/AAQAnewsroom/correctionAssignments/{id}.")
    thread_name: str = Field(description="Thread carrying the assignment and its completion.")
    assignment_message_name: str = Field(description="The correction_assignment message that created it.")
    assigning_staff_id: str = Field(description="Author of the assignment; holds assigning_editor role.")
    assignee_staff_id: str = Field(description="Active staff member responsible for the correction.")
    target_post_reference: str = Field(description="Peer-owned post reference recorded verbatim.")
    edition: Edition = Field(description="English or Spanish edition the correction belongs to.")
    instruction: str = Field(description="Correction wording as authored; immutable.")
    due_time: Optional[str] = Field(default=None, description="Optional UTC due instant.")
    status: CorrectionStatus = Field(default="open", description="open, completed or withdrawn.")
    status_changed_at: Optional[str] = Field(default=None, description="Closure time; null while open.")
    status_changed_by_staff_id: Optional[str] = Field(default=None, description="Who closed it.")
    completion_message_name: Optional[str] = Field(default=None, description="Closing message reference.")


def _default_staff() -> Dict[str, StaffMember]:
    rows = [
        ("users/1001", "Priya Raman", "day_editor"),
        ("users/1002", "Tomas Beck", "librarian"),
        ("users/1003", "Elena Ruiz", "translator"),
        ("users/1004", "Dana Whitcomb", "reporter"),
        ("users/1005", "Jonah Pike", "audience_editor"),
        ("users/1007", "Marcus Oyelaran", "assigning_editor"),
    ]
    return {
        staff_id: StaffMember(staff_id=staff_id, display_name=name, role=role)  # type: ignore[arg-type]
        for staff_id, name, role in rows
    }


class MainModel(BaseModel):
    """Complete DeskWire state."""

    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Environment clock; the runtime advances it and tools read it.",
    )
    thread_seq: int = Field(default=0, description="Last issued thread id number.")
    message_seq: int = Field(default=0, description="Last issued message id number.")
    correction_seq: int = Field(default=0, description="Last issued correction-assignment id number.")
    staff: Dict[str, StaffMember] = Field(default_factory=_default_staff, description="Staff directory.")
    threads: Dict[str, Thread] = Field(default_factory=dict, description="Threads by thread name.")
    messages: Dict[str, Message] = Field(default_factory=dict, description="Messages by message name.")
    message_revisions: Dict[str, List[MessageRevision]] = Field(
        default_factory=dict, description="Superseded wording by message name."
    )
    read_states: Dict[str, ReadState] = Field(default_factory=dict, description="Read receipts by thread+staff.")
    correction_assignments: Dict[str, CorrectionAssignment] = Field(
        default_factory=dict, description="Correction assignments by name."
    )


AUTHORING_POLICY = {
    "seed": ["/staff"],
    "advance": [],
    "protected": ["/current_time", "/thread_seq", "/message_seq", "/correction_seq"],
    "collections": {"/staff": {"key": "staff_id"}},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the domain invariants Seed/Advance could break on the staff directory."""
    roles = {
        "day_editor",
        "librarian",
        "reporter",
        "translator",
        "assigning_editor",
        "audience_editor",
    }
    staff = after.get("staff") or {}
    for key, row in staff.items():
        if not isinstance(row, dict):
            raise ValueError(f"staff[{key}] must be an object with staff_id, display_name and role")
        if row.get("staff_id") != key:
            raise ValueError(
                f"staff[{key}].staff_id must equal its dictionary key {key!r}, got {row.get('staff_id')!r}"
            )
        if row.get("role") not in roles:
            raise ValueError(f"staff[{key}].role {row.get('role')!r} must be one of {sorted(roles)}")
        if not isinstance(row.get("display_name"), str) or not row["display_name"]:
            raise ValueError(f"staff[{key}].display_name must be a non-empty string")
        if not isinstance(row.get("active"), bool):
            raise ValueError(f"staff[{key}].active must be a boolean")
    known = set(staff)
    for name, msg in (after.get("messages") or {}).items():
        sender = ((msg or {}).get("sender") or {}).get("name")
        if sender not in known:
            raise ValueError(
                f"messages[{name}].sender.name {sender!r} must name a staff row; use one of {sorted(known)}"
            )
    for name, thread in (after.get("threads") or {}).items():
        creator = (thread or {}).get("created_by_staff_id")
        if creator not in known:
            raise ValueError(
                f"threads[{name}].created_by_staff_id {creator!r} must name a staff row; use one of {sorted(known)}"
            )
    for key, receipt in (after.get("read_states") or {}).items():
        row = receipt or {}
        if row.get("staff_id") not in known:
            raise ValueError(
                f"read_states[{key}].staff_id {row.get('staff_id')!r} must name a staff row"
            )
    for name, assignment in (after.get("correction_assignments") or {}).items():
        for field_name in ("assigning_staff_id", "assignee_staff_id"):
            value = (assignment or {}).get(field_name)
            if value not in known:
                raise ValueError(
                    f"correction_assignments[{name}].{field_name} {value!r} must name a staff row"
                )
    seen: Dict[tuple, str] = {}
    for name, thread in (after.get("threads") or {}).items():
        pair = ((thread or {}).get("reference_type"), (thread or {}).get("reference_key"))
        if pair in seen:
            raise ValueError(
                f"threads[{name}] repeats the reference pair {pair} already held by threads[{seen[pair]}]"
            )
        seen[pair] = name


def _error(code: int, status: str, message: str, field: Optional[str] = None) -> dict:
    err = {"code": code, "message": message, "status": status}
    if field is not None:
        err["field"] = field
    return {"error": err}


def _to_dt(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _name_ordinal(name: str) -> int:
    tail = name.rsplit("-", 1)[-1]
    return int(tail) if tail.isdigit() else 0


def _read_state_key(thread_name: str, staff_id: str) -> str:
    return f"{thread_name}|{staff_id}"


def _decode_token(token: str) -> Optional[int]:
    if not token.startswith("tok-"):
        return None
    tail = token[4:]
    if not tail.isdigit():
        return None
    return int(tail)


def _paginate(items: List[dict], page_size: int, page_token: Optional[str]):
    offset = 0
    if page_token is not None:
        decoded = _decode_token(page_token)
        if decoded is None or decoded > len(items):
            return None, None, _error(
                400, "INVALID_ARGUMENT", "page_token is not valid for this channel.", "page_token"
            )
        offset = decoded
    page = items[offset : offset + page_size]
    next_token = f"tok-{offset + page_size}" if offset + page_size < len(items) else None
    return page, next_token, None


def _staff_wire(member: StaffMember) -> dict:
    return {
        "staffId": member.staff_id,
        "displayName": member.display_name,
        "role": member.role,
        "active": member.active,
        "senderType": member.sender_type,
    }


def _sender_wire(sender: Sender) -> dict:
    return {"name": sender.name, "displayName": sender.display_name, "type": sender.type}


def _thread_wire(thread: Thread) -> dict:
    return {
        "name": thread.name,
        "threadKey": thread.thread_key,
        "referenceType": thread.reference_type,
        "subject": thread.subject,
        "createTime": thread.create_time,
        "createdBy": thread.created_by_staff_id,
        "latestActivityTime": thread.latest_activity_time,
        "messageCount": thread.message_count,
        "latestReplyTime": thread.latest_reply_time,
    }


def _message_wire(message: Message, revisions: List[MessageRevision]) -> dict:
    return {
        "name": message.name,
        "thread": {"name": message.thread_name, "threadKey": message.thread_key},
        "space": dict(CHANNEL),
        "sender": _sender_wire(message.sender),
        "kind": message.kind,
        "text": message.text,
        "createTime": message.create_time,
        "lastUpdateTime": message.last_update_time,
        "threadReply": message.thread_reply,
        "quotedMessageMetadata": (
            {"name": message.quoted_message_name} if message.quoted_message_name else None
        ),
        "clientAssignedMessageId": message.client_assigned_message_id,
        "deleteTime": message.delete_time,
        "deletionMetadata": (
            {"deletionType": message.deletion_type} if message.deletion_type else None
        ),
        "correctionAssignment": (
            {"name": message.correction_assignment_ref} if message.correction_assignment_ref else None
        ),
        "revisions": [
            {
                "supersededText": row.superseded_text,
                "supersededKind": row.superseded_kind,
                "supersededAt": row.superseded_at,
                "editedBy": row.edited_by_staff_id,
            }
            for row in revisions
        ],
    }


def _assignment_wire(assignment: CorrectionAssignment) -> dict:
    return {
        "name": assignment.name,
        "threadName": assignment.thread_name,
        "assignmentMessageName": assignment.assignment_message_name,
        "assigningStaffId": assignment.assigning_staff_id,
        "assigneeStaffId": assignment.assignee_staff_id,
        "targetPostReference": assignment.target_post_reference,
        "edition": assignment.edition,
        "instruction": assignment.instruction,
        "dueTime": assignment.due_time,
        "status": assignment.status,
        "statusChangedAt": assignment.status_changed_at,
        "statusChangedBy": assignment.status_changed_by_staff_id,
        "completionMessageName": assignment.completion_message_name,
    }


def _read_state_wire(thread_name: str, staff_id: str, receipt: Optional[ReadState], unread: int) -> dict:
    return {
        "name": f"{thread_name}/threadReadState",
        "threadName": thread_name,
        "staffId": staff_id,
        "lastReadTime": receipt.last_read_time if receipt else None,
        "updateTime": receipt.update_time if receipt else None,
        "unreadCount": unread,
    }


class DeskWire:
    """Internal, non-public newsroom message channel."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ helpers
    def _now(self) -> str:
        return _iso(_to_dt(self.config.current_time))

    def _staff(self, staff_id: str) -> Optional[StaffMember]:
        return self.config.staff.get(staff_id)

    def _thread(self, thread_name: str) -> Optional[Thread]:
        return self.config.threads.get(thread_name)

    def _message(self, message_name: str) -> Optional[Message]:
        return self.config.messages.get(message_name)

    def _thread_messages(self, thread_name: str) -> List[Message]:
        rows = [m for m in self.config.messages.values() if m.thread_name == thread_name]
        rows.sort(key=lambda m: (_to_dt(m.create_time), _name_ordinal(m.name)))
        return rows

    def _unread(self, thread_name: str, staff_id: str) -> int:
        receipt = self.config.read_states.get(_read_state_key(thread_name, staff_id))
        horizon = _to_dt(receipt.last_read_time) if receipt else None
        count = 0
        for message in self._thread_messages(thread_name):
            if message.delete_time is not None:
                continue
            if message.sender.name == staff_id:
                continue
            if horizon is None or _to_dt(message.create_time) > horizon:
                count += 1
        return count

    def _message_wire(self, message: Message) -> dict:
        return _message_wire(message, self.config.message_revisions.get(message.name, []))

    def _thread_assignments(self, thread_name: str) -> List[CorrectionAssignment]:
        rows = [a for a in self.config.correction_assignments.values() if a.thread_name == thread_name]
        rows.sort(key=lambda a: _name_ordinal(a.name))
        return rows

    def _alloc_thread_name(self) -> str:
        number = self.config.thread_seq
        while True:
            number += 1
            candidate = f"{CHANNEL_NAME}/threads/th-{number}"
            if candidate not in self.config.threads:
                self.config.thread_seq = number
                return candidate

    def _alloc_message_name(self) -> str:
        number = self.config.message_seq
        while True:
            number += 1
            candidate = f"{CHANNEL_NAME}/messages/m-{number}"
            if candidate not in self.config.messages:
                self.config.message_seq = number
                return candidate

    def _alloc_assignment_name(self) -> str:
        number = self.config.correction_seq
        while True:
            number += 1
            candidate = f"{CHANNEL_NAME}/correctionAssignments/ca-{number}"
            if candidate not in self.config.correction_assignments:
                self.config.correction_seq = number
                return candidate

    def _staff_check(self, staff_id: object, field_name: str, require_active: bool):
        if not isinstance(staff_id, str):
            return None, _error(400, "INVALID_ARGUMENT", f"{field_name} must be a string.", field_name)
        member = self._staff(staff_id)
        if member is None:
            return None, _error(
                404, "NOT_FOUND", f"Staff member {staff_id} not found.", field_name
            )
        if require_active and not member.active:
            return None, _error(
                400, "INVALID_ARGUMENT", f"Staff member {staff_id} is inactive.", field_name
            )
        return member, None

    def _bump_thread(self, thread: Thread, create_time: str) -> None:
        thread.message_count += 1
        thread.latest_activity_time = create_time
        thread.latest_reply_time = create_time

    # ------------------------------------------------------------------- tools
    @tool
    def list_reference_data(self) -> dict:
        """Read every closed vocabulary and the staff directory needed before writing.

        Returns:
            The channel object, the display time zone, every staff record with role and active flag,
            and the closed message-kind, reference-type and edition vocabularies.
        """
        return {
            "channel": dict(CHANNEL),
            "timeZone": DISPLAY_TIME_ZONE,
            "staff": [_staff_wire(self.config.staff[key]) for key in sorted(self.config.staff)],
            "messageKinds": list(MESSAGE_KINDS),
            "referenceTypes": list(REFERENCE_TYPES),
            "editionLabels": list(EDITION_LABELS),
        }

    @tool
    def open_thread(
        self,
        reference_type: ReferenceType,
        reference_key: str,
        created_by_staff_id: str,
        subject: Optional[str] = None,
    ) -> dict:
        """Open the internal conversation for one carried peer reference.

        The reference key is stored verbatim and is never checked against TipLine, SourceIndex,
        StoryDesk, CopyDesk or FrontPage. A second thread for the same reference type and key is
        refused.

        Args:
            reference_type: assignment (TipLine assignment reference) or story (StoryDesk reference).
            reference_key: The peer-owned reference string, recorded verbatim, e.g. eastside-lead-lines.
            created_by_staff_id: Active staff id from list_reference_data who opens the thread.
            subject: Optional short subject line; omitted or null leaves the subject null.

        Returns:
            {"thread": {...}} with the server-assigned thread name every other write takes, or an
            error envelope {"error": {...}}.
        """
        if not isinstance(reference_type, str) or reference_type not in REFERENCE_TYPES:
            return _error(
                400,
                "INVALID_ARGUMENT",
                f"reference_type must be one of {', '.join(REFERENCE_TYPES)}.",
                "reference_type",
            )
        if not isinstance(reference_key, str):
            return _error(400, "INVALID_ARGUMENT", "reference_key must be a string.", "reference_key")
        if reference_key == "":
            return _error(400, "INVALID_ARGUMENT", "reference_key must not be empty.", "reference_key")
        if subject is not None and not isinstance(subject, str):
            return _error(400, "INVALID_ARGUMENT", "subject must be a string when supplied.", "subject")
        _, failure = self._staff_check(created_by_staff_id, "created_by_staff_id", True)
        if failure:
            return failure
        for existing in self.config.threads.values():
            if existing.reference_type == reference_type and existing.thread_key == reference_key:
                return _error(
                    409,
                    "ALREADY_EXISTS",
                    f"A thread already exists for {reference_type} '{reference_key}'.",
                    "reference_key",
                )
        create_time = self._now()
        thread = Thread(
            name=self._alloc_thread_name(),
            thread_key=reference_key,
            reference_type=reference_type,  # type: ignore[arg-type]
            subject=subject,
            create_time=create_time,
            created_by_staff_id=created_by_staff_id,
            latest_activity_time=create_time,
            message_count=0,
            latest_reply_time=None,
        )
        self.config.threads[thread.name] = thread
        return {"thread": _thread_wire(thread)}

    @tool
    def list_threads(
        self,
        reference_type: Optional[ReferenceType] = None,
        reference_key: Optional[str] = None,
        assignee_staff_id: Optional[str] = None,
        unread_for_staff_id: Optional[str] = None,
        updated_after: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        page_size: int = 25,
        page_token: Optional[str] = None,
    ) -> dict:
        """Find threads by carried reference, assignee or unread state.

        Filters combine with AND; omitted filters do not restrict. Results are ordered by latest
        activity, newest first, and never include message bodies.

        Args:
            reference_type: Optional filter, assignment or story.
            reference_key: Optional exact peer reference key as supplied to open_thread.
            assignee_staff_id: Optional staff id that appears as assignee on a correction assignment.
            unread_for_staff_id: Optional staff id; keeps threads with a live message after that
                member's read horizon that they did not author.
            updated_after: Optional RFC 3339 instant; keeps threads whose latest activity is at or after it.
            page_size: Maximum threads to return, 1-100; defaults to 25.
            page_token: Opaque nextPageToken from a previous list_threads response.

        Returns:
            {"threads": [...], "nextPageToken": null} of thread headers, or an error envelope.
        """
        if reference_type is not None:
            if not isinstance(reference_type, str) or reference_type not in REFERENCE_TYPES:
                return _error(
                    400,
                    "INVALID_ARGUMENT",
                    f"reference_type must be one of {', '.join(REFERENCE_TYPES)}.",
                    "reference_type",
                )
        if reference_key is not None and not isinstance(reference_key, str):
            return _error(400, "INVALID_ARGUMENT", "reference_key must be a string.", "reference_key")
        if assignee_staff_id is not None:
            _, failure = self._staff_check(assignee_staff_id, "assignee_staff_id", False)
            if failure:
                return failure
        if unread_for_staff_id is not None:
            _, failure = self._staff_check(unread_for_staff_id, "unread_for_staff_id", False)
            if failure:
                return failure
        threshold = None
        if updated_after is not None:
            if not isinstance(updated_after, str):
                return _error(
                    400, "INVALID_ARGUMENT", "updated_after must be an RFC 3339 string.", "updated_after"
                )
            try:
                threshold = _to_dt(updated_after)
            except ValueError:
                return _error(
                    400, "INVALID_ARGUMENT", "updated_after must be an RFC 3339 instant.", "updated_after"
                )
        if not _is_int(page_size) or page_size < 1 or page_size > 100:
            return _error(400, "INVALID_ARGUMENT", "page_size must be an integer from 1 to 100.", "page_size")
        if page_token is not None and not isinstance(page_token, str):
            return _error(400, "INVALID_ARGUMENT", "page_token must be a string.", "page_token")

        rows: List[Thread] = []
        for thread in self.config.threads.values():
            if reference_type is not None and thread.reference_type != reference_type:
                continue
            if reference_key is not None and thread.thread_key != reference_key:
                continue
            if assignee_staff_id is not None:
                if not any(
                    a.assignee_staff_id == assignee_staff_id for a in self._thread_assignments(thread.name)
                ):
                    continue
            if unread_for_staff_id is not None:
                if self._unread(thread.name, unread_for_staff_id) == 0:
                    continue
            if threshold is not None and _to_dt(thread.latest_activity_time) < threshold:
                continue
            rows.append(thread)
        rows.sort(key=lambda t: t.name)
        rows.sort(key=lambda t: _to_dt(t.latest_activity_time), reverse=True)
        payload = [_thread_wire(t) for t in rows]
        page, next_token, failure = _paginate(payload, page_size, page_token)
        if failure:
            return failure
        return {"threads": page, "nextPageToken": next_token}


    @tool
    def get_thread(
        self,
        thread_name: str,
        include_deleted: bool = False,
        read_state_staff_id: Optional[str] = None,
    ) -> dict:
        """Read one internal conversation in full: header, messages, correction work and receipts.

        Args:
            thread_name: Thread reference from open_thread or list_threads.
            include_deleted: Whether tombstoned messages are returned with text null; defaults to false.
            read_state_staff_id: Optional staff id limiting readStates to that member's receipt.

        Returns:
            {"thread": {...}, "messages": [...], "correctionAssignments": [...], "readStates": [...]}
            with messages in creation order, or an error envelope.
        """
        if not isinstance(thread_name, str):
            return _error(400, "INVALID_ARGUMENT", "thread_name must be a string.", "thread_name")
        thread = self._thread(thread_name)
        if thread is None:
            return _error(404, "NOT_FOUND", f"Thread {thread_name} not found.", "thread_name")
        if not isinstance(include_deleted, bool):
            return _error(
                400, "INVALID_ARGUMENT", "include_deleted must be a boolean.", "include_deleted"
            )
        if read_state_staff_id is not None:
            _, failure = self._staff_check(read_state_staff_id, "read_state_staff_id", False)
            if failure:
                return failure
        messages = []
        for message in self._thread_messages(thread_name):
            if message.delete_time is not None and not include_deleted:
                continue
            messages.append(self._message_wire(message))
        receipts = []
        for key in sorted(self.config.read_states):
            receipt = self.config.read_states[key]
            if receipt.thread_name != thread_name:
                continue
            if read_state_staff_id is not None and receipt.staff_id != read_state_staff_id:
                continue
            receipts.append(
                _read_state_wire(
                    thread_name,
                    receipt.staff_id,
                    receipt,
                    self._unread(thread_name, receipt.staff_id),
                )
            )
        return {
            "thread": _thread_wire(thread),
            "messages": messages,
            "correctionAssignments": [_assignment_wire(a) for a in self._thread_assignments(thread_name)],
            "readStates": receipts,
        }

    @tool
    def post_message(
        self,
        thread_name: str,
        sender_staff_id: str,
        kind: DiscussionKind,
        text: str,
        quoted_message_name: Optional[str] = None,
        client_assigned_message_id: Optional[str] = None,
    ) -> dict:
        """Record one internal utterance in a thread, attributed to the staff member who said it.

        The posting time is always the environment clock and can never be supplied. A pasted
        document line or timecode stays plain text and creates no citation.

        Args:
            thread_name: Thread reference from open_thread or list_threads.
            sender_staff_id: Active staff id credited as the author; immutable afterwards.
            kind: verification_question, answer or note.
            text: Plain-text body; must not be empty.
            quoted_message_name: Optional live message in the same thread being replied to.
            client_assigned_message_id: Optional caller-chosen posting identifier, unique in the channel.

        Returns:
            {"message": {...}} with the new message reference, or an error envelope (ALREADY_EXISTS
            for a reused client_assigned_message_id).
        """
        if not isinstance(thread_name, str):
            return _error(400, "INVALID_ARGUMENT", "thread_name must be a string.", "thread_name")
        thread = self._thread(thread_name)
        if thread is None:
            return _error(404, "NOT_FOUND", f"Thread {thread_name} not found.", "thread_name")
        member, failure = self._staff_check(sender_staff_id, "sender_staff_id", True)
        if failure:
            return failure
        if not isinstance(kind, str) or kind not in MESSAGE_KINDS:
            return _error(
                400,
                "INVALID_ARGUMENT",
                f"kind must be one of {', '.join(MESSAGE_KINDS)}.",
                "kind",
            )
        if kind not in DISCUSSION_KINDS:
            return _error(
                400,
                "INVALID_ARGUMENT",
                "kind must be verification_question, answer or note; correction kinds are "
                "recorded by assign_correction, complete_correction or withdraw_correction.",
                "kind",
            )
        if not isinstance(text, str):
            return _error(400, "INVALID_ARGUMENT", "text must be a string.", "text")
        if text == "":
            return _error(400, "INVALID_ARGUMENT", "text must not be empty.", "text")
        quoted: Optional[Message] = None
        if quoted_message_name is not None:
            if not isinstance(quoted_message_name, str):
                return _error(
                    400, "INVALID_ARGUMENT", "quoted_message_name must be a string.", "quoted_message_name"
                )
            quoted = self._message(quoted_message_name)
            if quoted is None:
                return _error(
                    404, "NOT_FOUND", f"Message {quoted_message_name} not found.", "quoted_message_name"
                )
            if quoted.thread_name != thread_name:
                return _error(
                    400,
                    "INVALID_ARGUMENT",
                    f"Message {quoted_message_name} belongs to another thread.",
                    "quoted_message_name",
                )
            if quoted.delete_time is not None:
                return _error(
                    400,
                    "INVALID_ARGUMENT",
                    f"Message {quoted_message_name} is tombstoned and cannot be quoted.",
                    "quoted_message_name",
                )
        if client_assigned_message_id is not None:
            if not isinstance(client_assigned_message_id, str):
                return _error(
                    400,
                    "INVALID_ARGUMENT",
                    "client_assigned_message_id must be a string.",
                    "client_assigned_message_id",
                )
            if client_assigned_message_id == "":
                return _error(
                    400,
                    "INVALID_ARGUMENT",
                    "client_assigned_message_id must not be empty.",
                    "client_assigned_message_id",
                )
            for existing in self.config.messages.values():
                if existing.client_assigned_message_id == client_assigned_message_id:
                    return _error(
                        409,
                        "ALREADY_EXISTS",
                        f"Message with clientAssignedMessageId '{client_assigned_message_id}' already exists.",
                        "client_assigned_message_id",
                    )
        create_time = self._now()
        message = Message(
            name=self._alloc_message_name(),
            thread_name=thread.name,
            thread_key=thread.thread_key,
            sender=Sender(name=member.staff_id, display_name=member.display_name, type=member.sender_type),
            kind=kind,  # type: ignore[arg-type]
            text=text,
            create_time=create_time,
            quoted_message_name=quoted_message_name,
            thread_reply=thread.message_count > 0,
            client_assigned_message_id=client_assigned_message_id,
        )
        self.config.messages[message.name] = message
        self._bump_thread(thread, create_time)
        return {"message": self._message_wire(message)}

    @tool
    def list_messages(
        self,
        thread_name: str,
        show_deleted: bool = False,
        created_after: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        order_by: Literal["create_time_asc", "create_time_desc"] = "create_time_asc",
        page_size: int = 25,
        page_token: Optional[str] = None,
    ) -> dict:
        """Page through one thread's messages in order, including tombstones when asked.

        Args:
            thread_name: Thread reference to list messages from.
            show_deleted: Include tombstoned messages with text null; defaults to false.
            created_after: Optional RFC 3339 instant; keeps messages created strictly after it.
            order_by: create_time_asc (default) or create_time_desc.
            page_size: Maximum messages to return, 1-1000; defaults to 25.
            page_token: Opaque nextPageToken from a previous list_messages response.

        Returns:
            {"messages": [...], "nextPageToken": null} with retained wording revisions inline,
            or an error envelope.
        """
        if not isinstance(thread_name, str):
            return _error(400, "INVALID_ARGUMENT", "thread_name must be a string.", "thread_name")
        thread = self._thread(thread_name)
        if thread is None:
            return _error(404, "NOT_FOUND", f"Thread {thread_name} not found.", "thread_name")
        if not isinstance(show_deleted, bool):
            return _error(400, "INVALID_ARGUMENT", "show_deleted must be a boolean.", "show_deleted")
        if not isinstance(order_by, str) or order_by not in ("create_time_asc", "create_time_desc"):
            return _error(
                400,
                "INVALID_ARGUMENT",
                "order_by must be create_time_asc or create_time_desc.",
                "order_by",
            )
        threshold = None
        if created_after is not None:
            if not isinstance(created_after, str):
                return _error(
                    400, "INVALID_ARGUMENT", "created_after must be an RFC 3339 string.", "created_after"
                )
            try:
                threshold = _to_dt(created_after)
            except ValueError:
                return _error(
                    400, "INVALID_ARGUMENT", "created_after must be an RFC 3339 instant.", "created_after"
                )
        if not _is_int(page_size) or page_size < 1 or page_size > 1000:
            return _error(
                400, "INVALID_ARGUMENT", "page_size must be an integer from 1 to 1000.", "page_size"
            )
        if page_token is not None and not isinstance(page_token, str):
            return _error(400, "INVALID_ARGUMENT", "page_token must be a string.", "page_token")
        rows = []
        for message in self._thread_messages(thread_name):
            if message.delete_time is not None and not show_deleted:
                continue
            if threshold is not None and _to_dt(message.create_time) <= threshold:
                continue
            rows.append(message)
        if order_by == "create_time_desc":
            rows.reverse()
        payload = [self._message_wire(m) for m in rows]
        page, next_token, failure = _paginate(payload, page_size, page_token)
        if failure:
            return failure
        return {"messages": page, "nextPageToken": next_token}

    @tool
    def get_message(self, message_name: str) -> dict:
        """Read one internal message by reference, including retained wording and tombstone state.

        Args:
            message_name: Message reference from post_message, list_messages or get_thread.

        Returns:
            {"message": {...}} with sender, kind, text (null when tombstoned), times, quoted
            message, bound correction assignment and revisions, or an error envelope.
        """
        if not isinstance(message_name, str):
            return _error(400, "INVALID_ARGUMENT", "message_name must be a string.", "message_name")
        message = self._message(message_name)
        if message is None:
            return _error(404, "NOT_FOUND", f"Message {message_name} not found.", "message_name")
        return {"message": self._message_wire(message)}

    @tool
    def update_message(
        self,
        message_name: str,
        edited_by_staff_id: str,
        text: Optional[str] = None,
        kind: Optional[DiscussionKind] = None,
    ) -> dict:
        """Correct the wording or kind of a posted internal message, keeping the earlier wording.

        Only verification_question, answer and note messages are editable; correction messages are
        bound to their assignment record. The superseded wording is appended to the message's
        retained history and the thread's latest activity is unchanged.

        Args:
            message_name: Message reference from post_message or list_messages.
            edited_by_staff_id: Active staff id credited with the edit in the retained history.
            text: Replacement plain-text body; must not be empty when supplied.
            kind: Replacement kind, one of verification_question, answer, note.

        Returns:
            {"message": {...}} with the new wording, lastUpdateTime and revisions, or an error envelope.
        """
        if not isinstance(message_name, str):
            return _error(400, "INVALID_ARGUMENT", "message_name must be a string.", "message_name")
        message = self._message(message_name)
        if message is None:
            return _error(404, "NOT_FOUND", f"Message {message_name} not found.", "message_name")
        _, failure = self._staff_check(edited_by_staff_id, "edited_by_staff_id", True)
        if failure:
            return failure
        if text is None and kind is None:
            return _error(
                400, "INVALID_ARGUMENT", "At least one of text or kind must be supplied.", "text"
            )
        if text is not None:
            if not isinstance(text, str):
                return _error(400, "INVALID_ARGUMENT", "text must be a string.", "text")
            if text == "":
                return _error(400, "INVALID_ARGUMENT", "text must not be empty.", "text")
        if kind is not None:
            if not isinstance(kind, str) or kind not in DISCUSSION_KINDS:
                return _error(
                    400,
                    "INVALID_ARGUMENT",
                    f"kind must be one of {', '.join(DISCUSSION_KINDS)}.",
                    "kind",
                )
        if message.kind not in DISCUSSION_KINDS:
            return _error(
                400,
                "INVALID_ARGUMENT",
                f"Message kind {message.kind} cannot be edited.",
                "message_name",
            )
        if message.delete_time is not None:
            return _error(
                400, "INVALID_ARGUMENT", f"Message {message_name} is deleted and cannot be edited.", "message_name"
            )
        edited_at = self._now()
        revision = MessageRevision(
            message_name=message.name,
            superseded_text=message.text,
            superseded_kind=message.kind,
            superseded_at=edited_at,
            edited_by_staff_id=edited_by_staff_id,
        )
        self.config.message_revisions.setdefault(message.name, []).append(revision)
        if text is not None:
            message.text = text
        if kind is not None:
            message.kind = kind  # type: ignore[assignment]
        message.last_update_time = edited_at
        self.config.messages[message.name] = message
        return {"message": self._message_wire(message)}

    @tool
    def delete_message(self, message_name: str, deleted_by_staff_id: str) -> dict:
        """Tombstone a misposted internal message, keeping sender, time, kind and history readable.

        The recovery for a wrong thread or wrong sender is a fresh post, never a move or
        reattribution. The tombstone stays listable with text null and never changes another
        message or a correction assignment's status.

        Args:
            message_name: Message reference to tombstone.
            deleted_by_staff_id: Active staff id performing the deletion.

        Returns:
            {"message": {...}} with deleteTime and deletionMetadata set, or an error envelope.
        """
        if not isinstance(message_name, str):
            return _error(400, "INVALID_ARGUMENT", "message_name must be a string.", "message_name")
        message = self._message(message_name)
        if message is None:
            return _error(404, "NOT_FOUND", f"Message {message_name} not found.", "message_name")
        _, failure = self._staff_check(deleted_by_staff_id, "deleted_by_staff_id", True)
        if failure:
            return failure
        if message.delete_time is not None:
            return _error(
                400, "INVALID_ARGUMENT", f"Message {message_name} is already deleted.", "message_name"
            )
        message.delete_time = self._now()
        message.deletion_type = "PURGED"
        message.text = None
        self.config.messages[message.name] = message
        return {"message": self._message_wire(message)}

    @tool
    def mark_thread_read(
        self,
        thread_name: str,
        staff_id: str,
        through_message_name: Optional[str] = None,
    ) -> dict:
        """Record how far a named staff member has read a thread.

        The horizon only advances and always equals the createTime of a live message in that
        thread; omitting the message advances it to the thread's latest message. Recording a
        receipt changes no message and no correction assignment.

        Args:
            thread_name: Thread reference whose read horizon is recorded.
            staff_id: Active staff id from list_reference_data whose reading is recorded.
            through_message_name: Optional live message in this thread to advance to.

        Returns:
            {"readState": {...}} with lastReadTime, updateTime and unreadCount, or an error envelope.
        """
        if not isinstance(thread_name, str):
            return _error(400, "INVALID_ARGUMENT", "thread_name must be a string.", "thread_name")
        thread = self._thread(thread_name)
        if thread is None:
            return _error(404, "NOT_FOUND", f"Thread {thread_name} not found.", "thread_name")
        _, failure = self._staff_check(staff_id, "staff_id", True)
        if failure:
            return failure
        messages = self._thread_messages(thread_name)
        if not messages:
            return _error(
                400,
                "INVALID_ARGUMENT",
                f"Thread {thread_name} has no message to read through.",
                "thread_name",
            )
        latest = messages[-1]
        target = latest
        if through_message_name is not None:
            if not isinstance(through_message_name, str):
                return _error(
                    400, "INVALID_ARGUMENT", "through_message_name must be a string.", "through_message_name"
                )
            candidate = self._message(through_message_name)
            if candidate is None:
                return _error(
                    404, "NOT_FOUND", f"Message {through_message_name} not found.", "through_message_name"
                )
            if candidate.thread_name != thread_name:
                return _error(
                    400,
                    "INVALID_ARGUMENT",
                    f"Message {through_message_name} belongs to another thread.",
                    "through_message_name",
                )
            if candidate.delete_time is not None:
                return _error(
                    400,
                    "INVALID_ARGUMENT",
                    f"Message {through_message_name} is tombstoned and cannot set a read horizon.",
                    "through_message_name",
                )
            target = candidate
        horizon = _to_dt(target.create_time)
        if horizon > _to_dt(latest.create_time):
            return _error(
                400,
                "INVALID_ARGUMENT",
                "lastReadTime cannot be later than the thread's latest message.",
                "through_message_name",
            )
        key = _read_state_key(thread_name, staff_id)
        receipt = self.config.read_states.get(key)
        if receipt is not None and horizon < _to_dt(receipt.last_read_time):
            return _error(
                400,
                "INVALID_ARGUMENT",
                f"lastReadTime cannot move earlier than {receipt.last_read_time}.",
                "through_message_name",
            )
        if receipt is None:
            receipt = ReadState(
                thread_name=thread_name,
                staff_id=staff_id,
                last_read_time=target.create_time,
                update_time=self._now(),
            )
        else:
            receipt.last_read_time = target.create_time
            receipt.update_time = self._now()
        self.config.read_states[key] = receipt
        return {
            "readState": _read_state_wire(
                thread_name, staff_id, receipt, self._unread(thread_name, staff_id)
            )
        }

    @tool
    def get_read_state(self, thread_name: str, staff_id: str) -> dict:
        """Read one staff member's read horizon and derived unread count for a thread.

        With no recorded receipt, lastReadTime is null and every live message not authored by that
        staff member counts as unread. Own messages never count as unread.

        Args:
            thread_name: Thread reference to read the receipt from.
            staff_id: Staff id from list_reference_data whose receipt is requested.

        Returns:
            {"readState": {...}} with lastReadTime, updateTime and unreadCount, or an error envelope.
        """
        if not isinstance(thread_name, str):
            return _error(400, "INVALID_ARGUMENT", "thread_name must be a string.", "thread_name")
        thread = self._thread(thread_name)
        if thread is None:
            return _error(404, "NOT_FOUND", f"Thread {thread_name} not found.", "thread_name")
        _, failure = self._staff_check(staff_id, "staff_id", False)
        if failure:
            return failure
        receipt = self.config.read_states.get(_read_state_key(thread_name, staff_id))
        return {
            "readState": _read_state_wire(
                thread_name, staff_id, receipt, self._unread(thread_name, staff_id)
            )
        }

    def _post_correction_message(
        self, thread: Thread, member: StaffMember, kind: str, text: str, assignment_ref: str
    ) -> Message:
        create_time = self._now()
        message = Message(
            name=self._alloc_message_name(),
            thread_name=thread.name,
            thread_key=thread.thread_key,
            sender=Sender(name=member.staff_id, display_name=member.display_name, type=member.sender_type),
            kind=kind,  # type: ignore[arg-type]
            text=text,
            create_time=create_time,
            thread_reply=thread.message_count > 0,
            correction_assignment_ref=assignment_ref,
        )
        self.config.messages[message.name] = message
        self._bump_thread(thread, create_time)
        return message

    @tool
    def assign_correction(
        self,
        thread_name: str,
        assigning_staff_id: str,
        assignee_staff_id: str,
        target_post_reference: str,
        edition: Edition,
        instruction: str,
        due_local_time: Optional[str] = None,
    ) -> dict:
        """Record an editor's correction hand-off in a thread as a trackable open assignment.

        Only a staff member whose role is assigning_editor may author one. The target post
        reference is stored verbatim and never checked against FrontPage or CopyDesk, so it may
        name a post that is not yet published. The assignment never publishes or corrects
        anything publicly, and a message here is never a citation.

        Args:
            thread_name: Thread reference carrying the assignment.
            assigning_staff_id: Active staff id whose role is assigning_editor.
            assignee_staff_id: Active staff id responsible for the correction.
            target_post_reference: Peer-owned post reference recorded verbatim, e.g. post-eastside-lead-lines.
            edition: English or Spanish, the edition the correction belongs to.
            instruction: The correction wording as authored; non-empty and immutable afterwards.
            due_local_time: Optional Arden Falls local due time `YYYY-MM-DDTHH:MM` (America/New_York).

        Returns:
            {"message": {...}, "correctionAssignment": {...}} with the assignment name and status
            open, or an error envelope.
        """
        if not isinstance(thread_name, str):
            return _error(400, "INVALID_ARGUMENT", "thread_name must be a string.", "thread_name")
        thread = self._thread(thread_name)
        if thread is None:
            return _error(404, "NOT_FOUND", f"Thread {thread_name} not found.", "thread_name")
        assigning, failure = self._staff_check(assigning_staff_id, "assigning_staff_id", True)
        if failure:
            return failure
        if assigning.role != "assigning_editor":
            return _error(
                403,
                "PERMISSION_DENIED",
                "Only a staff member with role assigning_editor may assign a correction.",
                "assigning_staff_id",
            )
        assignee, failure = self._staff_check(assignee_staff_id, "assignee_staff_id", True)
        if failure:
            return failure
        if not isinstance(target_post_reference, str):
            return _error(
                400, "INVALID_ARGUMENT", "target_post_reference must be a string.", "target_post_reference"
            )
        if target_post_reference == "":
            return _error(
                400, "INVALID_ARGUMENT", "target_post_reference must not be empty.", "target_post_reference"
            )
        if not isinstance(edition, str) or edition not in EDITION_LABELS:
            return _error(
                400,
                "INVALID_ARGUMENT",
                f"edition must be one of {', '.join(EDITION_LABELS)}.",
                "edition",
            )
        if not isinstance(instruction, str):
            return _error(400, "INVALID_ARGUMENT", "instruction must be a string.", "instruction")
        if instruction == "":
            return _error(400, "INVALID_ARGUMENT", "instruction must not be empty.", "instruction")
        due_time: Optional[str] = None
        if due_local_time is not None:
            if not isinstance(due_local_time, str):
                return _error(
                    400, "INVALID_ARGUMENT", "due_local_time must be a string.", "due_local_time"
                )
            try:
                local = datetime.strptime(due_local_time, "%Y-%m-%dT%H:%M")
            except ValueError:
                return _error(
                    400,
                    "INVALID_ARGUMENT",
                    "due_local_time must be an Arden Falls local time formatted YYYY-MM-DDTHH:MM.",
                    "due_local_time",
                )
            if local.strftime("%Y-%m-%dT%H:%M") != due_local_time:
                return _error(
                    400,
                    "INVALID_ARGUMENT",
                    "due_local_time must be an Arden Falls local time formatted YYYY-MM-DDTHH:MM.",
                    "due_local_time",
                )
            due_moment = local.replace(tzinfo=DISPLAY_TZ).astimezone(UTC)
            if due_moment < _to_dt(self.config.current_time):
                return _error(
                    400,
                    "INVALID_ARGUMENT",
                    "due_local_time must not be earlier than the current time.",
                    "due_local_time",
                )
            due_time = _iso(due_moment)
        name = self._alloc_assignment_name()
        message = self._post_correction_message(
            thread, assigning, "correction_assignment", instruction, name
        )
        assignment = CorrectionAssignment(
            name=name,
            thread_name=thread.name,
            assignment_message_name=message.name,
            assigning_staff_id=assigning.staff_id,
            assignee_staff_id=assignee.staff_id,
            target_post_reference=target_post_reference,
            edition=edition,  # type: ignore[arg-type]
            instruction=instruction,
            due_time=due_time,
            status="open",
        )
        self.config.correction_assignments[name] = assignment
        return {"message": self._message_wire(message), "correctionAssignment": _assignment_wire(assignment)}

    @tool
    def complete_correction(self, assignment_name: str, completed_by_staff_id: str, note: str) -> dict:
        """Close an open correction assignment as completed, recording a completion message.

        The completing staff member must be the assignee or the assigning editor. Completion
        records internal hand-off only: it never publishes, edits or verifies anything publicly.

        Args:
            assignment_name: CorrectionAssignment name from assign_correction or
                list_correction_assignments.
            completed_by_staff_id: Active staff id; must be the assignee or the assigning editor.
            note: Completion note recorded as the correction_completion message text; non-empty.

        Returns:
            {"message": {...}, "correctionAssignment": {...}} with status completed, or an error envelope.
        """
        return self._close_correction(assignment_name, completed_by_staff_id, note, "completed")

    @tool
    def withdraw_correction(self, assignment_name: str, withdrawn_by_staff_id: str, reason: str) -> dict:
        """Withdraw an open correction assignment, keeping its instruction and target readable.

        Only a staff member whose role is assigning_editor may withdraw. A replacement is a new
        assign_correction call, never an edit of this closed record, and no public post is touched.

        Args:
            assignment_name: Open CorrectionAssignment name to withdraw.
            withdrawn_by_staff_id: Active staff id whose role is assigning_editor.
            reason: Reason recorded as the correction_completion message text; non-empty.

        Returns:
            {"message": {...}, "correctionAssignment": {...}} with status withdrawn, or an error envelope.
        """
        return self._close_correction(assignment_name, withdrawn_by_staff_id, reason, "withdrawn")

    @tool
    def list_correction_assignments(
        self,
        thread_name: Optional[str] = None,
        status: Optional[CorrectionStatus] = None,
        assignee_staff_id: Optional[str] = None,
        edition: Optional[Edition] = None,
        target_post_reference: Optional[str] = None,
        page_size: int = 25,
        page_token: Optional[str] = None,
    ) -> dict:
        """Find correction assignments by thread, status, assignee, edition or post reference.

        Filters combine with AND and omitted filters do not restrict. Terminal assignments stay
        returned with their instruction and target intact.

        Args:
            thread_name: Optional thread reference to limit results.
            status: Optional filter, open, completed or withdrawn.
            assignee_staff_id: Optional staff id of the assignee.
            edition: Optional edition filter, English or Spanish.
            target_post_reference: Optional exact post reference recorded on the assignment.
            page_size: Maximum assignments to return, 1-100; defaults to 25.
            page_token: Opaque nextPageToken from a previous list_correction_assignments response.

        Returns:
            {"correctionAssignments": [...], "nextPageToken": null} ordered by assignment message
            time, or an error envelope.
        """
        if thread_name is not None:
            if not isinstance(thread_name, str):
                return _error(400, "INVALID_ARGUMENT", "thread_name must be a string.", "thread_name")
            if self._thread(thread_name) is None:
                return _error(404, "NOT_FOUND", f"Thread {thread_name} not found.", "thread_name")
        if status is not None:
            if not isinstance(status, str) or status not in CORRECTION_STATUSES:
                return _error(
                    400,
                    "INVALID_ARGUMENT",
                    f"status must be one of {', '.join(CORRECTION_STATUSES)}.",
                    "status",
                )
        if assignee_staff_id is not None:
            _, failure = self._staff_check(assignee_staff_id, "assignee_staff_id", False)
            if failure:
                return failure
        if edition is not None:
            if not isinstance(edition, str) or edition not in EDITION_LABELS:
                return _error(
                    400,
                    "INVALID_ARGUMENT",
                    f"edition must be one of {', '.join(EDITION_LABELS)}.",
                    "edition",
                )
        if target_post_reference is not None and not isinstance(target_post_reference, str):
            return _error(
                400, "INVALID_ARGUMENT", "target_post_reference must be a string.", "target_post_reference"
            )
        if not _is_int(page_size) or page_size < 1 or page_size > 100:
            return _error(400, "INVALID_ARGUMENT", "page_size must be an integer from 1 to 100.", "page_size")
        if page_token is not None and not isinstance(page_token, str):
            return _error(400, "INVALID_ARGUMENT", "page_token must be a string.", "page_token")
        rows = []
        for assignment in self.config.correction_assignments.values():
            if thread_name is not None and assignment.thread_name != thread_name:
                continue
            if status is not None and assignment.status != status:
                continue
            if assignee_staff_id is not None and assignment.assignee_staff_id != assignee_staff_id:
                continue
            if edition is not None and assignment.edition != edition:
                continue
            if (
                target_post_reference is not None
                and assignment.target_post_reference != target_post_reference
            ):
                continue
            rows.append(assignment)
        rows.sort(
            key=lambda a: (
                _to_dt(self.config.messages[a.assignment_message_name].create_time)
                if a.assignment_message_name in self.config.messages
                else _to_dt(self.config.current_time),
                _name_ordinal(a.name),
            )
        )
        payload = [_assignment_wire(a) for a in rows]
        page, next_token, failure = _paginate(payload, page_size, page_token)
        if failure:
            return failure
        return {"correctionAssignments": page, "nextPageToken": next_token}

    def _close_correction(
        self, assignment_name: str, staff_id: str, note: str, outcome: str
    ) -> dict:
        if not isinstance(assignment_name, str):
            return _error(400, "INVALID_ARGUMENT", "assignment_name must be a string.", "assignment_name")
        assignment = self.config.correction_assignments.get(assignment_name)
        if assignment is None:
            return _error(
                404, "NOT_FOUND", f"CorrectionAssignment {assignment_name} not found.", "assignment_name"
            )
        staff_field = "completed_by_staff_id" if outcome == "completed" else "withdrawn_by_staff_id"
        member, failure = self._staff_check(staff_id, staff_field, True)
        if failure:
            return failure
        if outcome == "withdrawn" and member.role != "assigning_editor":
            return _error(
                403,
                "PERMISSION_DENIED",
                "Only a staff member with role assigning_editor may withdraw a correction.",
                staff_field,
            )
        if outcome == "completed" and staff_id not in (
            assignment.assignee_staff_id,
            assignment.assigning_staff_id,
        ):
            return _error(
                403,
                "PERMISSION_DENIED",
                "Only the assignee or the assigning editor may complete this correction.",
                staff_field,
            )
        if assignment.status != "open":
            return _error(
                400,
                "FAILED_PRECONDITION",
                f"Assignment {assignment_name} is already {assignment.status}.",
                "assignment_name",
            )
        if not isinstance(note, str):
            return _error(400, "INVALID_ARGUMENT", "note must be a string.", "note")
        if note == "":
            return _error(400, "INVALID_ARGUMENT", "note must not be empty.", "note")
        thread = self._thread(assignment.thread_name)
        if thread is None:
            return _error(
                404, "NOT_FOUND", f"Thread {assignment.thread_name} not found.", "assignment_name"
            )
        message = self._post_correction_message(
            thread, member, "correction_completion", note, assignment.name
        )
        assignment.status = outcome  # type: ignore[assignment]
        assignment.status_changed_at = message.create_time
        assignment.status_changed_by_staff_id = member.staff_id
        assignment.completion_message_name = message.name
        self.config.correction_assignments[assignment.name] = assignment
        return {"message": self._message_wire(message), "correctionAssignment": _assignment_wire(assignment)}

DATABASE_SCHEMA = [
    StaffMember,
    Thread,
    Sender,
    Message,
    MessageRevision,
    ReadState,
    CorrectionAssignment,
    MainModel,
]

TOOL_CLASS = DeskWire
