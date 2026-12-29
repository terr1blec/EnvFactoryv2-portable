"""AfterChannel - Pine & Parcel's staff-only internal service-channel workspace.

A Slack-style workspace for the post-sale resolutions desk lead: discover and inspect
internal channels, post free-text case handoffs verbatim, and read them back with the
exact text, author id and timestamp.  No inbound traffic is modelled for this member
(it never receives external events), so nothing is advanceable: the workspace, channels,
staff users and the opening post history are fixed fixtures, and new posts are appended
only by the public ``post_message`` tool.
"""

import base64
import re
from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator

from src.utils.decorator import tool


TEAM_ID = "T0PINEPARCEL"
WORKSPACE_DOMAIN = "pineandparcel"
DESK_LEAD_ID = "U0DESKLEAD"
OPS_ADMIN_ID = "U0OPSADMIN"
OPENING_TIME = "2026-07-20T14:00:00+00:00"
CHANNEL_CREATED = 1783000000
TARGET_CHANNEL_ID = "C0AFTRSLS"
MAX_TEXT_LENGTH = 40000
TS_PATTERN = re.compile(r"^[0-9]+\.[0-9]{1,6}$")


class Workspace(BaseModel):
    """The single workspace tenant that owns every channel and staff user."""

    team_id: str = Field(default=TEAM_ID, description="Tenant id returned on every user record.")
    domain: str = Field(default=WORKSPACE_DOMAIN, description="Workspace host prefix used in permalinks.")


class TextSetting(BaseModel):
    """A channel topic/purpose value together with who set it and when."""

    value: str = Field(default="", description="Free-text value; may be empty.")
    creator: str = Field(default="", description="User id that last set the value; '' when unset.")
    last_set: int = Field(default=0, description="Unix seconds the value was last set; 0 when unset.")


class Channel(BaseModel):
    """A workspace channel; staff-only channels are private."""

    id: str = Field(description="Channel id, e.g. C0AFTRSLS.")
    name: str = Field(description="Channel name without '#', e.g. after-sales-resolutions.")
    name_normalized: str = Field(description="Normalized name used for matching.")
    is_channel: bool = Field(description="True for every channel in this workspace.")
    is_private: bool = Field(description="True for staff-only channels.")
    is_archived: bool = Field(description="True for the seeded archived channel.")
    is_member: bool = Field(description="Whether the signed-in desk lead belongs to the channel.")
    created: int = Field(description="Unix seconds the channel was created.")
    creator: str = Field(description="User id of the channel creator.")
    topic: TextSetting = Field(description="Channel topic object {value, creator, last_set}.")
    purpose: TextSetting = Field(description="Channel purpose object {value, creator, last_set}.")
    latest: Optional[str] = Field(
        default=None,
        description="ts of the newest post in the channel; null when the channel has no posts.",
    )


class UserProfile(BaseModel):
    """The profile block of a staff user record."""

    display_name: str = Field(description="Display name.")
    real_name: str = Field(description="Full name.")
    title: str = Field(description="Job title, e.g. Post-Sale Resolutions Desk Lead.")


class StaffUser(BaseModel):
    """A seeded workspace member used to turn a message author id into a readable author."""

    id: str = Field(description="User id, e.g. U0DESKLEAD.")
    team_id: str = Field(description="Owning workspace id.")
    name: str = Field(description="Handle, e.g. jrivera.")
    deleted: bool = Field(description="Whether the account is deactivated.")
    real_name: str = Field(description="Full name.")
    tz: str = Field(description="IANA time zone, e.g. America/New_York.")
    tz_label: str = Field(description="Time zone label, e.g. Eastern Daylight Time.")
    tz_offset: int = Field(description="Offset from UTC in seconds; -14400 in EDT.")
    is_bot: bool = Field(description="Whether the account is a bot.")
    profile: UserProfile = Field(description="Profile block {display_name, real_name, title}.")


class Message(BaseModel):
    """One top-level channel post. Case facts live only as unparsed characters in text."""

    type: Literal["message"] = Field(default="message", description="Always 'message'.")
    ts: str = Field(description="Message identity and sort key, '<unix seconds>.<six-digit suffix>'.")
    user: str = Field(description="Id of the author.")
    text: str = Field(description="The submitted characters, stored verbatim.")
    channel: str = Field(description="Id of the channel that holds this post.")

    @field_validator("ts")
    @classmethod
    def _check_ts(cls, value: str) -> str:
        if not isinstance(value, str) or not TS_PATTERN.match(value):
            raise ValueError("ts must look like '<unix seconds>.<suffix>', e.g. 1784556000.000100")
        return value


def _seed_users() -> Dict[str, StaffUser]:
    """The two seeded staff accounts: the desk lead and the operations admin."""

    lead = StaffUser(
        id=DESK_LEAD_ID,
        team_id=TEAM_ID,
        name="jrivera",
        deleted=False,
        real_name="Jordan Rivera",
        tz="America/New_York",
        tz_label="Eastern Daylight Time",
        tz_offset=-14400,
        is_bot=False,
        profile=UserProfile(
            display_name="Jordan Rivera",
            real_name="Jordan Rivera",
            title="Post-Sale Resolutions Desk Lead",
        ),
    )
    admin = StaffUser(
        id=OPS_ADMIN_ID,
        team_id=TEAM_ID,
        name="praman",
        deleted=False,
        real_name="Priya Raman",
        tz="America/New_York",
        tz_label="Eastern Daylight Time",
        tz_offset=-14400,
        is_bot=False,
        profile=UserProfile(
            display_name="Priya Raman",
            real_name="Priya Raman",
            title="Operations Systems Admin",
        ),
    )
    return {lead.id: lead, admin.id: admin}


def _seed_channels() -> Dict[str, Channel]:
    """Four seeded channels: the target plus payout-run, cs-desk and archived returns-legacy."""

    target = Channel(
        id=TARGET_CHANNEL_ID,
        name="after-sales-resolutions",
        name_normalized="after-sales-resolutions",
        is_channel=True,
        is_private=True,
        is_archived=False,
        is_member=True,
        created=CHANNEL_CREATED,
        creator=OPS_ADMIN_ID,
        topic=TextSetting(),
        purpose=TextSetting(
            value="Post-sale case handoffs to the payout team",
            creator=OPS_ADMIN_ID,
            last_set=CHANNEL_CREATED,
        ),
        latest=SEED_POSTS[-1][0],
    )
    payout = Channel(
        id="C0PAYOUT1",
        name="payout-run",
        name_normalized="payout-run",
        is_channel=True,
        is_private=True,
        is_archived=False,
        is_member=True,
        created=CHANNEL_CREATED,
        creator=OPS_ADMIN_ID,
        topic=TextSetting(),
        purpose=TextSetting(
            value="Payout team room for approved compensation runs",
            creator=OPS_ADMIN_ID,
            last_set=CHANNEL_CREATED,
        ),
        latest=None,
    )
    cs_desk = Channel(
        id="C0CSDESK01",
        name="cs-desk",
        name_normalized="cs-desk",
        is_channel=True,
        is_private=False,
        is_archived=False,
        is_member=True,
        created=CHANNEL_CREATED,
        creator=OPS_ADMIN_ID,
        topic=TextSetting(),
        purpose=TextSetting(
            value="General customer service chatter",
            creator=OPS_ADMIN_ID,
            last_set=CHANNEL_CREATED,
        ),
        latest=None,
    )
    legacy = Channel(
        id="C0LEGACY01",
        name="returns-legacy",
        name_normalized="returns-legacy",
        is_channel=True,
        is_private=False,
        is_archived=True,
        is_member=False,
        created=CHANNEL_CREATED,
        creator=OPS_ADMIN_ID,
        topic=TextSetting(),
        purpose=TextSetting(
            value="Retired returns discussion, kept for reference only",
            creator=OPS_ADMIN_ID,
            last_set=CHANNEL_CREATED,
        ),
        latest=None,
    )
    return {target.id: target, payout.id: payout, cs_desk.id: cs_desk, legacy.id: legacy}


SEED_POSTS = [
    (
        "1783699500.000100",
        "Cancelled claim CMP-2026-0629-017 on order PP-104733 - status CANCELLED, no "
        "compensation due. No action for the payout team.",
    ),
    (
        "1784059800.000100",
        "Closed: PP-104511 - GOODWILL USD 25.00 STORE_CREDIT - paid and closed on "
        "2026-07-14. Unrelated to the July return cases.",
    ),
    (
        "1784128920.000100",
        "Intake: claim CMP-2026-0715-042 for PP-104882 line 2 (DUV-LIN-SG-Q, qty 2) - "
        "complaint C-2026-0715-118 from Maya Chen. Amount TBD, status PENDING, awaiting "
        "return and prior-credit reconciliation.",
    ),
    (
        "1784212200.000100",
        "Pending review: claim CMP-2026-0716-055 - customer M. Chen (Chen, M.) on order "
        "PP-104903, line 1 (PLT-TER-CT-12). No return on file yet; different order, do not "
        "touch from the PP-104882 case.",
    ),
    (
        "1784295600.000100",
        "Reconciliation for CMP-2026-0715-042: RA-2026-0771 -> WR-2026-1184 received "
        "2026-07-17, unit 2 of 2, qty 1, disposition DAMAGED. CR-2026-0650 (USD 129.00) "
        "already credited against unit 1 on 2026-07-10, so unit 1 is excluded from any "
        "new compensation.",
    ),
    (
        "1784401500.000100",
        "Follow-up C-2026-0718-204 is a duplicate follow-up on PP-104882 line 2, not a "
        "second claim. One payable unit remains: unit 2.",
    ),
]


def _seed_messages() -> Dict[str, Message]:
    """The opening post history: case intake notes, decoys and unrelated closures."""

    posts: Dict[str, Message] = {}
    for ts, text in SEED_POSTS:
        message = Message(type="message", ts=ts, user=DESK_LEAD_ID, text=text, channel=TARGET_CHANNEL_ID)
        posts[f"{TARGET_CHANNEL_ID}:{ts}"] = message
    return posts


class ChannelWorkspaceState(BaseModel):
    """Complete AfterChannel state: one workspace, its channels, staff users and posts."""

    current_time: str = Field(
        default=OPENING_TIME,
        description="ISO-8601 instant the workspace reads as 'now'; stamped onto new posts.",
    )
    workspace: Workspace = Field(default_factory=Workspace, description="The single workspace tenant.")
    channels: Dict[str, Channel] = Field(default_factory=_seed_channels, description="Channels keyed by id.")
    users: Dict[str, StaffUser] = Field(default_factory=_seed_users, description="Staff users keyed by id.")
    messages: Dict[str, Message] = Field(
        default_factory=_seed_messages,
        description="Top-level posts keyed by '<channel>:<ts>'; append-only.",
    )

    @field_validator("current_time")
    @classmethod
    def _check_current_time(cls, value: str) -> str:
        try:
            datetime.fromisoformat(value)
        except (TypeError, ValueError):
            raise ValueError("current_time must be an ISO-8601 instant, e.g. 2026-07-20T14:00:00+00:00")
        return value


DATABASE_SCHEMA = [Workspace, TextSetting, Channel, UserProfile, StaffUser, Message, ChannelWorkspaceState]


def _parse_ts(value) -> Optional[tuple]:
    """Parse a Slack-style ts into a comparable (seconds, microseconds) tuple."""

    if not isinstance(value, str) or not TS_PATTERN.match(value):
        return None
    seconds, suffix = value.split(".")
    return (int(seconds), int(suffix.ljust(6, "0")))


def _format_ts(parsed: tuple) -> str:
    return "{}.{:06d}".format(parsed[0], parsed[1])


def _epoch_seconds(iso_value: str) -> int:
    """Unix seconds for a stored ISO-8601 instant (never reads a real clock)."""

    moment = datetime.fromisoformat(iso_value)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return int(moment.timestamp())


def _encode_cursor(kind: str, offset: int) -> str:
    raw = "{}:{}".format(kind, offset).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode_cursor(cursor: str, kind: str) -> Optional[int]:
    if not isinstance(cursor, str) or not cursor:
        return None
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        raw = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
    except Exception:
        return None
    prefix = "{}:".format(kind)
    if not raw.startswith(prefix):
        return None
    try:
        offset = int(raw[len(prefix):])
    except ValueError:
        return None
    if offset < 0:
        return None
    return offset


def _coerce_limit(value) -> Optional[int]:
    """Accept a positive integer page size (capped at 1000) or None when malformed."""

    if value is None:
        return 100
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    if value <= 0:
        return None
    return min(value, 1000)


def _channel_type(channel: Channel) -> str:
    return "private_channel" if channel.is_private else "public_channel"


def _channel_public(channel: Channel) -> dict:
    body = {
        "id": channel.id,
        "name": channel.name,
        "name_normalized": channel.name_normalized,
        "is_channel": channel.is_channel,
        "is_private": channel.is_private,
        "is_archived": channel.is_archived,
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
    if channel.latest is not None:
        body["latest"] = channel.latest
    return body


def _message_public(message: Message) -> dict:
    return {
        "type": message.type,
        "user": message.user,
        "ts": message.ts,
        "text": message.text,
    }


def _user_public(user: StaffUser) -> dict:
    return {
        "id": user.id,
        "team_id": user.team_id,
        "name": user.name,
        "deleted": user.deleted,
        "real_name": user.real_name,
        "tz": user.tz,
        "tz_label": user.tz_label,
        "tz_offset": user.tz_offset,
        "is_bot": user.is_bot,
        "profile": {
            "display_name": user.profile.display_name,
            "real_name": user.profile.real_name,
            "title": user.profile.title,
        },
    }


def _allocate_ts(state: ChannelWorkspaceState, channel_id: str, seconds: int) -> str:
    """Per-channel ts: first post in a second is .000100, always above the newest post."""

    suffix = 100
    newest = None
    for message in state.messages.values():
        if message.channel != channel_id:
            continue
        parsed = _parse_ts(message.ts)
        if parsed is not None and (newest is None or parsed > newest):
            newest = parsed
    if newest is not None and (seconds, suffix) <= newest:
        if newest[0] > seconds:
            seconds = newest[0]
        suffix = newest[1] + 100
    while True:
        if suffix > 999999:
            seconds += 1
            suffix = 100
            continue
        candidate = _format_ts((seconds, suffix))
        if "{}:{}".format(channel_id, candidate) not in state.messages:
            return candidate
        suffix += 100


AUTHORING_POLICY = {
    "seed": ["/channels", "/users"],
    "advance": [],
    "protected": ["/messages", "/workspace", "/channels/*/id", "/users/*/id"],
    "collections": {"/channels": {"key": "id"}},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain hook for Seed/Advance: keep post history append-only and references intact."""

    if mode not in ("seed", "advance"):
        raise ValueError("unknown authoring mode {!r}; expected 'seed' or 'advance'".format(mode))

    before_messages = before.get("messages")
    after_messages = after.get("messages")
    if not isinstance(after_messages, dict):
        after_messages = {}
    if isinstance(before_messages, dict) and before_messages != after_messages:
        raise ValueError(
            "messages is append-only: only post_message may add a post and no tool edits or "
            "deletes one, so history before and after authoring must be identical"
        )

    users = after.get("users")
    if not isinstance(users, dict):
        users = {}
    channels = after.get("channels")
    if not isinstance(channels, dict):
        channels = {}
    before_channels = before.get("channels")
    if not isinstance(before_channels, dict):
        before_channels = {}
    workspace = after.get("workspace")
    if not isinstance(workspace, dict):
        workspace = {}
    team_id = workspace.get("team_id")

    for user_id, user in users.items():
        if not isinstance(user, dict):
            raise ValueError("user row {!r} must be an object with id {!r}".format(user_id, user_id))
        if user.get("id") != user_id:
            raise ValueError(
                "user row {!r} must store id {!r}, found {!r}".format(user_id, user_id, user.get("id"))
            )
        if user.get("team_id") != team_id:
            raise ValueError(
                "user {} team_id must be the workspace tenant {!r}, found {!r}".format(
                    user_id, team_id, user.get("team_id")
                )
            )

    for channel_id, channel in channels.items():
        if not isinstance(channel, dict):
            raise ValueError("channel row {!r} must be an object with id {!r}".format(channel_id, channel_id))
        if channel.get("id") != channel_id:
            raise ValueError(
                "channel row {!r} must store id {!r}, found {!r}".format(
                    channel_id, channel_id, channel.get("id")
                )
            )
        creator = channel.get("creator")
        if creator not in users:
            raise ValueError(
                "channel {} creator {!r} is not a seeded user; use one of {}".format(
                    channel_id, creator, sorted(users)
                )
            )
        prior = before_channels.get(channel_id)
        if isinstance(prior, dict):
            for field_name in ("name", "is_private", "is_archived", "is_member", "created", "creator"):
                if prior.get(field_name) != channel.get(field_name):
                    raise ValueError(
                        "channel {} field {} is fixed at {!r} and cannot become {!r}; staff-only and "
                        "membership only ever hold their seeded values".format(
                            channel_id, field_name, prior.get(field_name), channel.get(field_name)
                        )
                    )
        newest_parsed = None
        newest_ts = None
        for message in after_messages.values():
            if not isinstance(message, dict) or message.get("channel") != channel_id:
                continue
            parsed = _parse_ts(message.get("ts"))
            if parsed is not None and (newest_parsed is None or parsed > newest_parsed):
                newest_parsed = parsed
                newest_ts = message.get("ts")
        if channel.get("latest") != newest_ts:
            raise ValueError(
                "channel {} latest must be the ts of its newest post ({!r}) or null when the channel "
                "has no posts, found {!r}".format(channel_id, newest_ts, channel.get("latest"))
            )

    for key, message in after_messages.items():
        if not isinstance(message, dict):
            raise ValueError("message row {!r} must be an object with ts and text".format(key))
        channel_id = message.get("channel")
        if channel_id not in channels:
            raise ValueError(
                "message {!r} points at unknown channel {!r}; channels are {}".format(
                    key, channel_id, sorted(channels)
                )
            )
        expected_key = "{}:{}".format(channel_id, message.get("ts"))
        if key != expected_key:
            raise ValueError("message row {!r} must be stored under {!r}".format(key, expected_key))
        author = message.get("user")
        if author not in users:
            raise ValueError(
                "message {!r} author {!r} is not a seeded user; use one of {}".format(key, author, sorted(users))
            )


class AfterChannel:
    """Environment entry point for the staff-only after-sales service channel workspace."""

    def __init__(self, config: dict):
        self.config = ChannelWorkspaceState(**config)

    def _channel(self, channel) -> Optional[Channel]:
        if not isinstance(channel, str):
            return None
        return self.config.channels.get(channel)

    @tool
    def list_channels(
        self,
        types: str = "public_channel",
        exclude_archived: bool = False,
        limit: int = 100,
        cursor: Optional[str] = None,
    ) -> dict:
        """List workspace channels so staff-only targets can be told apart from distractors.

        Args:
            types: Comma-separated channel types to include; any combination of
                `public_channel` and `private_channel`. Default `public_channel`, which hides
                the private staff channels such as #after-sales-resolutions.
            exclude_archived: When true, omit archived channels such as #returns-legacy.
                Default false.
            limit: Maximum channels per page. Default 100; values above 1000 are capped at 1000.
            cursor: Opaque `response_metadata.next_cursor` from a previous page; omit for the first page.

        Returns:
            `{ok: true, channels: [...], response_metadata: {next_cursor}}` with channel ids,
            names, privacy, archive/membership flags, purpose and newest-post `latest`; pass a
            non-empty `next_cursor` back to continue, it is `''` on the last page.
        """
        if types is None:
            types = "public_channel"
        if not isinstance(types, str):
            return {"ok": False, "error": "invalid_types"}
        wanted: List[str] = []
        for token in types.split(","):
            token = token.strip()
            if not token:
                continue
            if token not in ("public_channel", "private_channel"):
                return {"ok": False, "error": "invalid_types"}
            if token not in wanted:
                wanted.append(token)
        if not wanted:
            return {"ok": False, "error": "invalid_types"}

        if exclude_archived is None:
            exclude_archived = False
        if not isinstance(exclude_archived, bool):
            return {"ok": False, "error": "invalid_arguments"}
        page_size = _coerce_limit(limit)
        if page_size is None:
            return {"ok": False, "error": "invalid_arguments"}

        offset = 0
        if cursor is not None:
            if not isinstance(cursor, str):
                return {"ok": False, "error": "invalid_cursor"}
            if cursor != "":
                decoded = _decode_cursor(cursor, "channels")
                if decoded is None:
                    return {"ok": False, "error": "invalid_cursor"}
                offset = decoded

        rows = [channel for channel in self.config.channels.values() if _channel_type(channel) in wanted]
        if exclude_archived:
            rows = [channel for channel in rows if not channel.is_archived]
        rows.sort(key=lambda channel: (channel.created, channel.id))

        page = rows[offset:offset + page_size]
        next_offset = offset + page_size
        next_cursor = _encode_cursor("channels", next_offset) if next_offset < len(rows) else ""
        return {
            "ok": True,
            "channels": [_channel_public(channel) for channel in page],
            "response_metadata": {"next_cursor": next_cursor},
        }

    @tool
    def get_channel_info(self, channel: str) -> dict:
        """Inspect one channel's identity, staff-only and archived state and its newest post ts.

        Args:
            channel: Channel id such as C0AFTRSLS, obtained from `list_channels`.

        Returns:
            `{ok: true, channel: {...}}` with id, name, privacy, archive/membership flags, purpose
            and `latest` (omitted when the channel has no posts); refusals are
            `{ok: false, error: "channel_not_found"}`.
        """
        found = self._channel(channel)
        if found is None:
            return {"ok": False, "error": "channel_not_found"}
        return {"ok": True, "channel": _channel_public(found)}

    @tool
    def read_channel_history(
        self,
        channel: str,
        limit: int = 100,
        oldest: Optional[str] = None,
        latest: Optional[str] = None,
        inclusive: bool = False,
        cursor: Optional[str] = None,
    ) -> dict:
        """Read a channel's top-level posts newest-first, optionally inside a ts window.

        Args:
            channel: Channel id such as C0AFTRSLS, obtained from `list_channels`; the desk lead
                must be a member and the channel must exist.
            limit: Maximum posts per page, newest first. Default 100; values above 1000 are capped.
            oldest: Lower ts bound in `<unix seconds>.<suffix>` form, e.g. 1784401500.000100.
                Exclusive unless `inclusive` is true.
            latest: Upper ts bound in the same form. Exclusive unless `inclusive` is true.
            inclusive: When true, a post whose ts equals `oldest` or `latest` is included. Default
                false silently omits the boundary post; reading one exact post needs
                `oldest = latest = ts` with `inclusive` true.
            cursor: Opaque `response_metadata.next_cursor` from a previous page; omit for the newest page.

        Returns:
            `{ok: true, messages: [{type, user, ts, text}], has_more, response_metadata: {next_cursor}}`
            newest-first; follow a non-empty `next_cursor` until it is `''` to prove every older post
            is intact. Resolve `user` with `get_user_info`.
        """
        found = self._channel(channel)
        if found is None:
            return {"ok": False, "error": "channel_not_found"}
        if not found.is_member:
            return {"ok": False, "error": "not_in_channel"}
        if found.is_archived:
            return {"ok": False, "error": "is_archived"}

        page_size = _coerce_limit(limit)
        if page_size is None:
            return {"ok": False, "error": "invalid_arguments"}
        if inclusive is None:
            inclusive = False
        if not isinstance(inclusive, bool):
            return {"ok": False, "error": "invalid_arguments"}

        lower = None
        if oldest is not None:
            lower = _parse_ts(oldest)
            if lower is None:
                return {"ok": False, "error": "invalid_ts_oldest"}
        upper = None
        if latest is not None:
            upper = _parse_ts(latest)
            if upper is None:
                return {"ok": False, "error": "invalid_ts_latest"}

        offset = 0
        if cursor is not None:
            if not isinstance(cursor, str):
                return {"ok": False, "error": "invalid_cursor"}
            if cursor != "":
                decoded = _decode_cursor(cursor, "history:{}".format(found.id))
                if decoded is None:
                    return {"ok": False, "error": "invalid_cursor"}
                offset = decoded

        windowed = []
        for message in self.config.messages.values():
            if message.channel != found.id:
                continue
            parsed = _parse_ts(message.ts)
            if parsed is None:
                continue
            if lower is not None:
                if inclusive:
                    if parsed < lower:
                        continue
                elif parsed <= lower:
                    continue
            if upper is not None:
                if inclusive:
                    if parsed > upper:
                        continue
                elif parsed >= upper:
                    continue
            windowed.append((parsed, message))
        windowed.sort(key=lambda item: item[0], reverse=True)

        page = windowed[offset:offset + page_size]
        next_offset = offset + page_size
        next_cursor = (
            _encode_cursor("history:{}".format(found.id), next_offset)
            if next_offset < len(windowed)
            else ""
        )
        return {
            "ok": True,
            "messages": [_message_public(message) for _, message in page],
            "has_more": next_cursor != "",
            "response_metadata": {"next_cursor": next_cursor},
        }

    @tool
    def post_message(self, channel: str, text: str) -> dict:
        """Post a free-text case handoff (or a correction note) into a channel, stored verbatim.

        Appends one top-level post authored by the signed-in desk lead (U0DESKLEAD) and stamped
        from the workspace `current_time`. Business content is never examined: a wrong case, wrong
        customer, missing amount or missing resolution still succeeds and is stored byte-for-byte,
        never reformatted, deduplicated or retracted. Preconditions are transport only, and every
        refusal stores nothing and leaves the channel `latest` and history unchanged.

        Args:
            channel: Channel id to post into, such as C0AFTRSLS from `list_channels`; it must exist,
                the desk lead must be a member, and it must not be archived.
            text: Exact message body, up to 40000 characters, stored as written including
                whitespace and newlines. An empty string is refused with `no_text`.

        Returns:
            `{ok: true, channel, ts, message: {type, user, text, ts}}`. Keep `ts`: it is the post's
            identity for `get_permalink` and for citing a misfire in a later correction post.
            Refusals are `{ok: false, error}` with `channel_not_found`, `not_in_channel`,
            `is_archived`, `no_text` or `msg_too_long`.
        """
        found = self._channel(channel)
        if found is None:
            return {"ok": False, "error": "channel_not_found"}
        if not found.is_member:
            return {"ok": False, "error": "not_in_channel"}
        if found.is_archived:
            return {"ok": False, "error": "is_archived"}
        if not isinstance(text, str) or text == "":
            return {"ok": False, "error": "no_text"}
        if len(text) > MAX_TEXT_LENGTH:
            return {"ok": False, "error": "msg_too_long"}

        updated = self.config.model_copy(deep=True)
        ts = _allocate_ts(updated, found.id, _epoch_seconds(updated.current_time))
        updated.messages["{}:{}".format(found.id, ts)] = Message(
            type="message", ts=ts, user=DESK_LEAD_ID, text=text, channel=found.id
        )
        updated.channels[found.id].latest = ts
        self.config = ChannelWorkspaceState.model_validate(updated.model_dump())

        return {
            "ok": True,
            "channel": found.id,
            "ts": ts,
            "message": {"type": "message", "user": DESK_LEAD_ID, "text": text, "ts": ts},
        }

    @tool
    def get_user_info(self, user: str) -> dict:
        """Resolve a message author or channel creator id into a readable staff user record.

        Args:
            user: User id such as U0DESKLEAD or U0OPSADMIN, taken from a post's `user` field or a
                channel's `creator` field.

        Returns:
            `{ok: true, user: {id, team_id, name, deleted, real_name, tz, tz_label, tz_offset,
            is_bot, profile}}` with the author's real name, job title and zone; refusals are
            `{ok: false, error: "user_not_found"}`.
        """
        if isinstance(user, str):
            found = self.config.users.get(user)
        else:
            found = None
        if found is None:
            return {"ok": False, "error": "user_not_found"}
        return {"ok": True, "user": _user_public(found)}

    @tool
    def get_permalink(self, channel: str, message_ts: str) -> dict:
        """Build a stable workspace link for one existing post so a correction can cite it.

        Args:
            channel: Channel id containing the post, such as C0AFTRSLS.
            message_ts: Exact ts of the post, e.g. 1784556000.000100, as returned by
                `post_message` or `read_channel_history`.

        Returns:
            `{ok: true, channel, permalink}` pointing at
            https://<workspace>.slack.com/archives/<channel>/p<ts without the dot>; refusals are
            `{ok: false, error: "channel_not_found"}` or `message_not_found`.
        """
        found = self._channel(channel)
        if found is None:
            return {"ok": False, "error": "channel_not_found"}
        target = _parse_ts(message_ts)
        match = None
        if target is not None:
            for key in self.config.messages:
                message = self.config.messages[key]
                if message.channel != found.id:
                    continue
                if _parse_ts(message.ts) == target:
                    match = message
                    break
        if match is None:
            return {"ok": False, "error": "message_not_found"}
        digits = match.ts.replace(".", "")
        return {
            "ok": True,
            "channel": found.id,
            "permalink": "https://{}.slack.com/archives/{}/p{}".format(
                self.config.workspace.domain, found.id, digits
            ),
        }


TOOL_CLASS = AfterChannel
