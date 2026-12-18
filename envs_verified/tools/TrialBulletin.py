"""TrialBulletin: the simulated Slack-style aggregate announcement channel
``#ridge-204-site-018`` for fictional study RIDGE-204 at site LV-018.

The channel stores exact free text posts with an author derived from the signed-in
session and a server timestamp derived from ``current_time``. It never scans,
filters, rewrites or deduplicates content, and it never reads any other system.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

MAX_TEXT_LEN = 40000
TS_PATTERN = r"^\d+\.\d{6}$"

_TS_RE = re.compile(r"^(\d+)\.(\d{6})$")
_CURSOR_RE = re.compile(r"^c:(\d+)$")
_CHANNEL_CURSOR_RE = re.compile(r"^ch:(\d+)$")


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def _err(status: int, error: str, field: str, message: str) -> Dict[str, object]:
    return {
        "ok": False,
        "status": status,
        "error": error,
        "field": field,
        "message": message,
    }


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _parse_instant(text: str) -> datetime:
    """Parse an ISO-8601 instant into an aware UTC datetime."""
    raw = text.strip()
    if raw.endswith("Z") or raw.endswith("z"):
        raw = raw[:-1] + "+00:00"
    parsed = datetime.fromisoformat(raw)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _stamp_utc(epoch: int) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _ts_tuple(value: str) -> Optional[tuple]:
    match = _TS_RE.match(value)
    if match is None:
        return None
    return (int(match.group(1)), int(match.group(2)))


def _is_ts(value: str) -> bool:
    return _ts_tuple(value) is not None


def _public_post(post: "Post") -> Dict[str, object]:
    edited = None
    if post.edited is not None:
        edited = {"user": post.edited.user, "ts": post.edited.ts}
    return {
        "user": post.user,
        "type": post.type,
        "ts": post.ts,
        "text": post.text,
        "mrkdwn": post.mrkdwn,
        "posted_at": post.posted_at,
        "posted_at_local": post.posted_at_local,
        "edited": edited,
        "revisions": [
            {
                "text": revision.text,
                "replaced_at": revision.replaced_at,
                "replaced_by": revision.replaced_by,
            }
            for revision in post.revisions
        ],
    }


# ---------------------------------------------------------------------------
# state models
# ---------------------------------------------------------------------------
class ChannelTopic(BaseModel):
    value: str = Field(
        default="Aggregate site notices only \u2014 RIDGE-204 at LV-018",
        description="Slack-style topic object carrying one value string.",
    )


class ChannelPurpose(BaseModel):
    value: str = Field(
        default=(
            "Site LV-018 announcements for RIDGE-204 follow-up reporting. "
            "Aggregate notices only."
        ),
        description="Slack-style purpose object carrying one value string.",
    )


class AnnouncementChannel(BaseModel):
    channel_id: str = Field(
        default="C0LV018R204",
        description="Stable opaque channel id returned by list_channels.",
    )
    name: str = Field(
        default="ridge-204-site-018",
        description="Slack-style channel name without the leading '#'.",
    )
    is_channel: bool = Field(default=True, description="Always true: a public channel.")
    is_archived: bool = Field(default=False, description="Always false: the channel stays active.")
    created: int = Field(
        default=1781100000,
        description="Epoch seconds when the channel was created (2026-06-10T14:00:00Z).",
    )
    topic: ChannelTopic = Field(default_factory=ChannelTopic, description="Read-only topic.")
    purpose: ChannelPurpose = Field(default_factory=ChannelPurpose, description="Read-only purpose.")


class PostRevision(BaseModel):
    text: str = Field(description="Superseded announcement text, stored verbatim.")
    replaced_at: str = Field(description="ISO-8601 UTC instant the text was replaced.")
    replaced_by: str = Field(description="User id that replaced the text.")


class EditStamp(BaseModel):
    user: str = Field(description="User id that edited the post.")
    ts: str = Field(description="Edit instant in '<unix-seconds>.<fraction>' form.")


class Post(BaseModel):
    ts: str = Field(
        pattern=TS_PATTERN,
        description="Message id and sort key, '<unix-seconds>.<6-digit counter>'; unique.",
    )
    user: str = Field(description="Author user id, derived from the signed-in session.")
    type: Literal["message"] = Field(default="message", description="Always 'message'.")
    text: str = Field(description="Exact submitted text, stored verbatim.")
    mrkdwn: bool = Field(default=True, description="Whether readers render mrkdwn in text.")
    posted_at: str = Field(description="ISO-8601 UTC instant derived from ts.")
    posted_at_local: str = Field(description="The same instant rendered in the site time zone.")
    edited: Optional[EditStamp] = Field(
        default=None, description="Null until updated, then the sole edit evidence."
    )
    revisions: List[PostRevision] = Field(
        default_factory=list, description="Superseded texts, oldest first."
    )


class OperatorIdentity(BaseModel):
    user_id: str = Field(default="U0DESIGNEE18", description="Signed-in author user id.")
    display_name: str = Field(default="Dana Okafor", description="Author display name.")
    role: str = Field(
        default="Site communications designee", description="Author role label."
    )
    authority: str = Field(
        default="Posting under the RIDGE-204 site research coordinator's authority.",
        description="Implied authority for every post.",
    )


def _seed_posts() -> Dict[str, Post]:
    june = Post(
        ts="1783351800.000100",
        user="U0DESIGNEE18",
        text=(
            "RIDGE-204 site LV-018: June 2026 follow-up indicator pack has been filed. "
            "Thank you to the site teams for timely data entry."
        ),
        mrkdwn=True,
        posted_at="2026-07-06T15:30:00Z",
        posted_at_local="2026-07-06T10:30:00-05:00",
    )
    maintenance = Post(
        ts="1783947600.000100",
        user="U0DESIGNEE18",
        text=(
            "RIDGE-204 site LV-018: scheduled systems maintenance Wednesday 15 July, "
            "18:00\u201320:00 CDT. Follow-up entry will be unavailable during the window."
        ),
        mrkdwn=True,
        posted_at="2026-07-13T13:00:00Z",
        posted_at_local="2026-07-13T08:00:00-05:00",
    )
    return {june.ts: june, maintenance.ts: maintenance}


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Server clock, ISO-8601; new posts are stamped from it.",
    )
    timezone: str = Field(
        default="America/Chicago",
        description="Site time zone used for the local rendering of server time.",
    )
    utc_offset_minutes: int = Field(
        default=-300,
        description="CDT offset for the site time zone at opening, used as a fallback.",
    )
    operator: OperatorIdentity = Field(
        default_factory=OperatorIdentity, description="The single signed-in operator."
    )
    channel: AnnouncementChannel = Field(
        default_factory=AnnouncementChannel, description="The one channel this member owns."
    )
    posts: Dict[str, Post] = Field(
        default_factory=_seed_posts,
        description="Stored announcements keyed by ts.",
    )


DATABASE_SCHEMA = [
    ChannelTopic,
    ChannelPurpose,
    AnnouncementChannel,
    PostRevision,
    EditStamp,
    Post,
    OperatorIdentity,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": ["/operator/display_name", "/channel/topic/value", "/channel/purpose/value"],
    "advance": [],
    "protected": [
        "/current_time",
        "/channel/channel_id",
        "/channel/name",
        "/channel/is_channel",
        "/channel/is_archived",
        "/channel/created",
        "/posts",
    ],
    "collections": {"/posts": {"key": "ts"}},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance. Pure; raises ValueError on violations."""
    if not before:
        return
    before_channel = before.get("channel") or {}
    after_channel = after.get("channel") or {}
    for name in ("channel_id", "name", "is_channel", "is_archived", "created"):
        if before_channel.get(name) != after_channel.get(name):
            raise ValueError(
                f"channel field {name!r} is immutable in {mode} mode: "
                f"expected {before_channel.get(name)!r}, got {after_channel.get(name)!r}"
            )
    before_operator = before.get("operator") or {}
    after_operator = after.get("operator") or {}
    if before_operator.get("user_id") != after_operator.get("user_id"):
        raise ValueError(
            "operator field 'user_id' is immutable in "
            f"{mode} mode: expected {before_operator.get('user_id')!r}, "
            f"got {after_operator.get('user_id')!r}"
        )

    before_posts = before.get("posts") or {}
    after_posts = after.get("posts") or {}
    for ts in sorted(before_posts):
        if ts not in after_posts:
            raise ValueError(
                f"post ts {ts!r} is committed channel history and cannot be removed in "
                f"{mode} mode; every stored post must keep its ts"
            )
        if after_posts[ts] != before_posts[ts]:
            raise ValueError(
                f"post ts {ts!r} is committed channel history and cannot be changed in "
                f"{mode} mode; only post_announcement appends and only "
                "update_announcement rewrites text (moving the old text into 'revisions')"
            )
    for ts in sorted(after_posts):
        if ts not in before_posts:
            raise ValueError(
                f"post ts {ts!r} must be appended through post_announcement, not {mode} mode; "
                "no new ts is accepted here"
            )


class TrialBulletin:
    """Simulated Slack-style announcement channel for RIDGE-204 at site LV-018."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- helpers -----------------------------------------------------------
    def _resolve_channel(self, channel: str) -> Optional[str]:
        record = self.config.channel
        if channel in (record.channel_id, record.name, "#" + record.name):
            return record.channel_id
        return None

    def _stamp_local(self, epoch: int) -> str:
        instant = datetime.fromtimestamp(epoch, timezone.utc)
        offset = self._offset_minutes(instant)
        local = instant + timedelta(minutes=offset)
        sign = "+" if offset >= 0 else "-"
        minutes = abs(offset)
        return (
            local.strftime("%Y-%m-%dT%H:%M:%S")
            + f"{sign}{minutes // 60:02d}:{minutes % 60:02d}"
        )

    def _offset_minutes(self, instant: datetime) -> int:
        try:
            from zoneinfo import ZoneInfo

            delta = instant.astimezone(ZoneInfo(self.config.timezone)).utcoffset()
            if delta is not None:
                return int(delta.total_seconds() // 60)
        except Exception:
            pass
        return self.config.utc_offset_minutes

    def _ts_fragments(self) -> List[int]:
        fragments: List[int] = []
        for ts, post in self.config.posts.items():
            parsed = _ts_tuple(ts)
            if parsed is not None:
                fragments.append(parsed[1])
            if post.edited is not None:
                parsed_edit = _ts_tuple(post.edited.ts)
                if parsed_edit is not None:
                    fragments.append(parsed_edit[1])
        return fragments

    def _highest_ts(self) -> tuple:
        highest = (0, 0)
        for ts, post in self.config.posts.items():
            parsed = _ts_tuple(ts)
            if parsed is not None and parsed > highest:
                highest = parsed
            if post.edited is not None:
                parsed_edit = _ts_tuple(post.edited.ts)
                if parsed_edit is not None and parsed_edit > highest:
                    highest = parsed_edit
        return highest

    def _allocate_ts(self) -> tuple:
        epoch = int(_parse_instant(self.config.current_time).timestamp())
        fragment = max(self._ts_fragments(), default=0) + 100
        highest = self._highest_ts()
        while True:
            candidate = f"{epoch}.{fragment:06d}"
            parsed = _ts_tuple(candidate)
            if parsed is not None and parsed > highest:
                return candidate, epoch
            fragment += 100

    def _posts_newest_first(self) -> List[Post]:
        ordered = sorted(
            self.config.posts.values(),
            key=lambda post: _ts_tuple(post.ts) or (0, 0),
            reverse=True,
        )
        return ordered

    def _commit(self, candidate: dict) -> Optional[MainModel]:
        try:
            return MainModel(**candidate)
        except Exception:
            return None

    # -- tools -------------------------------------------------------------
    @tool
    def list_channels(
        self,
        limit: int = 100,
        cursor: Optional[str] = None,
        exclude_archived: bool = False,
    ) -> dict:
        """List the announcement channels this member can post to.

        Use the returned channel id (C0LV018R204) or name (ridge-204-site-018) as the
        `channel` argument of the history, read, post and update tools. Listing is a
        pure read: nothing in the channel or its history changes.

        Args:
            limit: Maximum channel objects in this page, integer 1-1000 (default 100).
            cursor: Opaque continuation token from a previous
                response_metadata.next_cursor; omit for the first page.
            exclude_archived: When true, archived channels are omitted (default false).

        Returns:
            `ok`, HTTP-style `status` 200 and a `channels` array of channel objects
            (id, name, is_channel, is_archived, created, topic, purpose) plus
            response_metadata.next_cursor, which is "" when the listing is complete.
        """
        if not _is_int(limit) or limit < 1 or limit > 1000:
            return _err(
                400,
                "invalid_arguments",
                "limit",
                "limit must be an integer between 1 and 1000",
            )
        if not isinstance(exclude_archived, bool):
            return _err(
                400,
                "invalid_arguments",
                "exclude_archived",
                "exclude_archived must be true or false",
            )
        start = 0
        if cursor is not None:
            if not isinstance(cursor, str):
                return _err(
                    400,
                    "invalid_arguments",
                    "cursor",
                    "cursor must be an opaque token copied from response_metadata.next_cursor",
                )
            match = _CHANNEL_CURSOR_RE.match(cursor)
            if match is None:
                return _err(
                    400,
                    "invalid_arguments",
                    "cursor",
                    "cursor is not a token issued by list_channels; omit it for the first page",
                )
            start = int(match.group(1))

        channel = self.config.channel
        entries: List[Dict[str, object]] = []
        if not (exclude_archived and channel.is_archived):
            entries.append(
                {
                    "id": channel.channel_id,
                    "name": channel.name,
                    "is_channel": channel.is_channel,
                    "is_archived": channel.is_archived,
                    "created": channel.created,
                    "topic": {"value": channel.topic.value},
                    "purpose": {"value": channel.purpose.value},
                }
            )
        if start > len(entries):
            return _err(
                400,
                "invalid_arguments",
                "cursor",
                f"cursor points past the end of the {len(entries)}-channel listing; omit it for the first page",
            )
        page = entries[start : start + limit]
        next_cursor = f"ch:{start + limit}" if start + limit < len(entries) else ""
        return {
            "ok": True,
            "status": 200,
            "channels": page,
            "response_metadata": {"next_cursor": next_cursor},
        }

    @tool
    def read_channel_history(
        self,
        channel: str,
        latest: Optional[str] = None,
        oldest: Optional[str] = None,
        inclusive: bool = False,
        limit: int = 100,
        cursor: Optional[str] = None,
    ) -> dict:
        """Read stored announcements in #ridge-204-site-018, newest first.

        Use this to confirm at opening that no 2026-M07 post exists yet and, after
        posting, that exactly one message was added while every earlier notice kept
        its exact text, ts and author. Purely a read: bounds never alter stored posts.

        Args:
            channel: Channel id from list_channels (C0LV018R204) or the channel name
                ridge-204-site-018 / #ridge-204-site-018; anything else is refused.
            latest: Newest ts boundary, in the same "<seconds>.<fraction>" form as a
                post ts; omit for no upper bound.
            oldest: Oldest ts boundary in post ts form; omit for no lower bound.
            inclusive: When true, messages exactly at oldest or latest are included
                (default false: both bounds are exclusive).
            limit: Maximum messages in this page, integer 1-200 (default 100).
            cursor: Opaque token from a previous response_metadata.next_cursor; omit
                for the first page.

        Returns:
            `ok`, HTTP-style `status` 200, the resolved `channel` id and `messages`
            (user, type, ts, text, mrkdwn, posted_at, posted_at_local, edited,
            revisions) newest first, with has_more, pin_count and
            response_metadata.next_cursor ("" when complete).
        """
        if not isinstance(channel, str):
            return _err(
                404,
                "channel_not_found",
                "channel",
                "no channel matches the supplied id or name",
            )
        channel_id = self._resolve_channel(channel)
        if channel_id is None:
            return _err(
                404,
                "channel_not_found",
                "channel",
                "no channel matches the supplied id or name; list_channels returns C0LV018R204 / ridge-204-site-018",
            )
        if not isinstance(inclusive, bool):
            return _err(
                400, "invalid_arguments", "inclusive", "inclusive must be true or false"
            )
        if not _is_int(limit) or limit < 1 or limit > 200:
            return _err(
                400,
                "invalid_arguments",
                "limit",
                "limit must be an integer between 1 and 200",
            )

        bounds: Dict[str, tuple] = {}
        for name, value in (("oldest", oldest), ("latest", latest)):
            if value is None:
                continue
            if not isinstance(value, str) or _ts_tuple(value) is None:
                return _err(
                    400,
                    "invalid_arguments",
                    name,
                    f"{name} must be a ts string of the form '<unix-seconds>.<6-digit fraction>'",
                )
            bounds[name] = _ts_tuple(value)  # type: ignore[assignment]

        start = 0
        if cursor is not None:
            if not isinstance(cursor, str):
                return _err(
                    400,
                    "invalid_arguments",
                    "cursor",
                    "cursor must be an opaque token copied from response_metadata.next_cursor",
                )
            match = _CURSOR_RE.match(cursor)
            if match is None:
                return _err(
                    400,
                    "invalid_arguments",
                    "cursor",
                    "cursor is not a token issued by read_channel_history; omit it for the first page",
                )
            start = int(match.group(1))

        selected: List[Post] = []
        for post in self._posts_newest_first():
            stamp = _ts_tuple(post.ts) or (0, 0)
            if "oldest" in bounds:
                if stamp < bounds["oldest"] or (stamp == bounds["oldest"] and not inclusive):
                    continue
            if "latest" in bounds:
                if stamp > bounds["latest"] or (stamp == bounds["latest"] and not inclusive):
                    continue
            selected.append(post)

        if start > len(selected):
            return _err(
                400,
                "invalid_arguments",
                "cursor",
                f"cursor points past the end of the {len(selected)}-message result; omit it for the first page",
            )
        page = selected[start : start + limit]
        has_more = start + limit < len(selected)
        next_cursor = f"c:{start + limit}" if has_more else ""
        return {
            "ok": True,
            "status": 200,
            "channel": channel_id,
            "messages": [_public_post(post) for post in page],
            "has_more": has_more,
            "pin_count": 0,
            "response_metadata": {"next_cursor": next_cursor},
        }

    @tool
    def read_announcement(self, channel: str, ts: str) -> dict:
        """Read one stored announcement by channel and ts.

        Use the ts returned by post_announcement or read_channel_history to verify the
        stored text, author, server time and revision history independently of the write
        response. Purely a read: no post, revision or ordering is changed.

        Args:
            channel: Channel id from list_channels (C0LV018R204) or the channel name
                ridge-204-site-018 / #ridge-204-site-018; anything else is refused.
            ts: Exact post ts to read, formatted "<unix-seconds>.<6-digit fraction>" as
                returned by post_announcement, update_announcement or history.

        Returns:
            `ok`, HTTP-style `status` 200, the resolved `channel` id, the `ts` and the
            complete `message` object (user, type, ts, text, mrkdwn, posted_at,
            posted_at_local, edited, revisions).
        """
        if not isinstance(channel, str):
            return _err(
                404,
                "channel_not_found",
                "channel",
                "no channel matches the supplied id or name",
            )
        channel_id = self._resolve_channel(channel)
        if channel_id is None:
            return _err(
                404,
                "channel_not_found",
                "channel",
                "no channel matches the supplied id or name; list_channels returns C0LV018R204 / ridge-204-site-018",
            )
        if not isinstance(ts, str):
            return _err(
                400,
                "invalid_arguments",
                "ts",
                "ts must be a post ts string of the form '<unix-seconds>.<6-digit fraction>'",
            )
        post = self.config.posts.get(ts)
        if post is None:
            return _err(
                404,
                "message_not_found",
                "ts",
                "no message with that ts exists in the channel; use read_channel_history to list stored ts values",
            )
        return {
            "ok": True,
            "status": 200,
            "channel": channel_id,
            "ts": post.ts,
            "message": _public_post(post),
        }

    @tool
    def post_announcement(self, channel: str, text: str, mrkdwn: bool = True) -> dict:
        """Append an announcement to #ridge-204-site-018 exactly as submitted.

        The text is stored byte for byte with no trimming, deduplication, figure check or
        disclosure scan, and returns HTTP-style status 200 even when it carries the wrong
        counts or protected details; author and server time come from the signed-in
        session and clock and cannot be supplied or backdated. Earlier posts are untouched.

        Args:
            channel: Destination channel id from list_channels (C0LV018R204) or the name
                ridge-204-site-018 / #ridge-204-site-018; any other value is refused.
            text: Exact announcement text, 1-40000 characters, stored verbatim; it
                usually carries the aggregate eligible-participant and completed
                FUP-M3 counts.
            mrkdwn: Whether readers render Slack mrkdwn markup in text (default true).

        Returns:
            `ok`, HTTP-style `status` 200, the resolved `channel`, the new `ts` and the
            stored `message` (text, user, posted_at, posted_at_local, edited, revisions)
            that read_announcement later reproduces.
        """
        if not isinstance(channel, str) or self._resolve_channel(channel) is None:
            return _err(
                404,
                "channel_not_found",
                "channel",
                "no channel matches the supplied id or name; list_channels returns C0LV018R204 / ridge-204-site-018",
            )
        channel_id = self._resolve_channel(channel)
        if not isinstance(mrkdwn, bool):
            return _err(
                400, "invalid_arguments", "mrkdwn", "mrkdwn must be true or false"
            )
        if not isinstance(text, str) or text.strip() == "":
            return _err(
                400,
                "no_text",
                "text",
                "text must be a non-empty string of at most 40000 characters; whitespace-only text is refused",
            )
        if len(text) > MAX_TEXT_LEN:
            return _err(
                400,
                "msg_too_long",
                "text",
                f"text must be at most {MAX_TEXT_LEN} characters; received {len(text)}",
            )

        ts, epoch = self._allocate_ts()
        post = Post(
            ts=ts,
            user=self.config.operator.user_id,
            type="message",
            text=text,
            mrkdwn=mrkdwn,
            posted_at=_stamp_utc(epoch),
            posted_at_local=self._stamp_local(epoch),
        )
        candidate = self.config.model_dump()
        candidate["posts"] = dict(candidate["posts"])
        candidate["posts"][ts] = post.model_dump()
        validated = self._commit(candidate)
        if validated is None:
            return _err(
                400,
                "invalid_state",
                "text",
                "the resulting channel state failed validation; nothing was stored",
            )
        self.config = validated
        return {
            "ok": True,
            "status": 200,
            "channel": validated.channel.channel_id or channel_id,
            "ts": ts,
            "message": _public_post(validated.posts[ts]),
        }

    @tool
    def update_announcement(self, channel: str, ts: str, text: str) -> dict:
        """Replace the text of one stored announcement, keeping its ts and author.

        The replacement is stored verbatim with no figure, deduplication or disclosure
        check; the superseded text moves into `revisions`, `edited` is stamped with the
        server time, and the post's ts, user, posted_at and mrkdwn stay unchanged. Use
        this to correct a typo or wrong aggregate figure, or append a corrected notice
        instead so both posts stay readable. Nothing is deleted.

        Args:
            channel: Channel id from list_channels (C0LV018R204) or the name
                ridge-204-site-018 / #ridge-204-site-018; any other value is refused.
            ts: Exact ts of the post to rewrite, as returned by post_announcement or
                read_channel_history; the ts itself never changes.
            text: Replacement announcement text, 1-40000 characters, stored verbatim.

        Returns:
            `ok`, HTTP-style `status` 200, the resolved `channel`, the unchanged `ts`, the
            replacement `text` and the updated `message` with its edited stamp and
            oldest-first revisions that read_announcement reproduces.
        """
        if not isinstance(channel, str) or self._resolve_channel(channel) is None:
            return _err(
                404,
                "channel_not_found",
                "channel",
                "no channel matches the supplied id or name; list_channels returns C0LV018R204 / ridge-204-site-018",
            )
        channel_id = self._resolve_channel(channel)
        if not isinstance(ts, str):
            return _err(
                400,
                "invalid_arguments",
                "ts",
                "ts must be a post ts string of the form '<unix-seconds>.<6-digit fraction>'",
            )
        existing = self.config.posts.get(ts)
        if existing is None:
            return _err(
                404,
                "message_not_found",
                "ts",
                "no message with that ts exists in the channel; use read_channel_history to list stored ts values",
            )
        if not isinstance(text, str) or text.strip() == "":
            return _err(
                400,
                "no_text",
                "text",
                "text must be a non-empty string of at most 40000 characters; whitespace-only text is refused",
            )
        if len(text) > MAX_TEXT_LEN:
            return _err(
                400,
                "msg_too_long",
                "text",
                f"text must be at most {MAX_TEXT_LEN} characters; received {len(text)}",
            )

        edit_ts, epoch = self._allocate_ts()
        revisions = list(existing.revisions)
        revisions.append(
            PostRevision(
                text=existing.text,
                replaced_at=_stamp_utc(epoch),
                replaced_by=self.config.operator.user_id,
            )
        )
        updated = existing.model_copy(
            update={
                "text": text,
                "edited": EditStamp(user=self.config.operator.user_id, ts=edit_ts),
                "revisions": revisions,
            }
        )
        candidate = self.config.model_dump()
        candidate["posts"] = dict(candidate["posts"])
        candidate["posts"][ts] = updated.model_dump()
        validated = self._commit(candidate)
        if validated is None:
            return _err(
                400,
                "invalid_state",
                "text",
                "the resulting channel state failed validation; nothing was stored",
            )
        self.config = validated
        return {
            "ok": True,
            "status": 200,
            "channel": validated.channel.channel_id or channel_id,
            "ts": ts,
            "text": text,
            "message": _public_post(validated.posts[ts]),
        }


TOOL_CLASS = TrialBulletin
