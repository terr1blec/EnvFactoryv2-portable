"""PulseChannel - the SupportPulse member holding Kestrel Outfitters' Slack-style team channel workspace.

Dana Whitfield (support operations analyst) discovers #support-quality, reads its history and
the user roster, posts the Week 28 Retail Support figures (or a later correction) verbatim under
her session identity, and re-reads exact text, author and server-assigned timestamp. A successful
post never substitutes for a correct one: PulseChannel validates no business content at all.
"""

import base64
import re
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple, TypeVar

from pydantic import BaseModel, Field

from src.utils.decorator import tool


OPENING_TIME = "2026-07-20T14:00:00+00:00"
SESSION_USER_ID = "U07DWHTF1"
MAX_TEXT_LENGTH = 40000
MAX_LIMIT = 1000

_TS_RE = re.compile(r"^(\d+)\.(\d{6})$")
ItemT = TypeVar("ItemT")


def _refuse(error: str) -> dict:
    """Slack-style method-level error envelope (HTTP-style 200 with ok:false)."""
    return {"ok": False, "error": error}


def _parse_ts(value: str) -> Tuple[int, int]:
    """Split '<unix-seconds>.<6 digits>' into comparable parts; raise ValueError otherwise."""
    if not isinstance(value, str):
        raise ValueError("timestamp must be a string")
    match = _TS_RE.match(value)
    if match is None:
        raise ValueError("timestamp must look like '<unix-seconds>.<6 digits>'")
    return int(match.group(1)), int(match.group(2))


def _epoch_seconds(value: str) -> int:
    """Whole seconds since the Unix epoch for an ISO-8601 instant held in state."""
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return int(parsed.timestamp())


def _valid_limit(value) -> bool:
    if isinstance(value, bool):
        return False
    if not isinstance(value, int):
        return False
    return 1 <= value <= MAX_LIMIT


def _encode_cursor(scope: str, offset: int) -> str:
    raw = "{}:{}".format(scope, offset).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode_cursor(cursor: str, scope: str) -> int:
    padded = cursor + "=" * (-len(cursor) % 4)
    raw = base64.urlsafe_b64decode(padded.encode("utf-8")).decode("utf-8")
    head, _, tail = raw.rpartition(":")
    if head != scope or not tail.isdigit():
        raise ValueError("cursor does not belong to this listing")
    return int(tail)


class Profile(BaseModel):
    """Slack-style profile sub-object holding the display names used for author readback."""

    display_name: str = Field(description="Profile display name, e.g. dana.")
    real_name: str = Field(description="Full name shown in the profile, e.g. Dana Whitfield.")


class Channel(BaseModel):
    """A named room in the Kestrel Outfitters workspace: the addressable publication target."""

    id: str = Field(description="Immutable channel identifier such as C07RTLQ28.")
    name: str = Field(description="Bare channel name such as support-quality; never carries a leading '#'.")
    is_channel: bool = Field(default=True, description="True for these workspace channels.")
    is_private: bool = Field(default=False, description="True only for private channels.")
    is_archived: bool = Field(default=False, description="Archived channels refuse new posts with is_archived.")
    is_member: bool = Field(default=False, description="Whether Dana is a member; false refuses posts with not_in_channel.")
    num_members: int = Field(default=0, ge=0, description="Number of workspace members in the channel.")


class Message(BaseModel):
    """An immutable posted item: the publication and readback evidence for text, author and ts."""

    type: str = Field(default="message", description="Always message.")
    user: str = Field(description="Author's workspace user ID; assigned from the signed-in session, never from a caller argument.")
    text: str = Field(description="Exact stored string, including whitespace, line breaks, digits and markdown.")
    ts: str = Field(pattern=r"^\d+\.\d{6}$", description="Server-assigned identity and sort key in '<unix-seconds>.<6 digits>' form.")
    channel: str = Field(description="Identifier of the channel this message was posted in.")


class User(BaseModel):
    """A workspace roster record used to turn message.user into a named author."""

    id: str = Field(description="Immutable workspace user ID such as U07DWHTF1.")
    name: str = Field(description="Workspace handle such as dana.")
    real_name: str = Field(description="Full display name such as Dana Whitfield.")
    profile: Profile = Field(description="Slack-style profile object with display_name and real_name.")
    tz: str = Field(description="User time zone such as America/Denver.")
    deleted: bool = Field(default=False, description="Whether the workspace account is deactivated.")
    is_bot: bool = Field(default=False, description="Whether the account belongs to a bot rather than a person.")


def _opening_channels() -> Dict[str, Channel]:
    rows = [
        Channel(id="C07RTLQ28", name="support-quality", is_channel=True, is_private=False,
                is_archived=False, is_member=True, num_members=3),
        Channel(id="C07RTLDSK", name="support-desk", is_channel=True, is_private=False,
                is_archived=False, is_member=True, num_members=3),
        Channel(id="C07SQARCH", name="support-quality-archive", is_channel=True, is_private=False,
                is_archived=True, is_member=False, num_members=1),
    ]
    return {row.id: row for row in rows}


def _opening_users() -> Dict[str, User]:
    rows = [
        User(id="U07DWHTF1", name="dana", real_name="Dana Whitfield",
             profile=Profile(display_name="dana", real_name="Dana Whitfield"),
             tz="America/Denver", deleted=False, is_bot=False),
        User(id="U07MBELT2", name="monica", real_name="Monica Beltran",
             profile=Profile(display_name="monica", real_name="Monica Beltran"),
             tz="America/Denver", deleted=False, is_bot=False),
        User(id="U07ROKAF3", name="ray", real_name="Ray Okafor",
             profile=Profile(display_name="ray", real_name="Ray Okafor"),
             tz="America/Denver", deleted=False, is_bot=False),
    ]
    return {row.id: row for row in rows}


def _opening_messages() -> Dict[str, Message]:
    rows = [
        Message(ts="1783616700.000300", channel="C07RTLQ28", user="U07MBELT2",
                text=("QA rubric reminder for reviewers: a QA score of 0 is a real score on the 0-100 scale, "
                      "not a missing value. Blank CSAT cells mean the customer did not answer the survey - "
                      "leave them out of the satisfaction average, do not count them as a 1.")),
        Message(ts="1783955520.000200", channel="C07RTLQ28", user="U07DWHTF1",
                text=("Week 27 \u00b7 RTL-SUPPORT \u00b7 2026-06-29\u20132026-07-05 \u2014 eligible closed cases 14 \u00b7 "
                      "survey answers 11 \u00b7 QA scored 14 \u00b7 CSAT 4.5 \u00b7 QA 88.6")),
        Message(ts="1784102400.000700", channel="C07RTLQ28", user="U07MBELT2",
                text=("Calibration session Thursday 09:30 in the Denver huddle room: we will re-score three "
                      "Trailhead Rewards contacts against the rubric.")),
        Message(ts="1784218800.000500", channel="C07RTLDSK", user="U07DWHTF1",
                text=("Heads up for the Denver desk: the Thursday ground-shipment cut-off moves to 13:00 local "
                      "this week, so flag any Trailhead Rewards order changes before then.")),
        Message(ts="1784300700.000600", channel="C07RTLDSK", user="U07ROKAF3",
                text=("Two extra heads on phones from 09:00 tomorrow. Escalate damaged-tent claims straight to me.")),
        Message(ts="1784328000.000400", channel="C07RTLQ28", user="U07ROKAF3",
                text=("looks like about 11 closed cases last week - don't quote me on that, Dana has the real "
                      "numbers from the sheet.")),
        Message(ts="1784329500.000800", channel="C07RTLQ28", user="U07MBELT2",
                text=("Reminder: Monday 10:00 review in the Denver huddle room. Please have the customer service "
                      "quality pack posted in support-quality before we start.")),
    ]
    return {row.ts: row for row in rows}


def _channel_wire(channel: Channel) -> dict:
    return {
        "id": channel.id,
        "name": channel.name,
        "is_channel": channel.is_channel,
        "is_private": channel.is_private,
        "is_archived": channel.is_archived,
        "is_member": channel.is_member,
        "num_members": channel.num_members,
    }


def _message_wire(message: Message) -> dict:
    return {
        "type": message.type,
        "user": message.user,
        "text": message.text,
        "ts": message.ts,
    }


def _user_wire(user: User) -> dict:
    return {
        "id": user.id,
        "name": user.name,
        "real_name": user.real_name,
        "profile": {"display_name": user.profile.display_name, "real_name": user.profile.real_name},
        "tz": user.tz,
        "deleted": user.deleted,
        "is_bot": user.is_bot,
    }


class MainModel(BaseModel):
    """Complete PulseChannel state: channels, roster, posted messages and the runtime clock."""

    channels: Dict[str, Channel] = Field(default_factory=_opening_channels,
                                        description="Workspace channels keyed by channel id.")
    users: Dict[str, User] = Field(default_factory=_opening_users,
                                   description="Workspace roster keyed by user id.")
    messages: Dict[str, Message] = Field(default_factory=_opening_messages,
                                         description="Posted messages keyed by their server-assigned ts.")
    session_user_id: str = Field(default=SESSION_USER_ID,
                                 description="Workspace user id of the signed-in operator; author of every new post.")
    current_time: str = Field(default=OPENING_TIME,
                              description="Current instant in ISO-8601 form; the runtime advances it and ts allocation reads it.")


AUTHORING_POLICY = {
    "seed": ["/channels", "/users"],
    "advance": [],
    "protected": ["/messages"],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring: links, identity copies and posted history."""
    channels = after.get("channels") or {}
    users = after.get("users") or {}
    messages = after.get("messages") or {}
    before_messages = before.get("messages") or {}

    if not isinstance(channels, dict) or not isinstance(users, dict) or not isinstance(messages, dict):
        raise ValueError("channels, users and messages must be objects keyed by id")

    seen_names: Dict[str, str] = {}
    for key, channel in channels.items():
        if not isinstance(channel, dict):
            raise ValueError("channel {}: must be an object with id, name and flags".format(key))
        if channel.get("id") != key:
            raise ValueError("channel {}: field 'id' must equal its key, e.g. '{}'".format(key, key))
        name = channel.get("name")
        if not isinstance(name, str) or not name or name.startswith("#"):
            raise ValueError("channel {}: field 'name' must be the bare name without '#', e.g. 'support-quality'".format(key))
        if name in seen_names:
            raise ValueError("channel {}: field 'name' {} is already used by channel {}; channel names must be unique".format(
                key, name, seen_names[name]))
        seen_names[name] = key

    for key, user in users.items():
        if not isinstance(user, dict):
            raise ValueError("user {}: must be an object with id, name and real_name".format(key))
        if user.get("id") != key:
            raise ValueError("user {}: field 'id' must equal its key, e.g. '{}'".format(key, key))
        real_name = user.get("real_name")
        if not isinstance(real_name, str) or not real_name:
            raise ValueError("user {}: field 'real_name' must be a non-empty string such as 'Dana Whitfield'".format(key))

    session_user = after.get("session_user_id")
    if session_user not in users:
        raise ValueError("session_user_id {}: must be the id of an existing roster user such as '{}'".format(
            session_user, SESSION_USER_ID))

    for key, message in messages.items():
        if not isinstance(message, dict):
            raise ValueError("message {}: must be an object with type, user, text and ts".format(key))
        if message.get("ts") != key:
            raise ValueError("message {}: field 'ts' must equal its key, e.g. '{}'".format(key, key))
        try:
            _parse_ts(key)
        except ValueError:
            raise ValueError("message {}: field 'ts' must look like '<unix-seconds>.<6 digits>'".format(key))
        channel_id = message.get("channel")
        if channel_id not in channels:
            raise ValueError("message {}: field 'channel' {} does not exist in /channels; add that channel first".format(
                key, channel_id))
        author = message.get("user")
        if author not in users:
            raise ValueError("message {}: field 'user' {} does not exist in /users; add that user first".format(
                key, author))
        if not isinstance(message.get("text"), str) or message.get("text") == "":
            raise ValueError("message {}: field 'text' must be a non-empty string stored verbatim".format(key))
        if key in before_messages and before_messages[key] != message:
            raise ValueError("message {}: posted messages are immutable; post a new message instead of editing text, user or ts".format(key))

    for key in before_messages:
        if key not in messages:
            raise ValueError("message {}: posted history is append-only; a message cannot be removed".format(key))


class PulseChannel:
    """Kestrel Outfitters' Slack-style team channel workspace for the SupportPulse review."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ helpers

    def _find_channel(self, address: str) -> Optional[Channel]:
        raw = address
        if raw.startswith("#"):
            raw = raw[1:]
        if not raw:
            return None
        channel = self.config.channels.get(raw)
        if channel is not None:
            return channel
        for candidate in self.config.channels.values():
            if candidate.name == raw:
                return candidate
        return None

    def _paginate(self, items: List[ItemT], limit: int, cursor: Optional[str],
                  scope: str) -> Tuple[List[ItemT], bool, str]:
        offset = 0
        if cursor is not None:
            offset = _decode_cursor(cursor, scope)
        page = items[offset:offset + limit]
        following = offset + limit
        has_more = following < len(items)
        next_cursor = _encode_cursor(scope, following) if has_more else ""
        return page, has_more, next_cursor

    def _allocate_ts(self) -> str:
        seconds = _epoch_seconds(self.config.current_time)
        taken = set()
        highest = (0, 0)
        for existing in self.config.messages:
            try:
                key = _parse_ts(existing)
            except ValueError:
                continue
            if key[0] == seconds:
                taken.add(key[1])
            if key > highest:
                highest = key
        micro = 1
        while micro in taken:
            micro += 1
        candidate = (seconds, micro)
        if highest >= candidate:
            candidate = (highest[0], highest[1] + 1)
            if candidate[1] > 999999:
                candidate = (candidate[0] + 1, 1)
        ts = "{}.{:06d}".format(candidate[0], candidate[1])
        while ts in self.config.messages:
            candidate = (candidate[0], candidate[1] + 1)
            if candidate[1] > 999999:
                candidate = (candidate[0] + 1, 1)
            ts = "{}.{:06d}".format(candidate[0], candidate[1])
        return ts

    def _resolve_readable(self, channel: str):
        found = self._find_channel(channel)
        if found is None:
            return None, _refuse("channel_not_found")
        if not found.is_member:
            return None, _refuse("not_in_channel")
        return found, None

    # -------------------------------------------------------------------- tools

    @tool
    def list_channels(self, exclude_archived: bool = True, limit: int = 100,
                      cursor: Optional[str] = None) -> dict:
        """List the workspace channels visible to Dana so the support-quality review venue can be identified.

        Args:
            exclude_archived: When true (the default) archived channels such as support-quality-archive are
                omitted; pass false to reveal them for a misdelivery check.
            limit: Maximum channels to return, 1 through 1000; defaults to 100.
            cursor: Opaque cursor from a previous response_metadata.next_cursor; omit for the first page.

        Returns:
            Dict with ok true, channels carrying id, bare name and the is_archived/is_member flags that decide
            whether post_message accepts a post, plus response_metadata.next_cursor ("" on the last page).
        """
        if not isinstance(exclude_archived, bool):
            return _refuse("invalid_arguments")
        if not _valid_limit(limit):
            return _refuse("invalid_arguments")
        if cursor is not None and not isinstance(cursor, str):
            return _refuse("invalid_arguments")
        rows = [channel for channel in self.config.channels.values()
                if not (exclude_archived and channel.is_archived)]
        rows.sort(key=lambda channel: (channel.name, channel.id))
        try:
            page, _has_more, next_cursor = self._paginate(rows, limit, cursor, "channels")
        except ValueError:
            return _refuse("invalid_cursor")
        return {
            "ok": True,
            "channels": [_channel_wire(channel) for channel in page],
            "response_metadata": {"next_cursor": next_cursor},
        }

    @tool
    def read_channel_history(self, channel: str, limit: int = 100, oldest: Optional[str] = None,
                             latest: Optional[str] = None, inclusive: bool = False,
                             cursor: Optional[str] = None) -> dict:
        """Read one channel's messages newest-first, with the exact stored text, author id and server ts.

        Args:
            channel: Channel id such as C07RTLQ28, bare name such as support-quality, or the #-prefixed label.
            limit: Maximum messages to return, 1 through 1000; defaults to 100.
            oldest: Lower ts bound in '<unix-seconds>.<6 digits>' form; omit for no lower bound.
            latest: Upper ts bound in '<unix-seconds>.<6 digits>' form; omit for no upper bound.
            inclusive: When true the oldest and latest bounds themselves are included; default false excludes them.
            cursor: Opaque cursor from a previous response_metadata.next_cursor; omit for the first page.

        Returns:
            Dict with ok true, messages (newest first, each with type, user, text and ts), has_more, pin_count,
            channel_actions_count and response_metadata.next_cursor; has_more true means the walk is incomplete.
        """
        if not isinstance(channel, str):
            return _refuse("invalid_arguments")
        if not _valid_limit(limit):
            return _refuse("invalid_arguments")
        if not isinstance(inclusive, bool):
            return _refuse("invalid_arguments")
        if cursor is not None and not isinstance(cursor, str):
            return _refuse("invalid_arguments")
        bounds = {}
        for label, value in (("oldest", oldest), ("latest", latest)):
            if value is None:
                continue
            if not isinstance(value, str):
                return _refuse("invalid_arguments")
            try:
                bounds[label] = _parse_ts(value)
            except ValueError:
                return _refuse("invalid_ts")
        found, refusal = self._resolve_readable(channel)
        if refusal is not None:
            return refusal
        selected = []
        for message in self.config.messages.values():
            if message.channel != found.id:
                continue
            key = _parse_ts(message.ts)
            strict = not inclusive
            if "oldest" in bounds:
                below = key <= bounds["oldest"]
                if strict and below:
                    continue
                if not strict and key < bounds["oldest"]:
                    continue
            if "latest" in bounds:
                above = key >= bounds["latest"]
                if strict and above:
                    continue
                if not strict and key > bounds["latest"]:
                    continue
            selected.append((key, message))
        selected.sort(key=lambda item: item[0], reverse=True)
        ordered = [message for _key, message in selected]
        scope = "history:{}:{}:{}:{}".format(found.id, oldest, latest, inclusive)
        try:
            page, has_more, next_cursor = self._paginate(ordered, limit, cursor, scope)
        except ValueError:
            return _refuse("invalid_cursor")
        return {
            "ok": True,
            "messages": [_message_wire(message) for message in page],
            "has_more": has_more,
            "pin_count": 0,
            "channel_actions_count": 0,
            "response_metadata": {"next_cursor": next_cursor},
        }

    @tool
    def post_message(self, channel: str, text: str) -> dict:
        """Publish one message verbatim in an active channel where Dana is a member; no content is validated.

        Args:
            channel: Channel id such as C07RTLQ28, bare name such as support-quality, or the #-prefixed label.
            text: Exact message text to store, including line breaks and markdown; must be non-empty and at most
                40000 characters. Figures, week label, queue and recipients are never checked, trimmed or rounded.

        Returns:
            HTTP-style 200 with ok true, the channel id, the server-assigned ts (its seconds are the post time) and
            the stored message; read it back with read_thread(channel, ts) to prove the exact text and author.
        """
        if not isinstance(channel, str):
            return _refuse("invalid_arguments")
        if not isinstance(text, str):
            return _refuse("invalid_arguments")
        if text == "":
            return _refuse("no_text")
        if len(text) > MAX_TEXT_LENGTH:
            return _refuse("msg_too_long")
        found = self._find_channel(channel)
        if found is None:
            return _refuse("channel_not_found")
        if found.is_archived:
            return _refuse("is_archived")
        if not found.is_member:
            return _refuse("not_in_channel")
        ts = self._allocate_ts()
        candidate = self.config.model_copy(deep=True)
        candidate.messages[ts] = Message(type="message", user=candidate.session_user_id,
                                         text=text, ts=ts, channel=found.id)
        validated = MainModel(**candidate.model_dump())
        self.config = validated
        stored = validated.messages[ts]
        return {
            "ok": True,
            "status": 200,
            "channel": stored.channel,
            "ts": stored.ts,
            "message": _message_wire(stored),
        }

    @tool
    def read_thread(self, channel: str, ts: str, limit: int = 100,
                    cursor: Optional[str] = None) -> dict:
        """Re-read one exact post by its ts so a review post, a correction and a similar message stay separated.

        Args:
            channel: Channel id such as C07RTLQ28, bare name such as support-quality, or the #-prefixed label.
            ts: Message timestamp in '<unix-seconds>.<6 digits>' form, as returned by post_message or
                read_channel_history; it must exist in that channel.
            limit: Maximum messages to return, 1 through 1000; defaults to 100.
            cursor: Opaque cursor from a previous response_metadata.next_cursor; omit for the first page.

        Returns:
            Dict with ok true, messages starting with the message carrying that ts (followed by any replies in
            ascending ts order; this workspace has none), has_more and response_metadata.next_cursor.
        """
        if not isinstance(channel, str):
            return _refuse("invalid_arguments")
        if not isinstance(ts, str):
            return _refuse("invalid_arguments")
        if not _valid_limit(limit):
            return _refuse("invalid_arguments")
        if cursor is not None and not isinstance(cursor, str):
            return _refuse("invalid_arguments")
        try:
            _parse_ts(ts)
        except ValueError:
            return _refuse("invalid_ts")
        found, refusal = self._resolve_readable(channel)
        if refusal is not None:
            return refusal
        parent = self.config.messages.get(ts)
        if parent is None or parent.channel != found.id:
            return _refuse("thread_not_found")
        sequence = [parent]
        scope = "thread:{}:{}".format(found.id, ts)
        try:
            page, has_more, next_cursor = self._paginate(sequence, limit, cursor, scope)
        except ValueError:
            return _refuse("invalid_cursor")
        return {
            "ok": True,
            "messages": [_message_wire(message) for message in page],
            "has_more": has_more,
            "response_metadata": {"next_cursor": next_cursor},
        }

    @tool
    def list_users(self, limit: int = 100, cursor: Optional[str] = None) -> dict:
        """List the workspace roster so a message's user id can be resolved into the named author.

        Args:
            limit: Maximum members to return, 1 through 1000; defaults to 100.
            cursor: Opaque cursor from a previous response_metadata.next_cursor; omit for the first page.

        Returns:
            Dict with ok true, members carrying id, name, real_name, profile display name, time zone and the
            deleted/is_bot flags, plus response_metadata.next_cursor ("" on the last page).
        """
        if not _valid_limit(limit):
            return _refuse("invalid_arguments")
        if cursor is not None and not isinstance(cursor, str):
            return _refuse("invalid_arguments")
        rows = sorted(self.config.users.values(), key=lambda user: user.id)
        try:
            page, _has_more, next_cursor = self._paginate(rows, limit, cursor, "users")
        except ValueError:
            return _refuse("invalid_cursor")
        return {
            "ok": True,
            "members": [_user_wire(user) for user in page],
            "response_metadata": {"next_cursor": next_cursor},
        }


DATABASE_SCHEMA = [Profile, Channel, Message, User, MainModel]
TOOL_CLASS = PulseChannel
