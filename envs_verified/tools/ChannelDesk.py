"""ChannelDesk: the team lead's channel workspace at Ridgeline Project Office."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Union
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:
    DENVER = ZoneInfo("America/Denver")
except Exception:  # pragma: no cover - tzdata may be unavailable
    DENVER = timezone(timedelta(hours=-6), "MDT")
LOCAL_OFFSET = timezone(timedelta(hours=-6))

DECISION_STATES = ("APPROVED", "SUSPENDED", "WITHDRAWN")
EVIDENCE_SOURCES = ("email", "document", "channel_message", "meeting")
ROLES = (
    "team_lead",
    "delivery_coordinator",
    "documentation_editor",
    "correspondence_coordinator",
    "records_clerk",
    "client_approver",
)
TOMBSTONE_TEXT = "[This message was deleted.]"
PERMALINK_HOST = "https://ridgeline.slack.com/archives"


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def _parse_instant(value: str) -> datetime:
    """Parse an ISO-8601 instant; naive values are taken as America/Denver."""
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=DENVER)
    return parsed


def _ts_to_instant(ts: str) -> datetime:
    seconds = int(ts.split(".")[0])
    return datetime.fromtimestamp(seconds, tz=timezone.utc)


def _denver_date(instant: datetime) -> str:
    return instant.astimezone(DENVER).date().isoformat()


def _ts_date(ts: str) -> str:
    return _denver_date(_ts_to_instant(ts))


def _instant_to_ts(instant: datetime, micro: int) -> str:
    return f"{int(instant.timestamp())}.{micro:06d}"


def _parse_ts(value: str) -> Optional[tuple]:
    if not isinstance(value, str):
        return None
    parts = value.split(".")
    if len(parts) != 2:
        return None
    if not parts[0].isdigit() or not parts[1].isdigit():
        return None
    if len(parts[1]) != 6:
        return None
    return (int(parts[0]), int(parts[1]))


def _ts_key(ts: str):
    parsed = _parse_ts(ts)
    if parsed is None:
        return (0, 0)
    return parsed


def _permalink(channel_id: str, ts: str) -> str:
    return f"{PERMALINK_HOST}/{channel_id}/p{ts.replace('.', '')}"


# --------------------------------------------------------------------------- #
# models
# --------------------------------------------------------------------------- #
class Workspace(BaseModel):
    name: str = Field(description="Office name of the desk context.")
    team_id: str = Field(description="Slack-shaped team identifier stamped on every message.")
    display_time_zone: str = Field(description="Zone used to render message ts as a calendar date.")
    operator_user_id: str = Field(description="Signed-in team lead authorising edits and deletes.")


class ChannelText(BaseModel):
    value: str = Field(description="Text of the topic or purpose line.")
    creator: str = Field(description="User id that set the value.")
    last_set: int = Field(description="Epoch seconds when the value was set.")


class Channel(BaseModel):
    id: str = Field(description="Slack-shaped channel id.")
    name: str = Field(description="Human channel name without the #.")
    name_normalized: str = Field(description="Lowercase slug of the channel name.")
    engagement_code: Optional[str] = Field(default=None, description="Shared engagement handle.")
    client_name: Optional[str] = Field(default=None, description="Client account name.")
    engagement_name: Optional[str] = Field(default=None, description="Engagement name.")
    created: int = Field(description="Epoch seconds when the channel was created.")
    creator: str = Field(description="User id of the channel creator.")
    is_channel: bool = Field(default=True, description="True for public channels.")
    is_private: bool = Field(default=False, description="Always false in this workspace.")
    is_archived: bool = Field(default=False, description="Archived channels refuse posts and reads.")
    is_member: bool = Field(default=True, description="Whether the operator belongs to the channel.")
    is_general: bool = Field(default=False, description="True only for the internal channel.")
    num_members: int = Field(ge=0, description="Member count.")
    topic: ChannelText = Field(description="Topic line naming the client and engagement.")
    purpose: ChannelText = Field(description="Purpose line for the channel.")
    previous_names: List[str] = Field(default_factory=list, description="Earlier channel names.")


class StaffMember(BaseModel):
    id: str = Field(description="Slack-shaped user id.")
    name: str = Field(description="Handle without the @.")
    display_name: str = Field(description="Display name.")
    real_name: str = Field(description="Full name.")
    role: str = Field(description="Ridgeline role or client_approver.")
    is_external: bool = Field(default=False, description="True only for client contacts.")
    organization: str = Field(description="Employer shown with the member.")


class EditedMark(BaseModel):
    user: str = Field(description="User id that made the edit.")
    ts: str = Field(description="ts of the edit.")


class ReplyRef(BaseModel):
    user: str = Field(description="Author of the reply.")
    ts: str = Field(description="ts of the reply.")


class Message(BaseModel):
    type: str = Field(default="message", description="Always 'message'.")
    subtype: Optional[str] = Field(default=None, description="'tombstone' after deletion, else null.")
    ts: str = Field(description="Message identifier '<epoch>.<microseconds>'.")
    channel_id: str = Field(description="Channel the message lives in.")
    user: str = Field(description="Author user id.")
    text: str = Field(description="Message body.")
    thread_ts: Optional[str] = Field(default=None, description="Parent ts for a reply.")
    parent_user_id: Optional[str] = Field(default=None, description="Author of the thread parent.")
    reply_count: int = Field(default=0, ge=0, description="Number of replies in the thread.")
    reply_users_count: int = Field(default=0, ge=0, description="Distinct reply authors.")
    latest_reply: Optional[str] = Field(default=None, description="ts of the newest reply.")
    reply_users: List[str] = Field(default_factory=list, description="Distinct reply authors.")
    replies: List[ReplyRef] = Field(default_factory=list, description="Every reply, oldest first.")
    edited: Optional[EditedMark] = Field(default=None, description="Last edit mark.")
    pinned_to: List[str] = Field(default_factory=list, description="Channel ids the message is pinned to.")
    pin_created: Optional[int] = Field(default=None, description="Epoch seconds when pinned.")
    pin_created_by: Optional[str] = Field(default=None, description="User id that created the pin.")
    broadcast: bool = Field(default=False, description="Whether a reply was also broadcast top-level.")
    permalink: str = Field(description="Stable permalink.")
    team: str = Field(description="Workspace team id.")


class MessageRevision(BaseModel):
    message_ts: str = Field(description="ts of the edited message.")
    channel_id: str = Field(description="Channel of the edited message.")
    revision: int = Field(ge=1, description="1-based sequence number of the edit.")
    superseded_text: str = Field(description="Exact text the edit replaced.")
    superseded_at: str = Field(description="ts of the edit that replaced the text.")
    edited_by_user_id: str = Field(description="Author who made the edit.")


class EvidenceRef(BaseModel):
    reference: str = Field(description="Evidence handle.")
    source: str = Field(description="email, document, channel_message or meeting.")


class StateEntry(BaseModel):
    state: str = Field(description="Standing recorded by this entry.")
    changed_at: str = Field(description="America/Denver timestamp of the change.")
    effective_date: str = Field(description="Calendar date the standing takes effect.")
    carrier_ts: str = Field(description="ts of the message carrying the standing.")
    evidence_references: List[EvidenceRef] = Field(default_factory=list, description="Evidence set.")
    note: Optional[str] = Field(default=None, description="Short qualifier.")


class DecisionRecord(BaseModel):
    decision_reference: str = Field(description="Shared decision handle.")
    channel_id: str = Field(description="Channel where the decision was posted.")
    decision_message_ts: str = Field(description="ts of the top-level decision message.")
    state: str = Field(description="APPROVED, SUSPENDED or WITHDRAWN.")
    decided_on: str = Field(description="Calendar date the decision was taken.")
    meeting_reference: str = Field(description="Steering meeting that produced the decision.")
    affected_task_key: str = Field(description="Board task the decision moves.")
    target_list: str = Field(description="Board list the task moves to.")
    revised_due_date: str = Field(description="Revised task due date.")
    client_approver: str = Field(description="Client contact who approves the change.")
    effective_date: str = Field(description="Effective calendar date of the current standing.")
    carrier_ts: str = Field(description="ts of the message carrying the current standing.")
    evidence_references: List[EvidenceRef] = Field(default_factory=list, description="Current evidence.")
    state_history: List[StateEntry] = Field(default_factory=list, description="Oldest-first state history.")


# --------------------------------------------------------------------------- #
# fixtures
# --------------------------------------------------------------------------- #
def _opening_config() -> dict:
    now = "2026-07-20T15:00:00+00:00"
    operator = "U07TEAMLEAD"
    d7_ts = "1784239500.000100"      # 2026-07-16 16:05 MDT
    ed_ts = "1784239550.000150"      # editor reply
    lead_ts = "1784239600.000200"    # team lead reply
    pins_at = 1784239700

    members = {
        "U07TEAMLEAD": StaffMember(
            id="U07TEAMLEAD", name="nia.okafor", display_name="Nia Okafor",
            real_name="Nia Okafor", role="team_lead", is_external=False,
            organization="Ridgeline Project Office",
        ),
        "U07DELIVERY": StaffMember(
            id="U07DELIVERY", name="d.coordinator", display_name="Dana Reyes",
            real_name="Dana Reyes", role="delivery_coordinator", is_external=False,
            organization="Ridgeline Project Office",
        ),
        "U07EDITOR": StaffMember(
            id="U07EDITOR", name="e.documentation", display_name="Eli Brandt",
            real_name="Eli Brandt", role="documentation_editor", is_external=False,
            organization="Ridgeline Project Office",
        ),
        "U07MAIL": StaffMember(
            id="U07MAIL", name="c.correspondence", display_name="Cora Lindqvist",
            real_name="Cora Lindqvist", role="correspondence_coordinator", is_external=False,
            organization="Ridgeline Project Office",
        ),
        "U07RECORDS": StaffMember(
            id="U07RECORDS", name="r.clerk", display_name="Ravi Menon",
            real_name="Ravi Menon", role="records_clerk", is_external=False,
            organization="Ridgeline Project Office",
        ),
        "U07CLIENT": StaffMember(
            id="U07CLIENT", name="r.sandoval", display_name="R. Sandoval",
            real_name="Rosa Sandoval", role="client_approver", is_external=True,
            organization="Tamarack Utilities",
        ),
    }

    def _topic(value: str, creator: str, at: int) -> ChannelText:
        return ChannelText(value=value, creator=creator, last_set=at)

    channels = {
        "C07TAMARA": Channel(
            id="C07TAMARA", name="tamarack-meter-portal",
            name_normalized="tamarack-meter-portal",
            engagement_code="MP-2026", client_name="Tamarack Utilities",
            engagement_name="Meter Portal Rollout",
            created=1783512000, creator=operator, num_members=6,
            topic=_topic("Tamarack Utilities - Meter Portal Rollout (MP-2026)", operator, 1783512000),
            purpose=_topic("Decisions and scope changes for MP-2026", operator, 1783512000),
        ),
        "C07BRIGHT": Channel(
            id="C07BRIGHT", name="brightline-field-app",
            name_normalized="brightline-field-app",
            engagement_code="BL-2026", client_name="Brightline Co-op",
            engagement_name="Field App Refresh",
            created=1783598400, creator=operator, num_members=4,
            topic=_topic("Brightline Co-op - Field App Refresh (BL-2026)", operator, 1783598400),
            purpose=_topic("Decisions and scope changes for BL-2026", operator, 1783598400),
        ),
        "C07DELIVERY": Channel(
            id="C07DELIVERY", name="ridgeline-delivery",
            name_normalized="ridgeline-delivery",
            engagement_code=None, client_name=None, engagement_name=None,
            created=1782216000, creator=operator, num_members=5, is_general=True,
            topic=_topic("Ridgeline Project Office delivery desk", operator, 1782216000),
            purpose=_topic("Internal delivery coordination", operator, 1782216000),
        ),
    }

    d7_text = (
        "D-7 (MTG-118, 2026-07-16): MP-148 moves to Sprint 12, "
        "revised due 2026-07-31. Client approver R. Sandoval."
    )
    messages = {
        "C07TAMARA": {
            "1783684800.000050": Message(
                ts="1783684800.000050", channel_id="C07TAMARA", user=operator,
                text=(
                    "Meter Portal Rollout (MP-2026) channel for Tamarack Utilities. "
                    "Post decisions and scope changes here."
                ),
                thread_ts="1783684800.000050",
                permalink=_permalink("C07TAMARA", "1783684800.000050"), team="T07RIDGELINE",
            ),
            d7_ts: Message(
                ts=d7_ts, channel_id="C07TAMARA", user="U07DELIVERY", text=d7_text,
                thread_ts=d7_ts, reply_count=2, reply_users_count=2,
                latest_reply=lead_ts,
                reply_users=["U07EDITOR", operator],
                replies=[ReplyRef(user="U07EDITOR", ts=ed_ts), ReplyRef(user=operator, ts=lead_ts)],
                pinned_to=["C07TAMARA"], pin_created=pins_at, pin_created_by=operator,
                permalink=_permalink("C07TAMARA", d7_ts), team="T07RIDGELINE",
            ),
            ed_ts: Message(
                ts=ed_ts, channel_id="C07TAMARA", user="U07EDITOR",
                text="Noted for the decision log page; I will publish after the board move.",
                thread_ts=d7_ts, parent_user_id="U07DELIVERY",
                permalink=_permalink("C07TAMARA", ed_ts), team="T07RIDGELINE",
            ),
            lead_ts: Message(
                ts=lead_ts, channel_id="C07TAMARA", user=operator,
                text="Sprint planning Wednesday will use the revised date.",
                thread_ts=d7_ts, parent_user_id="U07DELIVERY",
                permalink=_permalink("C07TAMARA", lead_ts), team="T07RIDGELINE",
            ),
        },
        "C07BRIGHT": {
            "1783599000.000100": Message(
                ts="1783599000.000100", channel_id="C07BRIGHT", user="U07DELIVERY",
                text="BL-2026 kickoff on 2026-07-21; field app scope unchanged.",
                thread_ts="1783599000.000100",
                permalink=_permalink("C07BRIGHT", "1783599000.000100"), team="T07RIDGELINE",
            ),
        },
        "C07DELIVERY": {
            "1782216100.000100": Message(
                ts="1782216100.000100", channel_id="C07DELIVERY", user=operator,
                text="Office hours 08:30-17:30 local, Monday-Friday.",
                thread_ts="1782216100.000100",
                permalink=_permalink("C07DELIVERY", "1782216100.000100"), team="T07RIDGELINE",
            ),
        },
    }

    decisions = {
        "D-7": DecisionRecord(
            decision_reference="D-7", channel_id="C07TAMARA",
            decision_message_ts=d7_ts, state="APPROVED", decided_on="2026-07-16",
            meeting_reference="MTG-118", affected_task_key="MP-148",
            target_list="Sprint 12", revised_due_date="2026-07-31",
            client_approver="R. Sandoval", effective_date="2026-07-16",
            carrier_ts=d7_ts,
            evidence_references=[EvidenceRef(reference="MTG-118", source="meeting")],
            state_history=[
                StateEntry(
                    state="APPROVED", changed_at="2026-07-16T16:05:00-06:00",
                    effective_date="2026-07-16", carrier_ts=d7_ts,
                    evidence_references=[EvidenceRef(reference="MTG-118", source="meeting")],
                    note=None,
                )
            ],
        ),
    }

    return {
        "current_time": now,
        "workspace": Workspace(
            name="Ridgeline Project Office", team_id="T07RIDGELINE",
            display_time_zone="America/Denver", operator_user_id=operator,
        ),
        "channels": channels,
        "members": members,
        "messages": messages,
        "revisions": [],
        "decisions": decisions,
        "ts_seq": 0,
    }


AUTHORING_POLICY = {
    "seed": [
        "/workspace",
        "/channels",
        "/members",
        "/messages",
        "/revisions",
        "/decisions",
    ],
    "advance": [
        "/channels",
        "/members",
        "/messages",
        "/decisions",
    ],
    "protected": [
        "/workspace/team_id",
        "/workspace/operator_user_id",
        "/workspace/display_time_zone",
    ],
    "collections": {
        "/channels": {"key": "id"},
        "/members": {"key": "id"},
        "/decisions": {"key": "decision_reference"},
    },
}


# --------------------------------------------------------------------------- #
# main model
# --------------------------------------------------------------------------- #
class ChannelDeskState(BaseModel):
    current_time: str = Field(default="2026-07-20T15:00:00+00:00", description="Current instant.")
    workspace: Workspace = Field(
        default_factory=lambda: Workspace(
            name="Ridgeline Project Office",
            team_id="T07RIDGELINE",
            display_time_zone="America/Denver",
            operator_user_id="U07TEAMLEAD",
        ),
        description="Static desk context.",
    )
    channels: Dict[str, Channel] = Field(default_factory=dict, description="Channels by id.")
    members: Dict[str, StaffMember] = Field(default_factory=dict, description="Directory by user id.")
    messages: Dict[str, Dict[str, Message]] = Field(
        default_factory=dict, description="Messages per channel id, keyed by ts."
    )
    revisions: List[MessageRevision] = Field(
        default_factory=list, description="Append-only edit history."
    )
    decisions: Dict[str, DecisionRecord] = Field(
        default_factory=dict, description="Decisions by reference."
    )
    ts_seq: int = Field(default=0, ge=0, description="Monotonic microsecond suffix allocator.")


DATABASE_SCHEMA = [Workspace, ChannelText, Channel, StaffMember, EditedMark, ReplyRef, Message,
                   MessageRevision, EvidenceRef, StateEntry, DecisionRecord, ChannelDeskState]


# --------------------------------------------------------------------------- #
# environment
# --------------------------------------------------------------------------- #
class ChannelDesk:
    def __init__(self, config: dict):
        seed = _opening_config()
        seed.update(config or {})
        self.config = ChannelDeskState(**seed)

    # -- internals ---------------------------------------------------------
    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _now_denver(self) -> datetime:
        return self._now().astimezone(DENVER)

    def _now_date(self) -> str:
        return self._now_denver().date().isoformat()

    def _today(self) -> str:
        return self._now_date()

    def _find_channel(self, channel: str) -> Optional[Channel]:
        if not isinstance(channel, str):
            return None
        if channel in self.config.channels:
            return self.config.channels[channel]
        wanted = channel.strip().lstrip("#")
        if not wanted:
            return None
        for row in self.config.channels.values():
            if row.name == wanted or row.name_normalized == wanted.lower():
                return row
        return None

    def _channel_messages(self, channel_id: str) -> Dict[str, Message]:
        return self.config.messages.setdefault(channel_id, {})

    def _live(self, message: Optional[Message]) -> bool:
        return message is not None and message.subtype != "tombstone"

    def _next_ts(self, channel_id: str) -> str:
        seconds = int(self._now().timestamp())
        used = set()
        highest = (0, 0)
        for store in self.config.messages.values():
            for ts in store.keys():
                used.add(ts)
                if _ts_key(ts) > highest:
                    highest = _ts_key(ts)
        if highest[0] > seconds:
            seconds = highest[0]
        seq = self.config.ts_seq
        while True:
            seq += 1
            candidate = f"{seconds}.{seq:06d}"
            if candidate not in used and _ts_key(candidate) > highest:
                break
        self.config.ts_seq = seq
        return candidate

    def _thread_parent(self, channel_id: str, ts: str) -> Optional[Message]:
        store = self._channel_messages(channel_id)
        message = store.get(ts)
        if message is None:
            return None
        if message.thread_ts and message.thread_ts != message.ts:
            return store.get(message.thread_ts)
        return message

    def _refresh_thread(self, channel_id: str, parent_ts: str) -> None:
        store = self._channel_messages(channel_id)
        parent = store.get(parent_ts)
        if parent is None:
            return
        replies = []
        for message in store.values():
            if message.thread_ts == parent_ts and message.ts != parent_ts:
                replies.append(message)
        replies.sort(key=lambda m: _ts_key(m.ts))
        parent.replies = [ReplyRef(user=m.user, ts=m.ts) for m in replies]
        parent.reply_count = len(replies)
        users: List[str] = []
        for reply in replies:
            if reply.user not in users:
                users.append(reply.user)
        parent.reply_users = users
        parent.reply_users_count = len(users)
        parent.latest_reply = replies[-1].ts if replies else None
        if not parent.thread_ts:
            parent.thread_ts = parent.ts

    def _refusal(self, error: str) -> dict:
        return {"ok": False, "error": error}

    def _ts_is_live(self, channel_id: str, ts: str) -> bool:
        return self._live(self.config.messages.get(channel_id, {}).get(ts))

    # -- pagination --------------------------------------------------------
    def _decode_cursor(self, cursor: Optional[str], total: int) -> Optional[int]:
        if cursor is None:
            return 0
        if not isinstance(cursor, str) or not cursor.startswith("cur_"):
            return None
        digits = cursor[4:]
        if not digits.isdigit():
            return None
        offset = int(digits)
        if offset < 0 or offset > total:
            return None
        return offset

    def _encode_cursor(self, offset: int, total: int) -> str:
        return f"cur_{offset}" if offset < total else ""

    # -- tools: discovery --------------------------------------------------
    @tool
    def list_channels(
        self,
        engagement_code: Optional[str] = None,
        name_contains: Optional[str] = None,
        exclude_archived: bool = True,
        limit: int = 100,
        cursor: Optional[str] = None,
    ) -> dict:
        """List public channels in the workspace, optionally filtered.

        Args:
            engagement_code: Exact shared engagement handle, e.g. "MP-2026"; at most one channel
                carries each code.
            name_contains: Case-insensitive substring of the normalized channel name, e.g. "meter".
            exclude_archived: When true (default), archived channels are omitted.
            limit: Page size, 1-200; default 100.
            cursor: Opaque next_cursor from a previous page; omit for the first page.

        Returns:
            ok, channels ordered by name with id, engagement mapping, membership and topic, and
            response_metadata.next_cursor (empty on the last page).
        """
        if isinstance(limit, bool) or not isinstance(limit, int):
            return self._refusal("invalid_limit")
        if limit < 1 or limit > 200:
            return self._refusal("invalid_limit")
        if exclude_archived is not None and not isinstance(exclude_archived, bool):
            return self._refusal("invalid_arguments")
        if engagement_code is not None and not isinstance(engagement_code, str):
            return self._refusal("invalid_arguments")
        if name_contains is not None and not isinstance(name_contains, str):
            return self._refusal("invalid_arguments")

        rows = list(self.config.channels.values())
        if engagement_code is not None:
            code = engagement_code.strip()
            rows = [c for c in rows if (c.engagement_code or "") == code]
            if not rows:
                return self._refusal("channel_not_found")
        if name_contains is not None:
            needle = name_contains.strip().lower()
            rows = [c for c in rows if needle in c.name_normalized.lower()]
        if exclude_archived:
            rows = [c for c in rows if not c.is_archived]
        rows.sort(key=lambda c: c.name)

        offset = self._decode_cursor(cursor, len(rows))
        if offset is None:
            return self._refusal("invalid_cursor")
        page = rows[offset:offset + limit]
        return {
            "ok": True,
            "channels": [self._channel_view(c) for c in page],
            "response_metadata": {"next_cursor": self._encode_cursor(offset + len(page), len(rows))},
        }

    @tool
    def get_channel(self, channel: str) -> dict:
        """Read one channel's header, engagement mapping and membership.

        Args:
            channel: Channel id such as "C07TAMARA", or the channel name without #.

        Returns:
            ok with the full conversation object (including is_archived, is_member, topic and
            purpose), or ok:false error channel_not_found for an unknown id or name.
        """
        row = self._find_channel(channel)
        if row is None:
            return self._refusal("channel_not_found")
        return {"ok": True, "channel": self._channel_view(row, full=True)}

    @tool
    def list_members(
        self,
        name_contains: Optional[str] = None,
        role: Optional[str] = None,
        limit: int = 100,
    ) -> dict:
        """List directory members, resolving message authors and reply participants.

        Args:
            name_contains: Case-insensitive substring over handle, display name and real name,
                e.g. "sandoval".
            role: Exact role filter: team_lead, delivery_coordinator, documentation_editor,
                correspondence_coordinator, records_clerk or client_approver.
            limit: Maximum members returned, 1-200; default 100.

        Returns:
            ok with members ordered by display_name (the signed-in team lead marked is_operator)
            and response_metadata.next_cursor (always empty).
        """
        if isinstance(limit, bool) or not isinstance(limit, int):
            return self._refusal("invalid_limit")
        if limit < 1 or limit > 200:
            return self._refusal("invalid_limit")
        if name_contains is not None and not isinstance(name_contains, str):
            return self._refusal("invalid_arguments")
        if role is not None and not isinstance(role, str):
            return self._refusal("invalid_arguments")

        rows = list(self.config.members.values())
        if role is not None:
            if role not in ROLES:
                return self._refusal("invalid_role")
            rows = [m for m in rows if m.role == role]
        if name_contains is not None:
            needle = name_contains.strip().lower()
            rows = [
                m for m in rows
                if needle in m.name.lower()
                or needle in m.display_name.lower()
                or needle in m.real_name.lower()
            ]
        rows.sort(key=lambda m: (m.display_name, m.id))
        operator = self.config.workspace.operator_user_id
        return {
            "ok": True,
            "members": [
                {
                    "id": m.id,
                    "name": m.name,
                    "display_name": m.display_name,
                    "real_name": m.real_name,
                    "role": m.role,
                    "is_external": m.is_external,
                    "organization": m.organization,
                    "is_operator": m.id == operator,
                }
                for m in rows[:limit]
            ],
            "response_metadata": {"next_cursor": ""},
        }

    def _epoch_bound(self, value: Optional[str]) -> Optional[int]:
        if value is None:
            return None
        if not isinstance(value, str) or not value.strip().isdigit():
            return -1
        return int(value.strip())

    def _parse_query(self, query: str):
        tokens: List[str] = []
        buf = ""
        in_quote = False
        for ch in query:
            if ch == '"':
                in_quote = not in_quote
                buf += ch
                continue
            if ch.isspace() and not in_quote:
                if buf:
                    tokens.append(buf)
                    buf = ""
                continue
            buf += ch
        if buf:
            tokens.append(buf)

        terms: List[str] = []
        channel_id: Optional[str] = None
        from_user: Optional[str] = None
        before: Optional[str] = None
        after: Optional[str] = None
        during: Optional[str] = None
        has_link = False

        for token in tokens:
            key = None
            value = token
            if ":" in token and not token.startswith('"'):
                head, _, rest = token.partition(":")
                if head in ("in", "from", "before", "after", "during", "has"):
                    key = head
                    value = rest
            if key is None:
                cleaned = token.strip('"')
                if cleaned:
                    terms.append(cleaned)
                continue
            if key == "in":
                found = self._find_channel(value.lstrip("#"))
                if found is None:
                    return ("invalid_modifier", None, None)
                if channel_id is not None and channel_id != found.id:
                    return ("invalid_modifier", None, None)
                channel_id = found.id
            elif key == "from":
                needle = value.lstrip("@").lower()
                match = None
                for member in self.config.members.values():
                    if needle in (member.name.lower(), member.display_name.lower(), member.id.lower()):
                        match = member
                        break
                if match is None:
                    return ("invalid_modifier", None, None)
                from_user = match.id
            elif key in ("before", "after", "during"):
                try:
                    parsed = datetime.strptime(value, "%Y-%m-%d").date()
                except (TypeError, ValueError):
                    return ("invalid_modifier", None, None)
                if parsed.isoformat() != value:
                    return ("invalid_modifier", None, None)
                if key == "before":
                    before = value
                elif key == "after":
                    after = value
                else:
                    during = value
            else:
                if value != "link":
                    return ("invalid_modifier", None, None)
                has_link = True

        mods = {
            "channel_id": channel_id,
            "from_user": from_user,
            "before": before,
            "after": after,
            "during": during,
            "has_link": has_link,
        }
        return (None, terms, mods)

    @tool
    def search_messages(
        self,
        query: str,
        sort: str = "score",
        sort_dir: str = "desc",
        count: int = 20,
        page: int = 1,
    ) -> dict:
        """Search visible messages by text, channel, author and Denver calendar date.

        Args:
            query: Search string, e.g. "meter portal in:#tamarack-meter-portal" or "TAM-SC-014".
                Supports quoted phrases and the modifiers in:#channel, from:@handle, before:YYYY-MM-DD
                (exclusive), after:YYYY-MM-DD (exclusive), during:YYYY-MM-DD and has:link.
            sort: "score" (default) or "timestamp".
            sort_dir: "desc" (default) or "asc"; ignored when sort is score.
            count: Matches per page, 1-100; default 20.
            page: 1-based page number; default 1.

        Returns:
            ok with messages.total, messages.pagination (count, total, page, pages) and matches[]
            carrying text, ts, thread_ts, reply_count, permalink and the nested channel object.
        """
        if not isinstance(query, str):
            return self._refusal("invalid_arguments")
        if len(query) > 400:
            return self._refusal("query_too_long")
        if sort not in ("score", "timestamp"):
            return self._refusal("invalid_sort")
        if sort_dir not in ("desc", "asc"):
            return self._refusal("invalid_sort_dir")
        if isinstance(count, bool) or not isinstance(count, int) or count < 1 or count > 100:
            return self._refusal("invalid_count")
        if isinstance(page, bool) or not isinstance(page, int) or page < 1:
            return self._refusal("invalid_page")

        error, terms, mods = self._parse_query(query)
        if error:
            return self._refusal(error)

        lowered = [t.lower() for t in terms]
        scored = []
        for channel_id, store in self.config.messages.items():
            channel = self.config.channels.get(channel_id)
            if channel is None or not channel.is_member:
                continue
            if mods["channel_id"] and channel_id != mods["channel_id"]:
                continue
            for message in store.values():
                if not self._live(message):
                    continue
                if mods["from_user"] and message.user != mods["from_user"]:
                    continue
                text_lower = message.text.lower()
                if mods["has_link"] and "http" not in text_lower:
                    continue
                day = _ts_date(message.ts)
                if mods["before"] and not day < mods["before"]:
                    continue
                if mods["after"] and not day > mods["after"]:
                    continue
                if mods["during"] and day != mods["during"]:
                    continue
                if any(term not in text_lower for term in lowered):
                    continue
                score = sum(text_lower.count(term) for term in lowered)
                if lowered and " ".join(lowered) in text_lower:
                    score += 5
                scored.append((score, message, channel))

        if sort == "score":
            scored.sort(key=lambda row: (-row[0], -_ts_key(row[1].ts)[0], -_ts_key(row[1].ts)[1]))
        else:
            scored.sort(key=lambda row: _ts_key(row[1].ts), reverse=(sort_dir == "desc"))

        total = len(scored)
        start = (page - 1) * count
        window = scored[start:start + count]
        pages = (total + count - 1) // count
        matches = []
        for score, message, channel in window:
            view = self._message_view(message)
            view["permalink"] = message.permalink
            view["channel"] = self._search_channel(channel)
            matches.append(view)
        return {
            "ok": True,
            "query": query,
            "messages": {
                "total": total,
                "pagination": {"count": count, "total": total, "page": page, "pages": pages},
                "matches": matches,
            },
        }

    # -- serializers -------------------------------------------------------
    def _channel_view(self, channel: Channel, full: bool = False) -> dict:
        payload = {
            "id": channel.id,
            "name": channel.name,
            "name_normalized": channel.name_normalized,
            "engagement_code": channel.engagement_code,
            "client_name": channel.client_name,
            "engagement_name": channel.engagement_name,
            "created": channel.created,
            "creator": channel.creator,
            "is_channel": channel.is_channel,
            "is_private": channel.is_private,
            "is_archived": channel.is_archived,
            "is_member": channel.is_member,
            "is_general": channel.is_general,
            "num_members": channel.num_members,
            "topic": channel.topic.model_dump(),
            "purpose": channel.purpose.model_dump(),
        }
        if full:
            payload["previous_names"] = list(channel.previous_names)
        return payload

    def _search_channel(self, channel: Channel) -> dict:
        return {
            "id": channel.id,
            "name": channel.name,
            "is_channel": channel.is_channel,
            "is_private": channel.is_private,
            "is_archived": channel.is_archived,
            "is_mpim": False,
        }

    def _message_view(self, message: Message, include_thread: bool = True) -> dict:
        payload = {
            "type": message.type,
            "user": message.user,
            "text": message.text,
            "ts": message.ts,
            "thread_ts": message.thread_ts or message.ts,
        }
        if self._is_top_level(message):
            payload["reply_count"] = message.reply_count
        if message.subtype:
            payload["subtype"] = message.subtype
        if include_thread and message.reply_count:
            payload["reply_users_count"] = message.reply_users_count
            payload["latest_reply"] = message.latest_reply
            payload["reply_users"] = list(message.reply_users)
            payload["replies"] = [r.model_dump() for r in message.replies]
        if message.parent_user_id:
            payload["parent_user_id"] = message.parent_user_id
        payload["edited"] = message.edited.model_dump() if message.edited else None
        if message.pinned_to:
            payload["pinned_to"] = list(message.pinned_to)
        payload["permalink"] = message.permalink
        payload["team"] = message.team
        return payload

    def _carrier_view(self, decision: DecisionRecord) -> Optional[dict]:
        store = self.config.messages.get(decision.channel_id, {})
        message = store.get(decision.carrier_ts)
        if message is None:
            return None
        revisions = [
            {
                "revision": rev.revision,
                "superseded_text": rev.superseded_text,
                "superseded_at": rev.superseded_at,
                "edited_by_user_id": rev.edited_by_user_id,
            }
            for rev in self.config.revisions
            if rev.message_ts == message.ts and rev.channel_id == decision.channel_id
        ]
        return {
            "ts": message.ts,
            "user": message.user,
            "text": message.text,
            "edited": message.edited.model_dump() if message.edited else None,
            "permalink": message.permalink,
            "revisions": revisions,
        }

    def _decision_view(self, decision: DecisionRecord, with_carrier: bool = False) -> dict:
        channel = self.config.channels.get(decision.channel_id)
        payload = {
            "decision_reference": decision.decision_reference,
            "channel_id": decision.channel_id,
            "channel_name": channel.name if channel else None,
            "decision_message_ts": decision.decision_message_ts,
            "state": decision.state,
            "decided_on": decision.decided_on,
            "meeting_reference": decision.meeting_reference,
            "affected_task_key": decision.affected_task_key,
            "target_list": decision.target_list,
            "revised_due_date": decision.revised_due_date,
            "client_approver": decision.client_approver,
            "effective_date": decision.effective_date,
            "carrier_ts": decision.carrier_ts,
            "evidence_references": [e.model_dump() for e in decision.evidence_references],
            "state_history": [
                {
                    "state": entry.state,
                    "changed_at": entry.changed_at,
                    "effective_date": entry.effective_date,
                    "carrier_ts": entry.carrier_ts,
                    "evidence_references": [e.model_dump() for e in entry.evidence_references],
                    "note": entry.note,
                }
                for entry in decision.state_history
            ],
        }
        if with_carrier:
            payload["carrier"] = self._carrier_view(decision)
        return payload


    # -- tools: messages ---------------------------------------------------
    def _channel_guard(self, channel: Optional[Channel]) -> Optional[dict]:
        if channel is None:
            return self._refusal("channel_not_found")
        if not channel.is_member:
            return self._refusal("not_in_channel")
        return None

    def _is_top_level(self, message: Message) -> bool:
        if message.broadcast and message.thread_ts and message.thread_ts != message.ts:
            return True
        return message.thread_ts in (None, message.ts)

    @tool
    def list_channel_messages(
        self,
        channel: str,
        oldest: Optional[str] = None,
        latest: Optional[str] = None,
        inclusive: bool = False,
        limit: int = 100,
        cursor: Optional[str] = None,
    ) -> dict:
        """List a channel's top-level messages newest-first, with thread summaries.

        Args:
            channel: Channel id or name, e.g. "C07TAMARA".
            oldest: Epoch-seconds lower bound on ts, e.g. "1784230000".
            latest: Epoch-seconds upper bound on ts.
            inclusive: When true, messages exactly at oldest or latest are included; default false.
            limit: Page size, 1-1000; default 100.
            cursor: Opaque next_cursor from a previous page.

        Returns:
            ok with messages[] (thread replies are not listed), has_more, pin_count and
            response_metadata.next_cursor.
        """
        row = self._find_channel(channel)
        guard = self._channel_guard(row)
        if guard:
            return guard
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 1000:
            return self._refusal("invalid_limit")
        if inclusive is not None and not isinstance(inclusive, bool):
            return self._refusal("invalid_arguments")
        low = self._epoch_bound(oldest)
        high = self._epoch_bound(latest)
        if low == -1 or high == -1:
            return self._refusal("invalid_arguments")

        store = self.config.messages.get(row.id, {})
        rows: List[Message] = []
        for message in store.values():
            if not self._is_top_level(message):
                continue
            seconds = _ts_key(message.ts)[0]
            if low is not None:
                if seconds < low or (seconds == low and not inclusive):
                    continue
            if high is not None:
                if seconds > high or (seconds == high and not inclusive):
                    continue
            rows.append(message)
        rows.sort(key=lambda m: _ts_key(m.ts), reverse=True)

        offset = self._decode_cursor(cursor, len(rows))
        if offset is None:
            return self._refusal("invalid_cursor")
        page = rows[offset:offset + limit]
        pin_count = sum(1 for m in store.values() if m.pinned_to and self._live(m))
        next_cursor = self._encode_cursor(offset + len(page), len(rows))
        return {
            "ok": True,
            "messages": [self._message_view(m) for m in page],
            "has_more": bool(next_cursor),
            "pin_count": pin_count,
            "response_metadata": {"next_cursor": next_cursor},
        }

    @tool
    def get_thread(
        self,
        channel: str,
        ts: str,
        oldest: Optional[str] = None,
        latest: Optional[str] = None,
        limit: int = 100,
        cursor: Optional[str] = None,
    ) -> dict:
        """Read a full thread, parent first then replies oldest-first.

        Args:
            channel: Channel id or name containing the thread.
            ts: Parent ts, or any reply ts to resolve its thread, e.g. "1784239500.000100".
            oldest: Epoch-seconds lower bound on reply ts.
            latest: Epoch-seconds upper bound on reply ts.
            limit: Maximum messages returned including the parent, 1-1000; default 100.
            cursor: Opaque next_cursor from a previous page.

        Returns:
            ok with messages[] (parent carrying reply_count, latest_reply, reply_users and replies;
            each reply carrying thread_ts and parent_user_id), has_more and next_cursor.
        """
        row = self._find_channel(channel)
        guard = self._channel_guard(row)
        if guard:
            return guard
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 1000:
            return self._refusal("invalid_limit")
        if not isinstance(ts, str):
            return self._refusal("thread_not_found")
        low = self._epoch_bound(oldest)
        high = self._epoch_bound(latest)
        if low == -1 or high == -1:
            return self._refusal("invalid_arguments")

        store = self.config.messages.get(row.id, {})
        message = store.get(ts.strip())
        if message is None:
            return self._refusal("thread_not_found")
        parent_ts = message.thread_ts if message.thread_ts and message.thread_ts != message.ts else message.ts
        parent = store.get(parent_ts)
        if parent is None:
            return self._refusal("thread_not_found")

        replies: List[Message] = [
            m for m in store.values()
            if m.thread_ts == parent_ts and m.ts != parent_ts
        ]
        replies.sort(key=lambda m: _ts_key(m.ts))
        filtered: List[Message] = []
        for reply in replies:
            seconds = _ts_key(reply.ts)[0]
            if low is not None and seconds < low:
                continue
            if high is not None and seconds > high:
                continue
            filtered.append(reply)

        combined = [parent] + filtered
        offset = self._decode_cursor(cursor, len(combined))
        if offset is None:
            return self._refusal("invalid_cursor")
        page = combined[offset:offset + limit]
        next_cursor = self._encode_cursor(offset + len(page), len(combined))
        return {
            "ok": True,
            "messages": [self._message_view(m) for m in page],
            "has_more": bool(next_cursor),
            "response_metadata": {"next_cursor": next_cursor},
        }

    @tool
    def list_pins(self, channel: str) -> dict:
        """List a channel's pinned messages, oldest pin first.

        Args:
            channel: Channel id or name whose pins are listed.

        Returns:
            ok with items[] of pin records (type, channel, created, created_by) embedding the full
            live message with text, ts, thread summary, edited and permalink.
        """
        row = self._find_channel(channel)
        guard = self._channel_guard(row)
        if guard:
            return guard
        store = self.config.messages.get(row.id, {})
        pinned = [
            m for m in store.values()
            if self._live(m) and row.id in m.pinned_to and m.pin_created is not None
        ]
        pinned.sort(key=lambda m: (m.pin_created or 0, _ts_key(m.ts)))
        items = []
        for message in pinned[:100]:
            items.append({
                "type": "message",
                "channel": row.id,
                "created": message.pin_created,
                "created_by": message.pin_created_by,
                "message": self._message_view(message),
            })
        return {"ok": True, "items": items}

    @tool
    def post_message(
        self,
        channel: str,
        text: str,
        thread_ts: Optional[str] = None,
        reply_broadcast: bool = False,
    ) -> dict:
        """Post a top-level message or a reply inside an existing thread.

        Args:
            channel: Channel id or name, e.g. "C07TAMARA" or "tamarack-meter-portal".
            text: Message body, 1-4000 characters; may name the decision reference and a document
                or email reference.
            thread_ts: ts of the parent message (e.g. the D-7 ts) or of any reply in the target
                thread; omit for a top-level message.
            reply_broadcast: When true, a threaded reply is also shown in channel history; default
                false so the reply stays in the thread.

        Returns:
            ok with channel, ts and message (ts, thread_ts, parent_user_id, edited, pinned_to,
            permalink, team) for the created message; cite that ts downstream.
        """
        row = self._find_channel(channel)
        guard = self._channel_guard(row)
        if guard:
            return guard
        if row.is_archived:
            return self._refusal("is_archived")
        if not isinstance(text, str):
            return self._refusal("no_text")
        if reply_broadcast is not None and not isinstance(reply_broadcast, bool):
            return self._refusal("invalid_arguments")
        body = text.strip()
        if not body:
            return self._refusal("no_text")
        if len(body) > 4000:
            return self._refusal("msg_too_long")
        if thread_ts is not None and not isinstance(thread_ts, str):
            return self._refusal("thread_not_found")

        store = self._channel_messages(row.id)
        parent: Optional[Message] = None
        if thread_ts is not None:
            anchor = store.get(thread_ts.strip())
            if not self._live(anchor):
                return self._refusal("thread_not_found")
            parent_ts = (
                anchor.thread_ts if anchor.thread_ts and anchor.thread_ts != anchor.ts else anchor.ts
            )
            parent = store.get(parent_ts)
            if not self._live(parent):
                return self._refusal("thread_not_found")

        new_ts = self._next_ts(row.id)
        message = Message(
            ts=new_ts,
            channel_id=row.id,
            user=self.config.workspace.operator_user_id,
            text=body,
            thread_ts=parent.ts if parent is not None else new_ts,
            parent_user_id=parent.user if parent is not None else None,
            broadcast=bool(reply_broadcast) if parent is not None else False,
            permalink=_permalink(row.id, new_ts),
            team=self.config.workspace.team_id,
        )
        store[new_ts] = message
        if parent is not None:
            self._refresh_thread(row.id, parent.ts)
        return {
            "ok": True,
            "channel": row.id,
            "ts": new_ts,
            "message": self._message_view(store[new_ts]),
        }

    @tool
    def update_message(self, channel: str, ts: str, text: str) -> dict:
        """Correct the wording of the team lead's own message in place, keeping its ts.

        Args:
            channel: Channel id or name containing the message.
            ts: ts of the message to edit, e.g. the team lead's confirmation reply ts.
            text: Replacement body, 1-4000 characters; must not be blank.

        Returns:
            ok with channel, ts (unchanged), text, the updated message (edited mark, permalink) and
            revision (the 1-based edit number); earlier wording stays readable via get_decision.
        """
        row = self._find_channel(channel)
        guard = self._channel_guard(row)
        if guard:
            return guard
        if row.is_archived:
            return self._refusal("is_archived")
        if not isinstance(ts, str):
            return self._refusal("message_not_found")
        if not isinstance(text, str):
            return self._refusal("no_text")
        body = text.strip()
        if not body:
            return self._refusal("no_text")
        if len(body) > 4000:
            return self._refusal("msg_too_long")

        store = self._channel_messages(row.id)
        message = store.get(ts.strip())
        if not self._live(message):
            return self._refusal("message_not_found")
        operator = self.config.workspace.operator_user_id
        if message.user != operator:
            return self._refusal("cant_update_message")

        edit_ts = self._next_ts(row.id)
        revision = 1 + sum(
            1 for rev in self.config.revisions
            if rev.message_ts == message.ts and rev.channel_id == row.id
        )
        superseded = message.text
        message.text = body
        message.edited = EditedMark(user=operator, ts=edit_ts)
        self.config.revisions.append(
            MessageRevision(
                message_ts=message.ts,
                channel_id=row.id,
                revision=revision,
                superseded_text=superseded,
                superseded_at=self._now_denver().isoformat(),
                edited_by_user_id=operator,
            )
        )
        return {
            "ok": True,
            "channel": row.id,
            "ts": message.ts,
            "text": message.text,
            "message": self._message_view(message),
            "revision": revision,
        }

    @tool
    def delete_message(self, channel: str, ts: str) -> dict:
        """Tombstone the team lead's own misposted message without freeing its ts.

        Args:
            channel: Channel id or name containing the message.
            ts: ts of the operator's own message to tombstone.

        Returns:
            ok with channel and ts of the tombstoned message; its pin is removed, it disappears from
            search and list_pins, and get_thread still shows it. A message that currently carries a
            decision's standing refuses carrier_in_use until another message carries it.
        """
        row = self._find_channel(channel)
        guard = self._channel_guard(row)
        if guard:
            return guard
        if not isinstance(ts, str):
            return self._refusal("message_not_found")
        store = self._channel_messages(row.id)
        message = store.get(ts.strip())
        if not self._live(message):
            return self._refusal("message_not_found")
        operator = self.config.workspace.operator_user_id
        if message.user != operator:
            return self._refusal("cant_delete_message")
        for decision in self.config.decisions.values():
            if decision.channel_id == row.id and decision.carrier_ts == message.ts:
                return self._refusal("carrier_in_use")

        message.subtype = "tombstone"
        message.text = TOMBSTONE_TEXT
        message.pinned_to = []
        message.pin_created = None
        message.pin_created_by = None
        message.broadcast = False
        if message.thread_ts and message.thread_ts != message.ts:
            self._refresh_thread(row.id, message.thread_ts)
        return {"ok": True, "channel": row.id, "ts": message.ts}

    @tool
    def add_pin(self, channel: str, timestamp: str) -> dict:
        """Pin a message so the standing decision of record is recognisable in the channel.

        Args:
            channel: Channel id or name, e.g. "C07TAMARA".
            timestamp: ts of the message to pin, e.g. "1784239500.000100" for D-7.

        Returns:
            ok true once the pin is recorded; a repeat pin refuses already_pinned and a malformed
            ts refuses bad_timestamp.
        """
        row = self._find_channel(channel)
        guard = self._channel_guard(row)
        if guard:
            return guard
        if row.is_archived:
            return self._refusal("is_archived")
        if not isinstance(timestamp, str) or _parse_ts(timestamp.strip()) is None:
            return self._refusal("bad_timestamp")
        store = self._channel_messages(row.id)
        message = store.get(timestamp.strip())
        if not self._live(message):
            return self._refusal("message_not_found")
        if row.id in message.pinned_to:
            return self._refusal("already_pinned")
        message.pinned_to = list(message.pinned_to) + [row.id]
        message.pin_created = int(self._now().timestamp())
        message.pin_created_by = self.config.workspace.operator_user_id
        return {"ok": True}

    @tool
    def get_decision(self, decision_reference: str) -> dict:
        """Read one decision record with its standing, evidence, history and carrier message.

        Args:
            decision_reference: Shared decision handle carried between desks, e.g. "D-7".

        Returns:
            ok with decision: state, decided_on, meeting_reference, affected_task_key, target_list,
            revised_due_date, effective_date, evidence_references, oldest-first state_history, and a
            carrier object whose ts and permalink are the citation the board, wiki and agenda use.
        """
        if not isinstance(decision_reference, str):
            return self._refusal("decision_not_found")
        record = self._find_decision(decision_reference)
        if record is None:
            return self._refusal("decision_not_found")
        if record.channel_id not in self.config.channels:
            return self._refusal("channel_not_found")
        return {"ok": True, "decision": self._decision_view(record, with_carrier=True)}

    @tool
    def list_decisions(
        self,
        channel: Optional[str] = None,
        state: Optional[str] = None,
        affected_task_key: Optional[str] = None,
    ) -> dict:
        """List dated decisions newest-first, optionally filtered by channel, state or task.

        Args:
            channel: Channel id or name to restrict to, e.g. "tamarack-meter-portal".
            state: Exact standing filter: APPROVED, SUSPENDED or WITHDRAWN.
            affected_task_key: Board task key the decision affects, e.g. "MP-148".

        Returns:
            ok with decisions[] carrying decision_reference, channel, state, decided_on, meeting,
            affected task, target list, revised due date, effective date, decision_message_ts and the
            current carrier_ts with its carrier_permalink.
        """
        channel_id: Optional[str] = None
        if channel is not None:
            if not isinstance(channel, str):
                return self._refusal("invalid_arguments")
            row = self._find_channel(channel)
            if row is None:
                return self._refusal("channel_not_found")
            channel_id = row.id
        if state is not None:
            if not isinstance(state, str) or state not in DECISION_STATES:
                return self._refusal("invalid_state")
        if affected_task_key is not None and not isinstance(affected_task_key, str):
            return self._refusal("invalid_arguments")

        rows = list(self.config.decisions.values())
        if channel_id is not None:
            rows = [d for d in rows if d.channel_id == channel_id]
        if state is not None:
            rows = [d for d in rows if d.state == state]
        if affected_task_key is not None:
            key = affected_task_key.strip()
            rows = [d for d in rows if d.affected_task_key == key]
        rows.sort(key=lambda d: (d.decided_on, d.decision_reference), reverse=True)

        decisions = []
        for record in rows:
            view = self._decision_view(record)
            carrier = self._carrier_view(record)
            view["carrier_permalink"] = carrier["permalink"] if carrier else None
            decisions.append(view)
        return {"ok": True, "decisions": decisions}

    @tool
    def record_decision_state(
        self,
        decision_reference: str,
        state: str,
        evidence_references: List[Dict[str, str]],
        effective_date: str,
        carrier_ts: str,
        note: Optional[str] = None,
    ) -> dict:
        """Record or change a decision's standing with its evidence, date and carrier message.

        Args:
            decision_reference: Shared decision handle to update, e.g. "D-7".
            state: New standing: APPROVED, SUSPENDED or WITHDRAWN.
            evidence_references: Non-empty evidence set; each item is {reference, source} where
                source is email, document, channel_message or meeting, e.g.
                [{"reference": "DOC-2026-014", "source": "document"}].
            effective_date: Calendar date the standing takes effect, YYYY-MM-DD, on or after
                decided_on and on or after the latest recorded state's effective date, and no later
                than today in America/Denver.
            carrier_ts: ts of the live message in the decision's own thread that states this
                standing, e.g. the team lead's confirmation reply; post or edit it first.
            note: Short qualifier stored with this history entry and returned in state_history,
                e.g. "pending finance sign-off"; omit when there is nothing to add.

        Returns:
            ok with the same decision shape as get_decision, now carrying the new state, effective
            date, evidence set, carrier_ts and one appended history entry; earlier entries stay.
        """
        if not isinstance(decision_reference, str):
            return self._refusal("decision_not_found")
        record = self._find_decision(decision_reference)
        if record is None:
            return self._refusal("decision_not_found")
        if record.channel_id not in self.config.channels:
            return self._refusal("channel_not_found")
        if not isinstance(state, str) or state not in DECISION_STATES:
            return self._refusal("invalid_state")
        if not isinstance(effective_date, str):
            return self._refusal("effective_date_invalid")
        day = effective_date.strip()
        try:
            parsed = datetime.strptime(day, "%Y-%m-%d").date()
        except (TypeError, ValueError):
            return self._refusal("effective_date_invalid")
        if parsed.isoformat() != day:
            return self._refusal("effective_date_invalid")
        if day < record.decided_on or day > self._today():
            return self._refusal("effective_date_invalid")
        if record.state_history and day < record.state_history[-1].effective_date:
            return self._refusal("effective_date_invalid")
        if note is not None and not isinstance(note, str):
            return self._refusal("invalid_arguments")
        if not isinstance(carrier_ts, str):
            return self._refusal("carrier_not_in_thread")

        if not isinstance(evidence_references, list) or not evidence_references:
            return self._refusal("evidence_required")
        evidence: List[EvidenceRef] = []
        store = self.config.messages.get(record.channel_id, {})
        for item in evidence_references:
            if not isinstance(item, dict):
                return self._refusal("evidence_required")
            reference = item.get("reference")
            source = item.get("source")
            if not isinstance(reference, str) or not reference.strip():
                return self._refusal("evidence_required")
            if not isinstance(source, str) or source not in EVIDENCE_SOURCES:
                return self._refusal("evidence_required")
            if source == "channel_message" and not self._live(store.get(reference.strip())):
                return self._refusal("evidence_not_found")
            evidence.append(EvidenceRef(reference=reference.strip(), source=source))

        carrier = store.get(carrier_ts.strip())
        if not self._live(carrier):
            return self._refusal("carrier_not_in_thread")
        in_thread = carrier.ts == record.decision_message_ts or (
            carrier.thread_ts == record.decision_message_ts
        )
        if not in_thread:
            return self._refusal("carrier_not_in_thread")

        already = []
        for entry in record.state_history:
            if entry.state == state:
                already.extend(e.reference for e in entry.evidence_references)
        if all(e.reference in already for e in evidence):
            return self._refusal("duplicate_evidence")

        entry = StateEntry(
            state=state,
            changed_at=self._now_denver().isoformat(),
            effective_date=day,
            carrier_ts=carrier.ts,
            evidence_references=evidence,
            note=note,
        )
        updated = record.model_copy(
            update={
                "state": state,
                "effective_date": day,
                "carrier_ts": carrier.ts,
                "evidence_references": evidence,
                "state_history": list(record.state_history) + [entry],
            },
            deep=True,
        )
        candidate = self.config.model_dump()
        candidate["decisions"][record.decision_reference] = updated.model_dump()
        try:
            ChannelDeskState(**candidate)
        except Exception:
            return self._refusal("invalid_arguments")
        self.config.decisions[record.decision_reference] = updated
        return {"ok": True, "decision": self._decision_view(updated, with_carrier=True)}

    def _find_decision(self, reference: str) -> Optional[DecisionRecord]:
        key = reference.strip()
        if key in self.config.decisions:
            return self.config.decisions[key]
        for record in self.config.decisions.values():
            if record.decision_reference.lower() == key.lower():
                return record
        return None


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check domain invariants the host's path permissions cannot express."""
    try:
        old = ChannelDeskState(**(before or {}))
        new = ChannelDeskState(**(after or {}))
    except Exception as exc:  # invalid payload
        raise ValueError(f"state does not load: {exc}")

    for member_id, member in new.members.items():
        if member.role not in ROLES:
            raise ValueError(
                f"member {member_id} field role={member.role!r} is not one of {list(ROLES)}"
            )

    for channel_id, old_channel in old.channels.items():
        new_channel = new.channels.get(channel_id)
        if new_channel is None:
            raise ValueError(f"channel {channel_id} may not be removed")
        for field in ("name", "engagement_code", "created", "creator"):
            if getattr(old_channel, field) != getattr(new_channel, field):
                raise ValueError(
                    f"channel {channel_id} field {field} is immutable; accepted value "
                    f"{getattr(old_channel, field)!r}"
                )

    for channel_id, old_store in old.messages.items():
        new_store = new.messages.get(channel_id, {})
        for ts, old_message in old_store.items():
            new_message = new_store.get(ts)
            if new_message is None:
                raise ValueError(f"message {channel_id}/{ts} may not be removed; tombstone it instead")
            for field in ("channel_id", "user", "thread_ts", "parent_user_id", "permalink"):
                if getattr(old_message, field) != getattr(new_message, field):
                    raise ValueError(
                        f"message {channel_id}/{ts} field {field} is immutable; accepted value "
                        f"{getattr(old_message, field)!r}"
                    )
            if old_message.subtype == "tombstone" and new_message.subtype != "tombstone":
                raise ValueError(f"message {channel_id}/{ts} is a tombstone and stays deleted")
            if old_message.text != new_message.text:
                if old_message.subtype == "tombstone":
                    raise ValueError(f"message {channel_id}/{ts} is a tombstone; text is fixed")
                if new_message.edited is None or new_message.edited.user != old_message.user:
                    raise ValueError(
                        f"message {channel_id}/{ts} text may only change with an edited mark by "
                        f"its author {old_message.user}"
                    )
                matched = [
                    rev for rev in new.revisions
                    if rev.message_ts == ts and rev.channel_id == channel_id
                    and rev.superseded_text == old_message.text
                ]
                if not matched:
                    raise ValueError(
                        f"message {channel_id}/{ts} text change needs a revision row holding the "
                        f"superseded text {old_message.text!r}"
                    )
            if new_message.pinned_to and (
                new_message.pin_created is None or not new_message.pin_created_by
            ):
                raise ValueError(
                    f"message {channel_id}/{ts} is pinned and needs pin_created and pin_created_by"
                )

    if len(new.revisions) < len(old.revisions):
        raise ValueError("revisions is append-only; earlier edit history may not be removed")
    for index, rev in enumerate(old.revisions):
        if new.revisions[index].model_dump() != rev.model_dump():
            raise ValueError(
                f"revision {rev.message_ts}#{rev.revision} is committed history and may not change"
            )

    for reference, old_decision in old.decisions.items():
        new_decision = new.decisions.get(reference)
        if new_decision is None:
            raise ValueError(f"decision {reference} may not be removed")
        if new_decision.decision_message_ts != old_decision.decision_message_ts:
            raise ValueError(
                f"decision {reference} field decision_message_ts is immutable; accepted value "
                f"{old_decision.decision_message_ts!r}"
            )
        if new_decision.state not in DECISION_STATES:
            raise ValueError(
                f"decision {reference} state={new_decision.state!r} is not one of "
                f"{list(DECISION_STATES)}"
            )
        if new_decision.effective_date < new_decision.decided_on:
            raise ValueError(
                f"decision {reference} effective_date {new_decision.effective_date!r} is before "
                f"decided_on {new_decision.decided_on!r}"
            )
        if not new_decision.evidence_references:
            raise ValueError(f"decision {reference} needs at least one evidence reference")
        for item in new_decision.evidence_references:
            if item.source not in EVIDENCE_SOURCES:
                raise ValueError(
                    f"decision {reference} evidence source={item.source!r} is not one of "
                    f"{list(EVIDENCE_SOURCES)}"
                )
        store = new.messages.get(new_decision.channel_id, {})
        carrier = store.get(new_decision.carrier_ts)
        if carrier is None or carrier.subtype == "tombstone":
            raise ValueError(
                f"decision {reference} carrier_ts {new_decision.carrier_ts!r} is not a live message "
                f"in channel {new_decision.channel_id}"
            )
        if len(new_decision.state_history) < len(old_decision.state_history):
            raise ValueError(f"decision {reference} state_history may not lose entries")
        for index, prior in enumerate(old_decision.state_history):
            if new_decision.state_history[index].model_dump() != prior.model_dump():
                raise ValueError(
                    f"decision {reference} state_history entry {index} is committed and may not change"
                )
        for entry in new_decision.state_history[len(old_decision.state_history):]:
            if entry.state not in DECISION_STATES:
                raise ValueError(
                    f"decision {reference} history state={entry.state!r} is not one of "
                    f"{list(DECISION_STATES)}"
                )
            if entry.effective_date < new_decision.decided_on:
                raise ValueError(
                    f"decision {reference} history effective_date {entry.effective_date!r} is "
                    f"before decided_on {new_decision.decided_on!r}"
                )
            if not entry.evidence_references:
                raise ValueError(f"decision {reference} history entries need evidence")


def advance(state: dict, new_time: str) -> dict:
    """Advance the desk clock to new_time; nothing else is time-driven here."""
    updated = dict(state or {})
    instant = _parse_instant(new_time)
    updated["current_time"] = instant.astimezone(timezone.utc).isoformat()
    ChannelDeskState(**updated)
    return updated


TOOL_CLASS = ChannelDesk
