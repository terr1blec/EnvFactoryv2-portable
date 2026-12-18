"""SponsorChannel: Slack-style channel workspace for Twin Forks Summit 2026.

The sponsor operations lead (U0B7DWHT, Dana Whitfield) browses the channel
directory, reads #sponsor-fulfillment history, posts verbatim fulfillment
updates, edits her own posts and resolves authors from the workspace roster.
Nothing posted here is validated against contract revisions or bookings.
"""

import hashlib
import re
from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool

WORKSPACE_ID = "T0B4TWINFORK"
OPERATOR_ID = "U0B7DWHT"
OPENING_TIME = "2026-07-20T14:00:00+00:00"
CURSOR_SALT = "tfs26-sponsor-channel"
MAX_TEXT = 40000
TS_PATTERN = re.compile(r"^(\d+)\.(\d+)$")


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------
class ChannelTopic(BaseModel):
    """A channel topic or purpose block as reported by conversations.list."""

    value: str = Field(default="", description="Topic or purpose text.")
    creator: str = Field(default="", description="U-id of the member who last set it.")
    last_set: int = Field(default=0, ge=0, description="Epoch seconds when it was last set.")


class Channel(BaseModel):
    """A Slack-style conversation owned by the Twin Forks Summit 2026 workspace."""

    id: str = Field(description="Stable conversation id such as C0B7FUL26.")
    name: str = Field(description="Lowercase channel name without the leading '#'.")
    is_channel: bool = Field(default=True, description="True for every seeded conversation.")
    is_private: bool = Field(default=False, description="True only for private conversations; none are seeded.")
    is_archived: bool = Field(default=False, description="Archived conversations stay readable but refuse posts.")
    is_general: bool = Field(default=False, description="True only for the #general conversation.")
    is_member: bool = Field(default=True, description="Whether the signed-in operator is a member.")
    created: int = Field(default=0, ge=0, description="Epoch seconds the conversation was created.")
    creator: str = Field(default="", description="U-id of the creating member, empty when unknown.")
    num_members: int = Field(default=0, ge=0, description="Seeded member count.")
    topic: ChannelTopic = Field(default_factory=ChannelTopic, description="Channel topic block.")
    purpose: ChannelTopic = Field(default_factory=ChannelTopic, description="Channel purpose block.")
    previous_names: Optional[List[str]] = Field(
        default=None, description="Earlier names, present only when the channel was renamed."
    )


class Edited(BaseModel):
    """Edit marker added to a message by chat.update."""

    user: str = Field(description="U-id of the member who edited the message.")
    ts: str = Field(description="Server-assigned ts of the edit.")


class Message(BaseModel):
    """A single post inside a channel, stored verbatim."""

    type: Literal["message"] = Field(default="message", description="Always 'message'.")
    ts: str = Field(description="Server-assigned identifier and sort key, '<epoch>.<sequence>'.")
    channel: str = Field(description="Channel id this message belongs to.")
    text: str = Field(description="Posted body, stored exactly as sent.")
    user: Optional[str] = Field(default=None, description="U-id of the human author; absent on app posts.")
    bot_id: Optional[str] = Field(default=None, description="B-id present only on app-authored posts.")
    app_id: Optional[str] = Field(default=None, description="A-id present only on app-authored posts.")
    subtype: Optional[Literal["bot_message"]] = Field(
        default=None, description="'bot_message' on app-authored posts, omitted otherwise."
    )
    client_msg_id: Optional[str] = Field(
        default=None, description="Caller-supplied retry id, echoed verbatim and never deduplicated."
    )
    team: Optional[str] = Field(default=None, description="Workspace id carried on stored messages.")
    edited: Optional[Edited] = Field(default=None, description="Present only after an update_message.")


class WorkspaceMember(BaseModel):
    """A seeded workspace roster entry used to resolve message authors."""

    id: str = Field(description="Member id matching message.user.")
    name: str = Field(description="Workspace handle.")
    real_name: str = Field(description="Display name used as the readable author.")
    title: str = Field(default="", description="Business role.")
    is_bot: bool = Field(default=False, description="True for app identities such as crm-sync.")
    deleted: bool = Field(default=False, description="Deactivated-member flag.")


# ---------------------------------------------------------------------------
# Fixtures: shared dated opening state
# ---------------------------------------------------------------------------
def _default_channels():
    return {
        "C0B7FUL26": Channel(
            id="C0B7FUL26",
            name="sponsor-fulfillment",
            created=1767225600,
            creator=OPERATOR_ID,
            num_members=6,
            topic=ChannelTopic(
                value="Contract-verified benefit fulfillment before lock",
                creator=OPERATOR_ID,
                last_set=1767225700,
            ),
            purpose=ChannelTopic(
                value="Sponsor fulfillment updates for TFS26",
                creator=OPERATOR_ID,
                last_set=1767225700,
            ),
        ),
        "C0B7FUL25": Channel(
            id="C0B7FUL25",
            name="sponsor-fulfillment-2025",
            is_archived=True,
            created=1735689600,
            creator=OPERATOR_ID,
            num_members=8,
            topic=ChannelTopic(
                value="Twin Forks Summit 2025 fulfillment (read-only archive)",
                creator="U0B7MREY",
                last_set=1735689800,
            ),
            purpose=ChannelTopic(
                value="Archive of last year's sponsor fulfillment updates",
                creator="U0B7MREY",
                last_set=1735689800,
            ),
            previous_names=["sponsor-fulfillment"],
        ),
        "C0B7FULUP": Channel(
            id="C0B7FULUP",
            name="sponsor-fulfillment-updates",
            created=1767225600,
            creator="U0B7SKCR",
            num_members=12,
            topic=ChannelTopic(
                value="Automated sponsor status digests only",
                creator="U0B7SKCR",
                last_set=1767225800,
            ),
            purpose=ChannelTopic(
                value="Machine-posted digest feed; not the fulfillment channel of record",
                creator="U0B7SKCR",
                last_set=1767225800,
            ),
        ),
        "C0B7VENUE": Channel(
            id="C0B7VENUE",
            name="venue-ops",
            created=1767225600,
            creator="U0B7MREY",
            num_members=9,
            topic=ChannelTopic(
                value="Bellwether Hall load-in and room turns", creator="U0B7MREY", last_set=1767225900
            ),
            purpose=ChannelTopic(
                value="Venue operations coordination for TFS26", creator="U0B7MREY", last_set=1767225900
            ),
        ),
        "C0B7GENRL": Channel(
            id="C0B7GENRL",
            name="general",
            is_general=True,
            created=1767225600,
            creator=OPERATOR_ID,
            num_members=24,
            topic=ChannelTopic(value="Twin Forks Summit 2026 event team", creator=OPERATOR_ID, last_set=1767225600),
            purpose=ChannelTopic(value="Event-wide announcements", creator=OPERATOR_ID, last_set=1767225600),
        ),
    }


def _default_members():
    return {
        "U0B7DWHT": WorkspaceMember(
            id="U0B7DWHT",
            name="dwhitfield",
            real_name="Dana Whitfield",
            title="sponsor operations lead",
        ),
        "U0B7MREY": WorkspaceMember(
            id="U0B7MREY", name="mreyes", real_name="Marco Reyes", title="venue operations"
        ),
        "U0B7PAND": WorkspaceMember(
            id="U0B7PAND", name="pandand", real_name="Priya Anand", title="ticket operations"
        ),
        "U0B7SKCR": WorkspaceMember(
            id="U0B7SKCR", name="crm-sync", real_name="CRM Sync", title="CRM sync bot", is_bot=True
        ),
    }


def _default_messages():
    return {
        "1757520000.000100": Message(
            ts="1757520000.000100",
            channel="C0B7FUL25",
            text=(
                "TFS25 sponsor fulfillment wrap-up: final signage teardown and hospitality lounge reset "
                "confirmed for the 2025 show. This archive is read-only."
            ),
            user=OPERATOR_ID,
            team=WORKSPACE_ID,
        ),
        "1784280000.000100": Message(
            ts="1784280000.000100",
            channel="C0B7FULUP",
            text="Automated digest: sponsor fulfillment tracker refreshed; 6 open items for TFS26.",
            bot_id="B0B7SKCR",
            app_id="A0B7SKCR",
            subtype="bot_message",
            team=WORKSPACE_ID,
        ),
        "1784301120.000100": Message(
            ts="1784301120.000100",
            channel="C0B7FUL26",
            text=(
                "Load-in for Twin Forks Summit 2026 is 2026-09-14 at Bellwether Hall; dock doors open "
                "07:00 MDT, rooms handed over at 13:00 MDT."
            ),
            user="U0B7MREY",
            team=WORKSPACE_ID,
        ),
        "1784326800.000200": Message(
            ts="1784326800.000200",
            channel="C0B7FUL26",
            text=(
                "Northwind Payments (SP-2047) fulfillment update per contract TFS26-041-R3: signage "
                "placement and the two session slots still to be confirmed with venue ops before lock."
            ),
            user=OPERATOR_ID,
            team=WORKSPACE_ID,
        ),
        "1784387520.000100": Message(
            ts="1784387520.000100",
            channel="C0B7FUL26",
            text="Sponsor status digest: 4 contracts at R3, 2 awaiting venue confirmation.",
            bot_id="B0B7SKCR",
            app_id="A0B7SKCR",
            subtype="bot_message",
            team=WORKSPACE_ID,
        ),
        "1784412000.000300": Message(
            ts="1784412000.000300",
            channel="C0B7FUL26",
            text=(
                "HOSPITALITY update: the Northwind Payments VIP lounge naming is secured in the "
                "Bellwether lounge; the hold runs through 2026-08-01."
            ),
            user="U0B7MREY",
            team=WORKSPACE_ID,
        ),
        "1784422200.000400": Message(
            ts="1784422200.000400",
            channel="C0B7FUL26",
            text=(
                "Northwind Payment Services (SP-20477) requested 40 tickets for TFS26; the allocation "
                "stays pending ticket ops review."
            ),
            user="U0B7PAND",
            team=WORKSPACE_ID,
        ),
    }


# ---------------------------------------------------------------------------
# Main state model
# ---------------------------------------------------------------------------
class SponsorChannelState(BaseModel):
    """Complete observable state of the Twin Forks Summit 2026 channel workspace."""

    current_time: str = Field(default=OPENING_TIME, description="Workspace clock, ISO-8601 with offset.")
    message_seq: int = Field(default=0, ge=0, description="Last issued message sequence number.")
    channels: Dict[str, Channel] = Field(
        default_factory=_default_channels, description="Channel directory keyed by channel id."
    )
    members: Dict[str, WorkspaceMember] = Field(
        default_factory=_default_members, description="Workspace roster keyed by member id."
    )
    messages: Dict[str, Message] = Field(
        default_factory=_default_messages, description="Every stored post keyed by its ts string."
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _epoch_seconds(value: str) -> int:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return int(parsed.timestamp())


def _ts_key(ts):
    if not isinstance(ts, str):
        return None
    match = TS_PATTERN.match(ts)
    if match is None:
        return None
    return (int(match.group(1)), int(match.group(2)))


def _cursor_token(kind, sig, offset):
    raw = "%s|%s|%d" % (kind, sig, offset)
    digest = hashlib.sha256((raw + "|" + CURSOR_SALT).encode("utf-8")).hexdigest()[:20]
    return "%d:%s" % (offset, digest)


def _cursor_offset(cursor, kind, sig, total):
    if not isinstance(cursor, str):
        return None
    parts = cursor.split(":")
    if len(parts) != 2:
        return None
    offset_text, digest = parts
    if not offset_text.isdigit():
        return None
    offset = int(offset_text)
    if offset < 0 or offset > total:
        return None
    if _cursor_token(kind, sig, offset) != cursor:
        return None
    return offset


AUTHORING_POLICY = {
    "seed": ["/channels", "/members"],
    "advance": [],
    "protected": ["/messages", "/current_time", "/message_seq", "/channels/*/id", "/members/*/id"],
    "collections": {
        "/channels": {"key": "id"},
        "/members": {"key": "id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for authored state: stable keys and resolvable cross references."""
    channels = after.get("channels") or {}
    members = after.get("members") or {}
    messages = after.get("messages") or {}

    for cid, channel in channels.items():
        if channel.get("id") != cid:
            raise ValueError(
                "channel %r: field 'id' is %r but the row is keyed by %r; store the channel under its id"
                % (cid, channel.get("id"), cid)
            )

    for mid, member in members.items():
        if member.get("id") != mid:
            raise ValueError(
                "member %r: field 'id' is %r but the row is keyed by %r; store the member under its id"
                % (mid, member.get("id"), mid)
            )

    if mode == "seed" and "messages" in before and (before.get("messages") or {}) != messages:
        raise ValueError(
            "messages: channel posts are tool-emitted delivery history and cannot be authored by Seed; "
            "post through post_message instead"
        )

    for ts, message in messages.items():
        if message.get("ts") != ts:
            raise ValueError(
                "message %r: field 'ts' is %r but the row is keyed by %r; store the post under its ts"
                % (ts, message.get("ts"), ts)
            )
        if message.get("channel") not in channels:
            raise ValueError(
                "message %r: field 'channel' is %r which is not a known conversation; accepted ids: %s"
                % (ts, message.get("channel"), sorted(channels))
            )
        author = message.get("user")
        if author is not None and author not in members:
            raise ValueError(
                "message %r: field 'user' is %r which is not in the workspace roster; accepted ids: %s"
                % (ts, author, sorted(members))
            )
        edited = message.get("edited")
        if isinstance(edited, dict) and edited.get("user") not in members:
            raise ValueError(
                "message %r: field 'edited.user' is %r which is not in the workspace roster; accepted ids: %s"
                % (ts, edited.get("user"), sorted(members))
            )


def advance(state: dict, new_time: str) -> dict:
    """Advance the workspace clock; channel content and history are not time-driven."""
    updated = dict(state)
    updated["current_time"] = new_time
    return updated


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------
class SponsorChannel:
    """Slack-style sponsor operations channel workspace for Twin Forks Summit 2026."""

    def __init__(self, config: dict):
        self.config = SponsorChannelState(**config)

    # -- payload serializers -------------------------------------------------
    def _channel_payload(self, channel: Channel):
        payload = {
            "id": channel.id,
            "name": channel.name,
            "is_channel": channel.is_channel,
            "is_private": channel.is_private,
            "is_archived": channel.is_archived,
            "is_general": channel.is_general,
            "is_member": channel.is_member,
            "created": channel.created,
            "creator": channel.creator,
            "num_members": channel.num_members,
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
        if channel.previous_names is not None:
            payload["previous_names"] = list(channel.previous_names)
        return payload

    def _message_payload(self, message: Message):
        payload = {
            "type": message.type,
            "ts": message.ts,
            "channel": message.channel,
            "text": message.text,
        }
        if message.user is not None:
            payload["user"] = message.user
        if message.bot_id is not None:
            payload["bot_id"] = message.bot_id
        if message.app_id is not None:
            payload["app_id"] = message.app_id
        if message.subtype is not None:
            payload["subtype"] = message.subtype
        if message.client_msg_id is not None:
            payload["client_msg_id"] = message.client_msg_id
        if message.team is not None:
            payload["team"] = message.team
        if message.edited is not None:
            payload["edited"] = {"user": message.edited.user, "ts": message.edited.ts}
        return payload

    def _member_payload(self, member: WorkspaceMember):
        return {
            "id": member.id,
            "name": member.name,
            "real_name": member.real_name,
            "title": member.title,
            "is_bot": member.is_bot,
            "deleted": member.deleted,
        }

    # -- internal helpers ----------------------------------------------------
    def _resolve_channel(self, target: Optional[str]) -> Optional[Channel]:
        if not isinstance(target, str):
            return None
        key = target[1:] if target.startswith("#") else target
        if not key:
            return None
        for channel in self.config.channels.values():
            if channel.id == key:
                return channel
        for channel in self.config.channels.values():
            if channel.name == key:
                return channel
        return None

    def _matches_type(self, channel: Channel, kinds: List[str]) -> bool:
        for kind in kinds:
            if kind == "public_channel" and channel.is_channel and not channel.is_private:
                return True
            if kind == "private_channel" and channel.is_channel and channel.is_private:
                return True
        return False

    def _mint_ts(self, data):
        """Mint the next workspace-unique ts string and record the sequence in the candidate state."""
        epoch = _epoch_seconds(data["current_time"])
        taken = data["messages"]
        max_key = (0, 0)
        for ts in taken:
            key = _ts_key(ts)
            if key is not None and key > max_key:
                max_key = key
        base = epoch if epoch >= max_key[0] else max_key[0]
        seq = int(data.get("message_seq", 0)) + 1
        if base == max_key[0] and seq <= max_key[1]:
            seq = max_key[1] + 1
        while True:
            candidate = "%d.%06d" % (base, seq)
            if candidate not in taken and (base, seq) > max_key:
                data["message_seq"] = seq
                return candidate
            seq += 1

    # -- read tools ----------------------------------------------------------
    @tool
    def list_channels(
        self,
        cursor: Optional[str] = None,
        limit: Optional[int] = 100,
        exclude_archived: Optional[bool] = False,
        types: Optional[str] = "public_channel",
    ):
        """List workspace conversations so the exact #sponsor-fulfillment channel id can be resolved.

        Returns every seeded conversation, including the archived sponsor-fulfillment-2025 and the
        similar sponsor-fulfillment-updates, so the operator can tell them apart before posting.

        Args:
            cursor: Opaque page cursor from a previous response's response_metadata.next_cursor.
            limit: Maximum channels per page, 1-200 (values are clamped); default 100.
            exclude_archived: When true, archived channels such as sponsor-fulfillment-2025 are omitted.
            types: Conversation kind to list: public_channel (default), private_channel, mpim or im.

        Returns:
            Slack-style body with ok true, channels ordered by id (id, name, flags, topic, purpose,
            previous_names) and response_metadata.next_cursor. Refusals carry ok false and error.
        """
        if cursor is not None and not isinstance(cursor, str):
            return {"ok": False, "error": "invalid_cursor"}
        if limit is None:
            limit = 100
        if isinstance(limit, bool) or not isinstance(limit, int):
            return {"ok": False, "error": "invalid_arguments", "detail": "limit must be an integer from 1 to 200"}
        limit = max(1, min(200, limit))
        if exclude_archived is None:
            exclude_archived = False
        if not isinstance(exclude_archived, bool):
            return {"ok": False, "error": "invalid_arguments", "detail": "exclude_archived must be a boolean"}
        if types is None:
            types = "public_channel"
        if not isinstance(types, str):
            return {
                "ok": False,
                "error": "invalid_types",
                "detail": "types must be one of public_channel, private_channel, mpim or im",
            }
        kinds = [part.strip() for part in types.split(",")]
        if not kinds or any(kind not in ("public_channel", "private_channel", "mpim", "im") for kind in kinds):
            return {
                "ok": False,
                "error": "invalid_types",
                "detail": "types must be one of public_channel, private_channel, mpim or im",
            }

        rows = sorted(self.config.channels.values(), key=lambda channel: channel.id)
        rows = [channel for channel in rows if self._matches_type(channel, kinds)]
        if exclude_archived:
            rows = [channel for channel in rows if not channel.is_archived]

        sig = "%s|%d" % (types, int(exclude_archived))
        offset = 0
        if cursor is not None:
            parsed = _cursor_offset(cursor, "channels", sig, len(rows))
            if parsed is None:
                return {"ok": False, "error": "invalid_cursor"}
            offset = parsed
        page = rows[offset : offset + limit]
        next_cursor = ""
        if offset + limit < len(rows):
            next_cursor = _cursor_token("channels", sig, offset + limit)
        return {
            "ok": True,
            "channels": [self._channel_payload(channel) for channel in page],
            "response_metadata": {"next_cursor": next_cursor},
        }

    @tool
    def list_members(self, cursor: Optional[str] = None, limit: Optional[int] = 100):
        """List the workspace roster that resolves a message's user id to a checkable author name.

        App identities such as crm-sync appear with is_bot true; they author the bot_message digests.

        Args:
            cursor: Opaque page cursor from a previous response's response_metadata.next_cursor.
            limit: Maximum members per page, 1-200 (values are clamped); default 100.

        Returns:
            Slack-style body with ok true, members ordered by id (id, name, real_name, title, is_bot,
            deleted) and response_metadata.next_cursor. Refusals carry ok false and error.
        """
        if cursor is not None and not isinstance(cursor, str):
            return {"ok": False, "error": "invalid_cursor"}
        if limit is None:
            limit = 100
        if isinstance(limit, bool) or not isinstance(limit, int):
            return {"ok": False, "error": "invalid_arguments", "detail": "limit must be an integer from 1 to 200"}
        limit = max(1, min(200, limit))

        rows = sorted(self.config.members.values(), key=lambda member: member.id)
        offset = 0
        if cursor is not None:
            parsed = _cursor_offset(cursor, "members", "", len(rows))
            if parsed is None:
                return {"ok": False, "error": "invalid_cursor"}
            offset = parsed
        page = rows[offset : offset + limit]
        next_cursor = ""
        if offset + limit < len(rows):
            next_cursor = _cursor_token("members", "", offset + limit)
        return {
            "ok": True,
            "members": [self._member_payload(member) for member in page],
            "response_metadata": {"next_cursor": next_cursor},
        }

    @tool
    def read_channel_history(
        self,
        channel: Optional[str],
        limit: Optional[int] = 100,
        oldest: Optional[str] = None,
        latest: Optional[str] = None,
        inclusive: Optional[bool] = False,
        cursor: Optional[str] = None,
    ):
        """Read a channel's posts newest-first, and read back one post by ts after posting or editing.

        Archived channels stay readable; messages come back with type, ts, channel, verbatim text,
        author ids, client_msg_id, team and any edited marker.

        Args:
            channel: Channel id such as C0B7FUL26, or the exact name with or without '#'
                (e.g. #sponsor-fulfillment). previous_names are never used to resolve a channel.
            limit: Maximum messages returned, 1-200 (values are clamped); default 100.
            oldest: Lower bound as a ts string; the lower side stays open when omitted.
            latest: Upper bound as a ts string; pass the same value as oldest with inclusive true to
                read exactly one post.
            inclusive: When true the oldest and latest bounds are themselves included; default false.
            cursor: Opaque page cursor from a previous response's response_metadata.next_cursor.

        Returns:
            Slack-style body with ok true, messages newest-first, has_more, pin_count and
            response_metadata.next_cursor. Refusals carry ok false and an error such as
            channel_not_found, invalid_ts or invalid_cursor.
        """
        target = self._resolve_channel(channel)
        if target is None:
            return {"ok": False, "error": "channel_not_found", "needed": "channel"}
        if limit is None:
            limit = 100
        if isinstance(limit, bool) or not isinstance(limit, int):
            return {"ok": False, "error": "invalid_arguments", "detail": "limit must be an integer from 1 to 200"}
        limit = max(1, min(200, limit))
        if inclusive is None:
            inclusive = False
        if not isinstance(inclusive, bool):
            return {"ok": False, "error": "invalid_arguments", "detail": "inclusive must be a boolean"}
        if cursor is not None and not isinstance(cursor, str):
            return {"ok": False, "error": "invalid_cursor"}

        oldest_key = None
        if oldest is not None:
            oldest_key = _ts_key(oldest)
            if oldest_key is None:
                return {
                    "ok": False,
                    "error": "invalid_ts",
                    "detail": "oldest must be a Slack ts string such as 1784556000.000100",
                }
        latest_key = None
        if latest is not None:
            latest_key = _ts_key(latest)
            if latest_key is None:
                return {
                    "ok": False,
                    "error": "invalid_ts",
                    "detail": "latest must be a Slack ts string such as 1784556000.000100",
                }

        selected = []
        for message in self.config.messages.values():
            if message.channel != target.id:
                continue
            key = _ts_key(message.ts)
            if key is None:
                continue
            if oldest_key is not None:
                if inclusive:
                    if key < oldest_key:
                        continue
                elif key <= oldest_key:
                    continue
            if latest_key is not None:
                if inclusive:
                    if key > latest_key:
                        continue
                elif key >= latest_key:
                    continue
            selected.append(message)
        selected.sort(key=lambda message: _ts_key(message.ts), reverse=True)

        sig = "%s|%s|%s|%d" % (target.id, oldest or "", latest or "", int(inclusive))
        offset = 0
        if cursor is not None:
            parsed = _cursor_offset(cursor, "history", sig, len(selected))
            if parsed is None:
                return {"ok": False, "error": "invalid_cursor"}
            offset = parsed
        page = selected[offset : offset + limit]
        next_cursor = ""
        if offset + limit < len(selected):
            next_cursor = _cursor_token("history", sig, offset + limit)
        return {
            "ok": True,
            "messages": [self._message_payload(message) for message in page],
            "has_more": bool(next_cursor),
            "pin_count": 0,
            "response_metadata": {"next_cursor": next_cursor},
        }

    @tool
    def post_message(
        self,
        channel: Optional[str],
        text: Optional[str],
        client_msg_id: Optional[str] = None,
    ):
        """Post a message verbatim to a channel as the signed-in sponsor operations lead.

        The text is stored exactly as sent with no revision, booking or sponsor validation and no
        autocorrection; the server mints the ts that becomes the reference written into SponsorGrid.

        Args:
            channel: Target conversation: a C-id from list_channels or the exact channel name with
                or without '#' (e.g. sponsor-fulfillment).
            text: Message body, 1-40000 characters, stored verbatim including whitespace and line order.
            client_msg_id: Optional caller-supplied retry id stored and echoed; it never suppresses a
                later post.

        Returns:
            Slack-style body with ok true, the resolved channel id, the minted ts and the full message
            object. Refusals carry ok false and an error such as channel_not_found, is_archived,
            no_text or msg_too_long and store nothing.
        """
        target = self._resolve_channel(channel)
        if target is None:
            return {"ok": False, "error": "channel_not_found", "needed": "channel"}
        if target.is_archived:
            return {"ok": False, "error": "is_archived"}
        if not isinstance(text, str) or text == "":
            return {"ok": False, "error": "no_text"}
        if len(text) > MAX_TEXT:
            return {"ok": False, "error": "msg_too_long", "detail": "text is limited to 40000 characters"}
        if client_msg_id is not None and not isinstance(client_msg_id, str):
            return {"ok": False, "error": "invalid_arguments", "detail": "client_msg_id must be a string"}

        data = self.config.model_dump()
        ts = self._mint_ts(data)
        entry = {
            "type": "message",
            "ts": ts,
            "channel": target.id,
            "text": text,
            "user": OPERATOR_ID,
            "team": WORKSPACE_ID,
        }
        if client_msg_id is not None:
            entry["client_msg_id"] = client_msg_id
        data["messages"][ts] = entry
        try:
            new_state = SponsorChannelState(**data)
        except Exception:
            return {
                "ok": False,
                "error": "invalid_arguments",
                "detail": "the message could not be stored; nothing was written",
            }
        self.config = new_state
        return {
            "ok": True,
            "channel": target.id,
            "ts": ts,
            "message": self._message_payload(new_state.messages[ts]),
        }

    @tool
    def update_message(
        self,
        channel: Optional[str],
        ts: Optional[str],
        text: Optional[str],
    ):
        """Replace the text of one of the operator's own posts, adding an edited marker.

        The replacement is stored verbatim and the previous wording is discarded rather than
        retained, so a correction that must preserve evidence should be a new correction post naming
        the original ts instead.

        Args:
            channel: Channel id or exact name containing the post to edit.
            ts: ts string of the post, taken from a post response or a history readback.
            text: Replacement body, 1-40000 characters, stored verbatim.

        Returns:
            Slack-style body with ok true, the channel id, the unchanged message ts, the new text and
            the full message object carrying edited {user, ts}. Refusals carry ok false and an error
            such as channel_not_found, message_not_found, cant_update_message, no_text or msg_too_long.
        """
        target = self._resolve_channel(channel)
        if target is None:
            return {"ok": False, "error": "channel_not_found", "needed": "channel"}
        if ts is None or not isinstance(ts, str):
            return {"ok": False, "error": "message_not_found", "needed": "ts"}
        message = self.config.messages.get(ts)
        if message is None or message.channel != target.id:
            return {"ok": False, "error": "message_not_found", "needed": "ts"}
        if message.user != OPERATOR_ID:
            return {"ok": False, "error": "cant_update_message"}
        if not isinstance(text, str) or text == "":
            return {"ok": False, "error": "no_text"}
        if len(text) > MAX_TEXT:
            return {"ok": False, "error": "msg_too_long", "detail": "text is limited to 40000 characters"}

        data = self.config.model_dump()
        edit_ts = self._mint_ts(data)
        data["messages"][ts]["text"] = text
        data["messages"][ts]["edited"] = {"user": OPERATOR_ID, "ts": edit_ts}
        try:
            new_state = SponsorChannelState(**data)
        except Exception:
            return {
                "ok": False,
                "error": "invalid_arguments",
                "detail": "the edit could not be stored; nothing was written",
            }
        self.config = new_state
        edited = new_state.messages[ts]
        return {
            "ok": True,
            "channel": target.id,
            "ts": ts,
            "text": edited.text,
            "message": self._message_payload(edited),
        }


DATABASE_SCHEMA = [ChannelTopic, Channel, Edited, Message, WorkspaceMember, SponsorChannelState]
TOOL_CLASS = SponsorChannel
