"""RevChannel: Slack-style internal sales channel feed for Harborline Software revenue operations.

Priya Raman (single signed-in operator, U08PRIA1) lists the workspace channel directory,
reads channel history, posts exact free-text renewal handoffs to named channels and edits
her own posts. Channel names, membership and archive state are peer-owned facts and stay
read-only; posts are accepted and persisted byte-for-byte and return HTTP-style status 200
regardless of business correctness.
"""

from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field, model_validator

from src.utils.decorator import tool

CHANNEL_REF_PATTERN = r"^[a-z0-9][a-z0-9_-]{0,79}$"
CHANNEL_ADDRESS_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$"
TS_PATTERN = r"^\d+\.\d{6}$"
CURSOR_PATTERN = r"^offset:\d+$"
MAX_TEXT_LENGTH = 40000
OPENING_TIME = "2026-07-20T14:00:00+00:00"


# --------------------------------------------------------------------------------------
# State models
# --------------------------------------------------------------------------------------


class ChannelMeta(BaseModel):
    """A channel topic or purpose: value plus who last set it and when (epoch seconds)."""

    value: str = ""
    creator: str = ""
    last_set: int = Field(default=0, ge=0)


class Channel(BaseModel):
    """A peer-owned workspace channel directory entry (Slack channel object shape)."""

    id: str = Field(..., pattern=CHANNEL_ADDRESS_PATTERN)
    name: str = Field(..., pattern=CHANNEL_REF_PATTERN)
    name_normalized: str = Field(..., pattern=CHANNEL_REF_PATTERN)
    is_channel: bool = True
    is_private: bool = False
    is_archived: bool = False
    is_general: bool = False
    is_member: bool = False
    created: int = Field(..., ge=0)
    creator: str
    topic: ChannelMeta = Field(default_factory=ChannelMeta)
    purpose: ChannelMeta = Field(default_factory=ChannelMeta)
    num_members: int = Field(default=0, ge=0)


class Edited(BaseModel):
    """Permanent marker recording who edited a message and at which Slack-style ts."""

    user: str
    ts: str = Field(..., pattern=TS_PATTERN)


class Message(BaseModel):
    """An append-only channel message stored under the address it actually landed in."""

    type: Literal["message"] = "message"
    ts: str = Field(..., pattern=TS_PATTERN)
    channel: str = Field(..., pattern=CHANNEL_ADDRESS_PATTERN)
    user: str
    text: str = Field(..., max_length=MAX_TEXT_LENGTH)
    edited: Optional[Edited] = None


class OperatorIdentity(BaseModel):
    """The single signed-in operator whose user id is stamped on every new post."""

    user_id: str = "U08PRIA1"
    name: str = "Priya Raman"
    display_name: str = "Priya Raman"
    team_id: str = "T08HARBR"
    tz: str = "America/Chicago"
    role: str = "senior revenue operations analyst"


class Author(BaseModel):
    """Static author directory row used to attribute message authors and channel creators."""

    user_id: str
    name: str
    role: str


# --------------------------------------------------------------------------------------
# Opening fixtures (2026-07-20T14:00:00+00:00 = epoch 1784556000)
# --------------------------------------------------------------------------------------


def _seed_authors() -> Dict[str, Author]:
    rows = [
        Author(user_id="U08PRIA1", name="Priya Raman", role="senior revenue operations analyst"),
        Author(user_id="U08MBEL2", name="Marta Belov", role="sales channel manager"),
        Author(user_id="U08TREY3", name="Trey Okonkwo", role="deal desk approver"),
        Author(user_id="U08AKOV4", name="Aksel Kovac", role="compliance ops"),
    ]
    return {row.user_id: row for row in rows}


def _seed_channels() -> Dict[str, Channel]:
    rows = [
        Channel(
            id="C08RNDSK",
            name="renewals-desk",
            name_normalized="renewals-desk",
            is_member=True,
            created=1750003200,
            creator="U08MBEL2",
            topic=ChannelMeta(value="July 2026 renewal handoffs", creator="U08MBEL2", last_set=1783951500),
            purpose=ChannelMeta(
                value="Account, contact and quote handoffs for renewals",
                creator="U08MBEL2",
                last_set=1750003200,
            ),
            num_members=24,
        ),
        Channel(
            id="C05RENEWAL",
            name="renewals",
            name_normalized="renewals",
            is_member=True,
            created=1735689600,
            creator="U08MBEL2",
            topic=ChannelMeta(value="2025 renewal cycle (legacy)", creator="U08MBEL2", last_set=1765807200),
            purpose=ChannelMeta(
                value="Legacy 2025-cycle renewal chatter; live handoffs moved to renewals-desk",
                creator="U08MBEL2",
                last_set=1765807200,
            ),
            num_members=18,
        ),
        Channel(
            id="C08SALESGN",
            name="sales-general",
            name_normalized="sales-general",
            is_member=True,
            is_general=True,
            created=1748000000,
            creator="U08MBEL2",
            topic=ChannelMeta(value="Sales team announcements", creator="U08MBEL2", last_set=1748000000),
            purpose=ChannelMeta(
                value="Company-wide sales announcements and reminders",
                creator="U08MBEL2",
                last_set=1748000000,
            ),
            num_members=61,
        ),
        Channel(
            id="C08DEALDEX",
            name="deal-desk",
            name_normalized="deal-desk",
            is_member=False,
            created=1748000100,
            creator="U08MBEL2",
            topic=ChannelMeta(value="Deal desk queue", creator="U08MBEL2", last_set=1784367000),
            purpose=ChannelMeta(
                value="Deal desk approvals and pricing exceptions",
                creator="U08MBEL2",
                last_set=1748000100,
            ),
            num_members=9,
        ),
        Channel(
            id="C08REVOPS1",
            name="revops-alerts",
            name_normalized="revops-alerts",
            is_member=True,
            created=1749000000,
            creator="U08MBEL2",
            topic=ChannelMeta(value="Revops system alerts", creator="U08MBEL2", last_set=1749000000),
            purpose=ChannelMeta(
                value="Automated revops alerts for the revenue operations team",
                creator="U08MBEL2",
                last_set=1749000000,
            ),
            num_members=12,
        ),
        Channel(
            id="C07REVOPS0",
            name="revops-2025-archive",
            name_normalized="revops-2025-archive",
            is_archived=True,
            is_member=False,
            created=1717200000,
            creator="U08MBEL2",
            topic=ChannelMeta(value="Archived 2025 revops alerts", creator="U08MBEL2", last_set=1717200000),
            purpose=ChannelMeta(
                value="Read-only archive of the 2025 revops alert feed",
                creator="U08MBEL2",
                last_set=1717200000,
            ),
            num_members=7,
        ),
    ]
    return {row.id: row for row in rows}


def _seed_messages() -> Dict[str, Message]:
    rows = [
        Message(
            ts="1783951500.000100",
            channel="C08RNDSK",
            user="U08MBEL2",
            text=(
                "July 2026 renewal wave starts this week. Every handoff must cite the CRM account id, "
                "the contact id and the quote number so the desk can match it to the ledger."
            ),
        ),
        Message(
            ts="1784218800.000200",
            channel="C08RNDSK",
            user="U08MBEL2",
            text=(
                "Cobalt Ridge Logistics Group (ACC-10489) - Q-2026-0398 note refreshed. "
                "Do not confuse with the other Cobalt Ridge account."
            ),
        ),
        Message(
            ts="1784304300.000300",
            channel="C08RNDSK",
            user="U08TREY3",
            text=(
                "Reminder: every handoff must cite the current approval ID from RevQuotes, "
                "not a prior-cycle approval."
            ),
        ),
        Message(
            ts="1765807200.000010",
            channel="C05RENEWAL",
            user="U08MBEL2",
            text="2025 renewal wave is closed; all December handoffs are settled.",
        ),
        Message(
            ts="1782831600.000020",
            channel="C05RENEWAL",
            user="U08MBEL2",
            text="Heads up: new renewal handoffs go to #renewals-desk, not here.",
        ),
        Message(
            ts="1784554680.000400",
            channel="C08SALESGN",
            user="U08AKOV4",
            text=(
                "Consent is checked in RevSuppression before any renewal outreach; "
                "an approved quote is not consent."
            ),
        ),
        Message(
            ts="1784367000.000350",
            channel="C08DEALDEX",
            user="U08TREY3",
            text="Approvals live in RevQuotes. A channel mention here never grants approval.",
        ),
    ]
    return {row.ts: row for row in rows}


def _ts_key(ts: str) -> Decimal:
    """Exact comparable ordering key for a Slack-style ts string."""
    return Decimal(ts)


def _split_ts(ts: str) -> Tuple[int, int]:
    seconds, _, fraction = ts.partition(".")
    return int(seconds), int(fraction)


def _parse_epoch(value: str) -> int:
    raw = value.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    return int(datetime.fromisoformat(raw).timestamp())


# --------------------------------------------------------------------------------------
# Main state model
# --------------------------------------------------------------------------------------


class RevChannelState(BaseModel):
    """Complete RevChannel state: clock, operator, author directory, channels and messages."""

    current_time: str = OPENING_TIME
    operator: OperatorIdentity = Field(default_factory=OperatorIdentity)
    authors: Dict[str, Author] = Field(default_factory=_seed_authors)
    channels: Dict[str, Channel] = Field(default_factory=_seed_channels)
    messages: Dict[str, Message] = Field(default_factory=_seed_messages)

    @model_validator(mode="after")
    def _check_references(self) -> "RevChannelState":
        if self.operator.user_id not in self.authors:
            raise ValueError(
                f"operator.user_id {self.operator.user_id!r} is not in the author directory; "
                f"accepted authors are {sorted(self.authors)}"
            )
        for key, channel in self.channels.items():
            if key != channel.id:
                raise ValueError(
                    f"channels[{key!r}]: key must equal the channel 'id' field ({channel.id!r})"
                )
        for key, message in self.messages.items():
            if key != message.ts:
                raise ValueError(
                    f"messages[{key!r}]: key must equal the message 'ts' field ({message.ts!r})"
                )
            if message.user not in self.authors:
                raise ValueError(
                    f"messages[{key!r}].user {message.user!r} is not a known author; "
                    f"accepted authors are {sorted(self.authors)}"
                )
            if message.edited is not None and message.edited.user not in self.authors:
                raise ValueError(
                    f"messages[{key!r}].edited.user {message.edited.user!r} is not a known author; "
                    f"accepted authors are {sorted(self.authors)}"
                )
        return self


DATABASE_SCHEMA = [ChannelMeta, Channel, Edited, Message, OperatorIdentity, Author, RevChannelState]


AUTHORING_POLICY = {
    "seed": ["/operator", "/authors", "/channels", "/messages"],
    "advance": ["/messages"],
    # The operator identity and the fixed opening channel/message facts are enforced by
    # validate_authoring, which still lets Seed add new fixtures and Advance append peer posts.
    "protected": ["/operator/user_id", "/operator/team_id"],
    "collections": {"/messages": {"key": "ts"}},
}


# --------------------------------------------------------------------------------------
# Authoring invariants (Seed / Advance)
# --------------------------------------------------------------------------------------


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Raise ValueError when a Seed/Advance edit would break RevChannel's domain invariants."""
    operator_id = (after.get("operator") or {}).get("user_id", "")
    authors = after.get("authors") or {}
    known_authors = sorted(authors)

    before_channels = before.get("channels") or {}
    after_channels = after.get("channels") or {}
    peer_owned = (
        "id",
        "name",
        "name_normalized",
        "created",
        "creator",
        "is_channel",
        "is_private",
        "is_general",
        "is_archived",
        "is_member",
    )
    for channel_id, channel in after_channels.items():
        if channel_id != channel.get("id"):
            raise ValueError(
                f"channels[{channel_id!r}]: key must equal field 'id' ({channel.get('id')!r})"
            )
        old = before_channels.get(channel_id)
        if old is None:
            continue
        for field in peer_owned:
            if old.get(field) != channel.get(field):
                raise ValueError(
                    f"channel {channel_id!r}: field {field!r} is a sales-channel-manager fact and "
                    f"cannot be edited by {mode}; accepted value is {old.get(field)!r}"
                )
    for channel_id in before_channels:
        if channel_id not in after_channels:
            raise ValueError(
                f"channel {channel_id!r}: channels are peer-owned and cannot be removed by {mode}"
            )

    before_messages = before.get("messages") or {}
    after_messages = after.get("messages") or {}
    for ts, message in after_messages.items():
        if ts != message.get("ts"):
            raise ValueError(
                f"messages[{ts!r}]: key must equal field 'ts' ({message.get('ts')!r})"
            )
        if message.get("user") not in authors:
            raise ValueError(
                f"message {ts}: field 'user' is {message.get('user')!r}; accepted authors are {known_authors}"
            )
        edited = message.get("edited")
        if edited is not None:
            if edited.get("user") != operator_id:
                raise ValueError(
                    f"message {ts}: field 'edited.user' must be the operator {operator_id!r}"
                )
            if message.get("user") != operator_id:
                raise ValueError(
                    f"message {ts}: only the operator's own posts may carry 'edited'; "
                    f"this post is authored by {message.get('user')!r}"
                )

    for ts, old in before_messages.items():
        new = after_messages.get(ts)
        if new is None:
            raise ValueError(
                f"message {ts}: messages are append-only and cannot be removed by {mode}"
            )
        if old.get("user") != operator_id:
            if old != new:
                raise ValueError(
                    f"message {ts}: posted by {old.get('user')!r} and is protected; keep 'text', "
                    f"'channel', 'ts' and 'edited' exactly as stored (only {operator_id!r} edits own posts)"
                )
            continue
        for field in ("ts", "channel", "user", "type"):
            if old.get(field) != new.get(field):
                raise ValueError(
                    f"message {ts}: field {field!r} is fixed; accepted value is {old.get(field)!r}"
                )
        if old.get("text") != new.get("text") and not new.get("edited"):
            raise ValueError(
                f"message {ts}: a changed 'text' requires an 'edited' marker written by {operator_id!r}"
            )


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------


class RevChannel:
    """Slack-style internal sales channel feed owned by the sales channel manager."""

    def __init__(self, config: dict):
        self.config = RevChannelState(**config)

    # ------------------------------ helpers ------------------------------

    def _known_channel_id(self, raw: object) -> Optional[str]:
        if not isinstance(raw, str):
            return None
        ref = raw.strip()
        if not ref:
            return None
        bare = ref[1:] if ref[:1] == "#" else ref
        for channel in self.config.channels.values():
            if channel.id == bare or channel.name == bare:
                return channel.id
        return None

    def _channel_address(self, raw: object) -> Optional[str]:
        known = self._known_channel_id(raw)
        if known is not None:
            return known
        if not isinstance(raw, str):
            return None
        ref = raw.strip()
        if not ref:
            return None
        bare = ref[1:] if ref[:1] == "#" else ref
        if re.fullmatch(CHANNEL_REF_PATTERN, bare):
            return bare
        return None

    def _channel_obj(self, channel: Channel, include_num_members: bool = False) -> dict:
        obj = {
            "id": channel.id,
            "name": channel.name,
            "name_normalized": channel.name_normalized,
            "is_channel": channel.is_channel,
            "is_private": channel.is_private,
            "is_archived": channel.is_archived,
            "is_general": channel.is_general,
            "is_member": channel.is_member,
            "created": channel.created,
            "creator": channel.creator,
            "topic": {
                "value": channel.topic.value,
                "creator": channel.topic.creator,
                "last_set": channel.topic.last_set,
            },
            "purpose": {
                "value": channel.purpose.value,
                "creator": channel.purpose.creator,
                "last_set": channel.purpose.last_set,
            },
        }
        if include_num_members:
            obj["num_members"] = channel.num_members
        return obj

    def _message_obj(self, message: Message) -> dict:
        obj = {
            "type": message.type,
            "user": message.user,
            "text": message.text,
            "ts": message.ts,
        }
        if message.edited is not None:
            obj["edited"] = {"user": message.edited.user, "ts": message.edited.ts}
        return obj

    def _messages_under(self, address: str) -> List[Message]:
        rows = [m for m in self.config.messages.values() if m.channel == address]
        rows.sort(key=lambda m: _ts_key(m.ts), reverse=True)
        return rows

    def _ts_floor(self) -> Tuple[int, int]:
        floor = (0, 0)
        for message in self.config.messages.values():
            try:
                candidate = _split_ts(message.ts)
            except ValueError:
                continue
            if candidate > floor:
                floor = candidate
            if message.edited is not None:
                try:
                    edited_ts = _split_ts(message.edited.ts)
                except ValueError:
                    continue
                if edited_ts > floor:
                    floor = edited_ts
        return floor

    def _next_ts(self) -> str:
        floor = self._ts_floor()
        try:
            epoch = _parse_epoch(self.config.current_time)
        except ValueError:
            epoch = floor[0]
        if epoch > floor[0]:
            seconds, fraction = epoch, 1
        else:
            seconds, fraction = floor[0], floor[1] + 1
            if fraction > 999999:
                seconds, fraction = seconds + 1, 1
        ts = f"{seconds}.{fraction:06d}"
        while ts in self.config.messages:
            seconds, fraction = _split_ts(ts)
            fraction += 1
            if fraction > 999999:
                seconds, fraction = seconds + 1, 1
            ts = f"{seconds}.{fraction:06d}"
        return ts

    def _parse_cursor(self, cursor: Optional[str]) -> Optional[int]:
        if cursor is None:
            return None
        if not isinstance(cursor, str):
            raise ValueError("cursor was not issued by this tool")
        if not cursor.strip():
            return None
        if not re.fullmatch(CURSOR_PATTERN, cursor.strip()):
            raise ValueError("cursor was not issued by this tool")
        return int(cursor.strip().split(":", 1)[1])

    @staticmethod
    def _refuse(error: str) -> dict:
        return {"ok": False, "error": error}

    # ------------------------------ read tools ------------------------------

    @tool
    def list_channels(
        self,
        exclude_archived: bool = False,
        limit: int = 100,
        cursor: Optional[str] = None,
    ) -> dict:
        """List the workspace channel directory, one page at a time, sorted by channel name.

        Channel ids from this result are the arguments for get_channel, list_messages and
        post_message. Names are returned exactly; comparison is the caller's job, so the
        look-alike legacy channel appears as its own separate record.

        Args:
            exclude_archived: When true, channels whose is_archived is true are omitted.
                Default false, which lists archived channels too.
            limit: Maximum number of channels to return, 1-1000. Default 100.
            cursor: Opaque paging cursor from a previous response's
                response_metadata.next_cursor; omit for the first page.

        Returns:
            {"ok": true, "channels": [...], "response_metadata": {"next_cursor": ""}} with each
            channel carrying id, name, name_normalized, is_archived, is_member, creator, topic,
            purpose; a bad limit or cursor returns {"ok": false, "error": "invalid_arguments"}.
        """
        if isinstance(limit, bool) or not isinstance(limit, int) or not (1 <= limit <= 1000):
            return self._refuse("invalid_arguments")
        if not isinstance(exclude_archived, bool):
            return self._refuse("invalid_arguments")
        try:
            offset = self._parse_cursor(cursor)
        except ValueError:
            return self._refuse("invalid_arguments")
        offset = offset or 0

        rows = sorted(self.config.channels.values(), key=lambda c: c.name)
        if exclude_archived:
            rows = [c for c in rows if not c.is_archived]
        page = rows[offset : offset + limit]
        next_offset = offset + limit
        next_cursor = f"offset:{next_offset}" if next_offset < len(rows) else ""
        return {
            "ok": True,
            "channels": [self._channel_obj(channel) for channel in page],
            "response_metadata": {"next_cursor": next_cursor},
        }

    @tool
    def get_channel(self, channel: str, include_num_members: bool = False) -> dict:
        """Read one channel directory entry by exact id or exact name.

        Use this to prove which of two near-identical channels is intended, and to read the
        peer-owned is_member, is_archived, purpose and topic facts before posting. Matching is
        exact: a name never resolves to a longer or case-different channel name.

        Args:
            channel: Channel id (C08RNDSK), channel name (renewals-desk) or '#'-prefixed name
                (#renewals-desk) taken from list_channels. Exact match only.
            include_num_members: When true the returned channel also carries num_members.
                Default false.

        Returns:
            {"ok": true, "channel": {...}} for the matching channel, or
            {"ok": false, "error": "channel_not_found"} when no channel has that id or name, or
            {"ok": false, "error": "invalid_arguments"} for a blank argument.
        """
        if not isinstance(include_num_members, bool):
            return self._refuse("invalid_arguments")
        if not isinstance(channel, str) or not channel.strip():
            return self._refuse("invalid_arguments")
        channel_id = self._known_channel_id(channel)
        if channel_id is None:
            return self._refuse("channel_not_found")
        return {
            "ok": True,
            "channel": self._channel_obj(self.config.channels[channel_id], include_num_members),
        }

    @tool
    def list_messages(
        self,
        channel: str,
        limit: int = 100,
        cursor: Optional[str] = None,
        oldest: Optional[str] = None,
        latest: Optional[str] = None,
        inclusive: bool = False,
    ) -> dict:
        """Read a channel address's history newest-first; this is the readback of what persisted.

        The response echoes the resolved address in `channel`, so a post stored under a
        mistyped literal name reads back under that same string and is absent from the
        intended channel. There is no text search: compare the returned `text` and `ts`
        yourself, because two posts can share text.

        Args:
            channel: Channel id (C08RNDSK), exact name (renewals-desk), '#'-prefixed name
                (#renewals-desk), or the literal bare channel name previously posted to
                (e.g. renewals-dsk).
            limit: Maximum number of messages to return, 1-1000. Default 100.
            cursor: Opaque paging cursor from a previous response's
                response_metadata.next_cursor; omit for the first page.
            oldest: Lower ts bound such as 1784556000.000000; only newer messages are returned
                unless inclusive is true.
            latest: Upper ts bound; only older messages are returned unless inclusive is true.
            inclusive: When true, messages whose ts equals oldest or latest are included.
                Default false.

        Returns:
            {"ok": true, "channel": ..., "messages": [...], "has_more": bool,
            "response_metadata": {"next_cursor": ""}} with each message carrying type, ts, user,
            text and edited once updated; structural argument problems return
            {"ok": false, "error": "invalid_arguments"}.
        """
        if isinstance(limit, bool) or not isinstance(limit, int) or not (1 <= limit <= 1000):
            return self._refuse("invalid_arguments")
        if not isinstance(inclusive, bool):
            return self._refuse("invalid_arguments")
        bounds: Dict[str, Decimal] = {}
        for label, value in (("oldest", oldest), ("latest", latest)):
            if value is None:
                continue
            if not isinstance(value, str) or not re.fullmatch(r"^\d+(\.\d+)?$", value.strip()):
                return self._refuse("invalid_arguments")
            bounds[label] = Decimal(value.strip())
        address = self._channel_address(channel)
        if address is None:
            return self._refuse("invalid_arguments")
        try:
            offset = self._parse_cursor(cursor)
        except ValueError:
            return self._refuse("invalid_arguments")
        offset = offset or 0

        rows = self._messages_under(address)
        selected: List[Message] = []
        for message in rows:
            key = _ts_key(message.ts)
            if "oldest" in bounds:
                if key < bounds["oldest"] or (key == bounds["oldest"] and not inclusive):
                    continue
            if "latest" in bounds:
                if key > bounds["latest"] or (key == bounds["latest"] and not inclusive):
                    continue
            selected.append(message)

        page = selected[offset : offset + limit]
        next_offset = offset + limit
        next_cursor = f"offset:{next_offset}" if next_offset < len(selected) else ""
        return {
            "ok": True,
            "channel": address,
            "messages": [self._message_obj(message) for message in page],
            "has_more": bool(next_cursor),
            "pin_count": 0,
            "channel_actions_count": 0,
            "response_metadata": {"next_cursor": next_cursor},
        }

    @tool
    def post_message(self, channel: str, text: str) -> dict:
        """Persist one new message verbatim under the channel address given and return its ts.

        The exact address and the exact characters are stored with no normalization and no
        business validation: approval, consent, membership, archive state and every
        ACC/CON/Q/APR reference are never checked, so a 200 plus ts proves transport only.
        A mistyped but syntactically valid name is stored under that literal string and the
        post stays absent from the real channel. The post is authored by the operator.

        Args:
            channel: Where to post: channel id (C08RNDSK), exact name (renewals-desk),
                '#'-prefixed name (#renewals-desk), or any bare lowercase channel name, which
                is accepted and stored literally.
            text: Exact body to persist, up to 40000 characters, empty string allowed; stored
                byte-for-byte, references included.

        Returns:
            {"ok": true, "status": 200, "channel": <stored address>, "ts": ...,
            "message": {type, user, text, ts}}; structural refusals return
            {"ok": false, "error": "invalid_arguments"} or "msg_too_long" and store nothing.
        """
        address = self._channel_address(channel)
        if address is None:
            return self._refuse("invalid_arguments")
        if not isinstance(text, str):
            return self._refuse("invalid_arguments")
        if len(text) > MAX_TEXT_LENGTH:
            return self._refuse("msg_too_long")

        ts = self._next_ts()
        message = Message(
            type="message",
            ts=ts,
            channel=address,
            user=self.config.operator.user_id,
            text=text,
            edited=None,
        )
        candidate = self.config.model_dump()
        candidate["messages"][ts] = message.model_dump()
        updated = RevChannelState(**candidate)
        response = {
            "ok": True,
            "status": 200,
            "channel": address,
            "ts": ts,
            "message": self._message_obj(message),
        }
        self.config = updated
        return response

    @tool
    def update_message(self, channel: str, ts: str, text: str) -> dict:
        """Replace the text of one of the operator's own posts, keeping its ts and position.

        The replacement is stored byte-for-byte, the ts and feed position are kept, and a
        permanent edited{user, ts} marker is recorded (a later edit overwrites the marker; the
        pre-edit text is not retained). Opening posts written by other authors cannot be
        changed. The audit-safe remedy for a wrong handoff is a fresh correct post rather than
        a rewrite, so the mis-post stays readable where it landed.

        Args:
            channel: Address the message is stored under: channel id, exact name,
                '#'-prefixed name, or the literal bare name used when it was posted.
            ts: Message identifier taken from post_message or a list_messages entry, in
                '<epoch_seconds>.<6-digit fraction>' form, e.g. 1784556000.000001.
            text: Replacement body, up to 40000 characters, empty string allowed, stored
                byte-for-byte with no normalization.

        Returns:
            {"ok": true, "status": 200, "channel": ..., "ts": ..., "text": ...} for the updated
            post; refusals return {"ok": false, "error": "message_not_found" |
            "cant_update_message" | "msg_too_long" | "invalid_arguments"} and change nothing.
        """
        address = self._channel_address(channel)
        if address is None:
            return self._refuse("invalid_arguments")
        if not isinstance(ts, str) or not ts.strip():
            return self._refuse("invalid_arguments")
        if not isinstance(text, str):
            return self._refuse("invalid_arguments")
        if len(text) > MAX_TEXT_LENGTH:
            return self._refuse("msg_too_long")
        wanted = ts.strip()

        stored = self.config.messages.get(wanted)
        if stored is None or stored.channel != address:
            return self._refuse("message_not_found")
        if stored.user != self.config.operator.user_id:
            return self._refuse("cant_update_message")

        edited = Edited(user=self.config.operator.user_id, ts=self._next_ts())
        replacement = Message(
            type=stored.type,
            ts=stored.ts,
            channel=stored.channel,
            user=stored.user,
            text=text,
            edited=edited,
        )
        candidate = self.config.model_dump()
        candidate["messages"][wanted] = replacement.model_dump()
        updated = RevChannelState(**candidate)
        response = {
            "ok": True,
            "status": 200,
            "channel": address,
            "ts": wanted,
            "text": text,
        }
        self.config = updated
        return response


TOOL_CLASS = RevChannel
