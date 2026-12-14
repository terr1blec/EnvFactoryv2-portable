"""FrontPage: the public site of the Arden Falls newsroom.

The audience editor publishes CopyDesk-ordered English and Spanish editions of a
story as one post, holds public photo posts and short notes, records reader
replies, saved notes and topic follows, and attaches editor-approved corrections
to exactly one post edition while keeping the original wording readable.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

LOCAL_TZ = timezone(timedelta(hours=-4))
UTC = timezone.utc

EDITIONS: Dict[str, str] = {"english": "en", "spanish": "es"}
POST_KINDS = ["story", "photo", "note"]
POST_STATES = ["scheduled", "published", "withdrawn"]
EDITION_STATES = ["scheduled", "published", "withdrawn"]
REPLY_STATES = ["visible", "hidden"]
NOTE_STATES = ["saved", "removed"]
FOLLOW_STATES = ["active", "ended"]
CORRECTION_KINDS = ["correction", "clarification", "editor_note"]
REASON_CODES = [
    "schedule_error",
    "content_error",
    "source_superseded",
    "duplicate_edition",
    "editorial_request",
    "reader_report",
]
HIDE_REASON_CODES = ["reader_report", "editorial_request"]
ORDER_STATUSES = ["recorded", "consumed", "withdrawn"]
EVENT_TYPES = [
    "post_created",
    "post_updated",
    "edition_scheduled",
    "edition_amended",
    "edition_published",
    "edition_cancelled",
    "correction_applied",
    "correction_superseded",
    "reply_recorded",
    "reply_hidden",
    "note_saved",
    "post_withdrawn",
    "post_reopened",
]

TOPIC_SEED: Dict[str, Tuple[str, str]] = {
    "eastside-water": ("Eastside water", "eastside-water"),
    "lead-service-lines": ("Lead service lines", "lead-service-lines"),
    "public-health": ("Public health", "public-health"),
    "city-council": ("City council", "city-council"),
    "water-utility": ("Arden Falls Water Works", "water-utility"),
}

READER_SEED: Dict[str, Tuple[str, str, str]] = {
    "reader-001": ("Marisol Vega", "@marisolv", "2026-06-02T09:00:00Z"),
    "reader-002": ("Dee Whitcomb", "@deewhit", "2026-06-11T13:30:00Z"),
    "reader-003": ("Tomas Ibarra", "@tibarra", "2026-06-28T18:45:00Z"),
}


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def _parse_instant(value: str) -> datetime:
    """Parse an ISO-8601 instant, requiring an explicit offset."""
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        raise ValueError("instant must carry an explicit UTC offset")
    return parsed


def _utc_iso(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _local_iso(moment: datetime) -> str:
    return moment.astimezone(LOCAL_TZ).isoformat()


def _now(state_time: str) -> datetime:
    return _parse_instant(state_time)


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    body: Dict[str, str] = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"error": body}


# --------------------------------------------------------------------------
# reference records
# --------------------------------------------------------------------------
class Topic(BaseModel):
    topic_code: str = Field(description="Stable topic code.")
    display_name: str = Field(description="Public label.")
    slug: str = Field(description="URL segment.")
    state: Literal["active", "retired"] = Field(default="active", description="Catalog state.")


class Reader(BaseModel):
    reader_reference: str = Field(description="Stable reader identifier.")
    display_name: str = Field(description="Public name.")
    handle: str = Field(description="Public handle.")
    joined_at: str = Field(description="UTC instant the reader joined.")
    state: Literal["active", "closed"] = Field(default="active", description="Reader state.")


class Byline(BaseModel):
    reporter_id: str = Field(description="Reporter or author identifier.")
    display_name: str = Field(description="Public display name.")


class Translator(BaseModel):
    translator_id: str = Field(description="Translator identifier.")
    display_name: str = Field(description="Translator display name.")


class ArtifactByline(BaseModel):
    author_id: str = Field(description="Author identifier.")
    display_name: str = Field(description="Author display name.")


class PhotoFile(BaseModel):
    file_name: str = Field(description="File name.")
    media_type: str = Field(description="Media type, e.g. image/jpeg.")
    byte_size: int = Field(ge=0, description="Byte size.")
    sha256: str = Field(description="Content digest.")


class PublishedVersion(BaseModel):
    version_number: int = Field(ge=1, description="Sequential version number.")
    headline: str = Field(description="Headline snapshot.")
    dek: str = Field(default="", description="Dek snapshot.")
    body: str = Field(description="Body snapshot.")
    approved_revision_reference: str = Field(description="Approved revision bound to the snapshot.")
    published_at_local: str = Field(description="Publication instant in Arden Falls local time.")
    published_at_utc: str = Field(description="Publication instant in UTC.")


class AmendmentPriorValues(BaseModel):
    headline: Optional[str] = Field(default=None, description="Prior headline.")
    dek: Optional[str] = Field(default=None, description="Prior dek.")
    body: Optional[str] = Field(default=None, description="Prior body.")
    byline: Optional[Byline] = Field(default=None, description="Prior byline.")
    translated_by: Optional[Translator] = Field(default=None, description="Prior translator.")
    scheduled_publish_local: Optional[str] = Field(default=None, description="Prior local instant.")


class Amendment(BaseModel):
    amended_at: str = Field(description="UTC instant of the amendment.")
    reason_code: str = Field(description="Local reason code.")
    prior_values: AmendmentPriorValues = Field(description="Values replaced by the amendment.")
    correction_reference: Optional[str] = Field(default=None, description="Correction carried by the amendment.")


class CorrectionNotice(BaseModel):
    correction_reference: str = Field(description="CopyDesk correction reference.")
    post_reference: str = Field(description="Targeted post.")
    edition_reference: str = Field(description="Targeted edition.")
    edition: Literal["english", "spanish"] = Field(description="Edition label.")
    correction_kind: Literal["correction", "clarification", "editor_note"] = Field(description="Correction kind.")
    approved_wording: str = Field(description="CopyDesk approved wording.")
    approved_at: str = Field(description="UTC instant the wording was recorded.")
    applied_at: str = Field(description="UTC instant the correction was attached.")
    applied_before_publication: bool = Field(description="True when the edition was still scheduled.")
    target_edition_state_at_application: Literal["scheduled", "published"] = Field(
        description="Edition state when the correction was applied."
    )
    public_visible: bool = Field(description="True when shown as a public notice.")
    placement: Optional[Literal["above_original"]] = Field(default=None, description="Public placement.")
    supersedes_correction_reference: Optional[str] = Field(default=None, description="Replaced notice.")
    superseded_by_correction_reference: Optional[str] = Field(default=None, description="Replacement notice.")


class EditionPublication(BaseModel):
    edition_reference: str = Field(description="Stable edition identifier.")
    post_reference: str = Field(description="Owning story post.")
    edition: Literal["english", "spanish"] = Field(description="Edition label.")
    language_tag: Literal["en", "es"] = Field(description="Language tag.")
    order_reference: str = Field(description="Consumed CopyDesk order.")
    approved_revision_reference: str = Field(description="Approved revision bound to the edition.")
    decision_reference: Optional[str] = Field(default=None, description="CopyDesk decision reference.")
    headline: str = Field(description="Current or frozen headline.")
    dek: str = Field(default="", description="Standfirst; empty when absent.")
    body: str = Field(description="Current or frozen body.")
    byline: Byline = Field(description="Byline copied from the approved revision.")
    translated_by: Optional[Translator] = Field(default=None, description="Translator for a Spanish edition.")
    scheduled_publish_local: str = Field(description="Scheduled instant in Arden Falls local time.")
    scheduled_publish_utc: str = Field(description="Scheduled instant in UTC.")
    edition_state: Literal["scheduled", "published", "withdrawn"] = Field(description="Edition state.")
    first_published_at_local: Optional[str] = Field(default=None, description="First publication local instant.")
    first_published_at_utc: Optional[str] = Field(default=None, description="First publication UTC instant.")
    published_versions: List[PublishedVersion] = Field(default_factory=list, description="Immutable versions.")
    corrections: List[CorrectionNotice] = Field(default_factory=list, description="Applied corrections.")
    amendments: List[Amendment] = Field(default_factory=list, description="Prior-value amendment records.")
    withdrawal_reason_code: Optional[str] = Field(default=None, description="Reason code when withdrawn.")
    withdrawn_at: Optional[str] = Field(default=None, description="UTC instant of withdrawal.")


class PublicationEvent(BaseModel):
    event_reference: str = Field(description="Stable event identifier.")
    event_type: str = Field(description="Event type.")
    edition: Optional[str] = Field(default=None, description="Edition label when edition-scoped.")
    occurred_at: str = Field(description="UTC instant of the event.")
    details: Dict[str, str] = Field(default_factory=dict, description="Event details.")


class StoryPost(BaseModel):
    post_reference: str = Field(description="Stable post identifier.")
    story_reference: str = Field(description="Upstream story key.")
    slug: str = Field(description="URL segment.")
    post_kind: Literal["story", "photo", "note"] = Field(description="Post kind.")
    canonical_path: str = Field(default="", description="Public path; empty until first publication.")
    topic_codes: List[str] = Field(default_factory=list, description="Topic codes.")
    post_state: Literal["scheduled", "published", "withdrawn"] = Field(description="Post state.")
    created_at: str = Field(description="UTC instant the post was minted.")
    created_by: str = Field(description="Operator label.")
    edition_references: List[str] = Field(default_factory=list, description="Attached editions in order.")
    order_references: List[str] = Field(default_factory=list, description="Consumed order references.")
    publication_history: List[PublicationEvent] = Field(default_factory=list, description="Append-only trail.")
    caption: str = Field(default="", description="Photo caption; empty for other kinds.")
    credit: str = Field(default="", description="Photo credit; empty for other kinds.")
    photo_file: Optional[PhotoFile] = Field(default=None, description="Photo identity; null for other kinds.")
    captured_at: Optional[str] = Field(default=None, description="Capture instant in local time.")
    body_text: str = Field(default="", description="Note text; empty for other kinds.")
    artifact_byline: Optional[ArtifactByline] = Field(default=None, description="Author of a photo or note post.")
    published_at_local: Optional[str] = Field(default=None, description="Publication local instant.")
    published_at_utc: Optional[str] = Field(default=None, description="Publication UTC instant.")
    artifact_state: Optional[Literal["published", "withdrawn"]] = Field(default=None, description="Artifact state.")
    withdrawal_reason_code: Optional[str] = Field(default=None, description="Artifact withdrawal reason.")


class PublicationOrderRecord(BaseModel):
    order_reference: str = Field(description="CopyDesk order identifier.")
    story_reference: str = Field(description="Upstream story key.")
    edition: Literal["english", "spanish"] = Field(description="Edition label.")
    language_tag: Literal["en", "es"] = Field(description="Language tag.")
    approved_revision_reference: str = Field(description="Approved revision bound to the edition.")
    decision_reference: Optional[str] = Field(default=None, description="CopyDesk decision reference.")
    scheduled_publish_local: str = Field(description="Ordered local instant.")
    scheduled_publish_utc: str = Field(description="Ordered UTC instant.")
    issued_at: str = Field(description="Instant CopyDesk issued the order.")
    status: Literal["recorded", "consumed", "withdrawn"] = Field(description="Order status.")
    recorded_at: str = Field(description="UTC instant FrontPage recorded the order.")
    post_reference: Optional[str] = Field(default=None, description="Post the order was scheduled onto.")
    consumed_at: Optional[str] = Field(default=None, description="UTC instant the order was consumed.")
    withdrawn_at: Optional[str] = Field(default=None, description="UTC instant of withdrawal.")
    withdrawal_reason_code: Optional[str] = Field(default=None, description="Withdrawal reason.")


class TopicFollow(BaseModel):
    follow_reference: str = Field(description="Stable follow identifier.")
    topic_code: str = Field(description="Followed topic.")
    reader_reference: str = Field(description="Following reader.")
    followed_at_local: str = Field(description="Follow local instant.")
    followed_at_utc: str = Field(description="Follow UTC instant.")
    state: Literal["active", "ended"] = Field(description="Follow state.")
    ended_at: Optional[str] = Field(default=None, description="UTC instant the follow ended.")


class Reply(BaseModel):
    reply_reference: str = Field(description="Stable reply identifier.")
    post_reference: str = Field(description="Owning post.")
    reader_reference: str = Field(description="Replying reader.")
    display_name: str = Field(description="Display name snapshot.")
    body_text: str = Field(description="Reply text.")
    created_at_local: str = Field(description="Creation local instant.")
    created_at_utc: str = Field(description="Creation UTC instant.")
    parent_reply_reference: Optional[str] = Field(default=None, description="Parent reply for one-level replies.")
    status: Literal["visible", "hidden"] = Field(description="Reply status.")
    moderation_reason_code: Optional[str] = Field(default=None, description="Reason code when hidden.")


class SavedNote(BaseModel):
    save_reference: str = Field(description="Stable save identifier.")
    post_reference: str = Field(description="Owning post.")
    reader_reference: str = Field(description="Saving reader.")
    note_text: str = Field(description="Private note text.")
    saved_at: str = Field(description="UTC instant saved.")
    state: Literal["saved", "removed"] = Field(description="Save state.")


class MainModel(BaseModel):
    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Current instant, UTC.")
    time_zone_name: str = Field(default="America/New_York", description="Site time zone.")
    time_zone_offset: str = Field(default="-04:00", description="July 2026 offset.")
    topics: Dict[str, Topic] = Field(default_factory=dict, description="Topic catalog.")
    readers: Dict[str, Reader] = Field(default_factory=dict, description="Reader roster.")
    orders: Dict[str, PublicationOrderRecord] = Field(default_factory=dict, description="Recorded orders.")
    posts: Dict[str, StoryPost] = Field(default_factory=dict, description="All posts by reference.")
    editions: Dict[str, EditionPublication] = Field(default_factory=dict, description="All editions.")
    replies: Dict[str, Reply] = Field(default_factory=dict, description="All replies.")
    saved_notes: Dict[str, SavedNote] = Field(default_factory=dict, description="All saved notes.")
    follows: Dict[str, TopicFollow] = Field(default_factory=dict, description="All topic follows.")
    post_seq: int = Field(default=0, description="Post id counter.")
    edition_seq: int = Field(default=0, description="Edition id counter.")
    event_seq: int = Field(default=0, description="Event id counter.")
    reply_seq: int = Field(default=0, description="Reply id counter.")
    save_seq: int = Field(default=0, description="Saved note id counter.")
    follow_seq: int = Field(default=0, description="Follow id counter.")


AUTHORING_POLICY = {
    "seed": [
        "/topics",
        "/readers",
        "/orders",
        "/editions",
    ],
    "advance": [
        "/posts",
        "/editions",
        "/replies",
        "/saved_notes",
        "/follows",
        "/orders",
    ],
    "protected": [
        "/current_time",
        "/time_zone_name",
        "/time_zone_offset",
        "/post_seq",
        "/edition_seq",
        "/event_seq",
        "/reply_seq",
        "/save_seq",
        "/follow_seq",
        "/posts/*/post_reference",
        "/editions/*/edition_reference",
        "/editions/*/published_versions",
    ],
    "collections": {
        "/topics": {"key": "topic_code"},
        "/readers": {"key": "reader_reference"},
        "/orders": {"key": "order_reference"},
        "/posts": {"key": "post_reference", "counter": "/post_seq"},
        "/editions": {"key": "edition_reference", "counter": "/edition_seq"},
        "/replies": {"key": "reply_reference", "counter": "/reply_seq"},
        "/saved_notes": {"key": "save_reference", "counter": "/save_seq"},
        "/follows": {"key": "follow_reference", "counter": "/follow_seq"},
    },
}


def _seed_topics() -> Dict[str, Topic]:
    return {
        code: Topic(topic_code=code, display_name=name, slug=slug, state="active")
        for code, (name, slug) in TOPIC_SEED.items()
    }


def _seed_readers() -> Dict[str, Reader]:
    return {
        ref: Reader(
            reader_reference=ref,
            display_name=name,
            handle=handle,
            joined_at=joined,
            state="active",
        )
        for ref, (name, handle, joined) in READER_SEED.items()
    }


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed and Advance authoring."""
    after_topics = after.get("topics") or {}
    after_readers = after.get("readers") or {}
    after_posts = after.get("posts") or {}
    after_editions = after.get("editions") or {}
    after_orders = after.get("orders") or {}

    for code, topic in after_topics.items():
        if topic.get("topic_code") != code:
            raise ValueError(f"topics[{code}].topic_code must equal the map key {code!r}")

    for ref, reader in after_readers.items():
        if reader.get("reader_reference") != ref:
            raise ValueError(f"readers[{ref}].reader_reference must equal the map key {ref!r}")

    for ref, post in after_posts.items():
        if post.get("post_reference") != ref:
            raise ValueError(f"posts[{ref}].post_reference must equal the map key {ref!r}")
        for code in post.get("topic_codes") or []:
            if code not in after_topics:
                raise ValueError(
                    f"posts[{ref}].topic_codes contains unknown topic {code!r}; "
                    f"accepted topics: {sorted(after_topics)}"
                )
        for ed_ref in post.get("edition_references") or []:
            edition = after_editions.get(ed_ref)
            if edition is None:
                raise ValueError(
                    f"posts[{ref}].edition_references references unknown edition {ed_ref!r}"
                )
            if edition.get("post_reference") != ref:
                raise ValueError(
                    f"posts[{ref}].edition_references links edition {ed_ref!r} owned by "
                    f"{edition.get('post_reference')!r}"
                )
        for order_ref in post.get("order_references") or []:
            if order_ref not in after_orders:
                raise ValueError(
                    f"posts[{ref}].order_references references unknown order {order_ref!r}"
                )

    for ref, edition in after_editions.items():
        if edition.get("edition_reference") != ref:
            raise ValueError(f"editions[{ref}].edition_reference must equal the map key {ref!r}")
        post_ref = edition.get("post_reference")
        if post_ref not in after_posts:
            raise ValueError(
                f"editions[{ref}].post_reference references unknown post {post_ref!r}"
            )
        if ref not in (after_posts[post_ref].get("edition_references") or []):
            raise ValueError(
                f"editions[{ref}].post_reference {post_ref!r} does not list the edition in "
                f"edition_references"
            )
        order_ref = edition.get("order_reference")
        order = after_orders.get(order_ref)
        if order is None:
            raise ValueError(
                f"editions[{ref}].order_reference references unknown order {order_ref!r}"
            )
        if order.get("edition") != edition.get("edition"):
            raise ValueError(
                f"editions[{ref}].edition {edition.get('edition')!r} does not match order "
                f"{order_ref!r} edition {order.get('edition')!r}"
            )
        if order.get("approved_revision_reference") != edition.get("approved_revision_reference"):
            raise ValueError(
                f"editions[{ref}].approved_revision_reference must match order {order_ref!r}"
            )
        if edition.get("language_tag") != EDITIONS.get(edition.get("edition", ""), None):
            raise ValueError(
                f"editions[{ref}].language_tag must be 'en' for english or 'es' for spanish"
            )

    for ref, order in after_orders.items():
        if order.get("order_reference") != ref:
            raise ValueError(f"orders[{ref}].order_reference must equal the map key {ref!r}")
        if order.get("language_tag") != EDITIONS.get(order.get("edition", ""), None):
            raise ValueError(
                f"orders[{ref}].language_tag must be 'en' for english or 'es' for spanish"
            )
        post_ref = order.get("post_reference")
        if post_ref is not None and post_ref not in after_posts:
            raise ValueError(
                f"orders[{ref}].post_reference references unknown post {post_ref!r}"
            )

    for name in ("replies", "saved_notes"):
        for ref, row in (after.get(name) or {}).items():
            post_ref = row.get("post_reference")
            if post_ref not in after_posts:
                raise ValueError(
                    f"{name}[{ref}].post_reference references unknown post {post_ref!r}"
                )
            reader_ref = row.get("reader_reference")
            if reader_ref not in after_readers:
                raise ValueError(
                    f"{name}[{ref}].reader_reference references unknown reader {reader_ref!r}; "
                    f"accepted readers: {sorted(after_readers)}"
                )

    for ref, row in (after.get("follows") or {}).items():
        if row.get("topic_code") not in after_topics:
            raise ValueError(
                f"follows[{ref}].topic_code references unknown topic {row.get('topic_code')!r}"
            )
        if row.get("reader_reference") not in after_readers:
            raise ValueError(
                f"follows[{ref}].reader_reference references unknown reader "
                f"{row.get('reader_reference')!r}"
            )


class FrontPage:
    """The public site of the Arden Falls newsroom."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)
        if not self.config.topics:
            self.config.topics = _seed_topics()
        if not self.config.readers:
            self.config.readers = _seed_readers()

    # ------------------------------------------------------------------
    # internal helpers (undecorated)
    # ------------------------------------------------------------------
    def _now(self) -> datetime:
        return _now(self.config.current_time)

    def _next(self, attr: str) -> int:
        value = getattr(self.config, attr) + 1
        setattr(self.config, attr, value)
        return value

    def _new_post_ref(self) -> str:
        while True:
            ref = f"post-{self._next('post_seq'):04d}"
            if ref not in self.config.posts:
                return ref

    def _new_edition_ref(self) -> str:
        while True:
            ref = f"ed-{self._next('edition_seq'):04d}"
            if ref not in self.config.editions:
                return ref

    def _new_reply_ref(self) -> str:
        while True:
            ref = f"rep-{self._next('reply_seq'):04d}"
            if ref not in self.config.replies:
                return ref

    def _new_save_ref(self) -> str:
        while True:
            ref = f"sav-{self._next('save_seq'):04d}"
            if ref not in self.config.saved_notes:
                return ref

    def _new_follow_ref(self) -> str:
        while True:
            ref = f"flw-{self._next('follow_seq'):04d}"
            if ref not in self.config.follows:
                return ref

    def _event(self, post: StoryPost, event_type: str, edition: Optional[str] = None,
               details: Optional[Dict[str, str]] = None) -> PublicationEvent:
        event = PublicationEvent(
            event_reference=f"evt-{self._next('event_seq'):04d}",
            event_type=event_type,
            edition=edition,
            occurred_at=_utc_iso(self._now()),
            details=details or {},
        )
        post.publication_history.append(event)
        return event

    def _topic_codes_valid(self, codes: List[str]) -> Optional[dict]:
        for code in codes:
            topic = self.config.topics.get(code)
            if topic is None:
                return _err(
                    "unknown_topic_code",
                    f"topic_code {code!r} is not in the catalogue; accepted values: "
                    + ", ".join(sorted(self.config.topics)),
                    "topic_codes",
                )
        return None

    def _live_slugs(self, exclude_post: Optional[str] = None) -> List[str]:
        slugs: List[str] = []
        for ref, post in self.config.posts.items():
            if ref == exclude_post:
                continue
            if post.post_kind == "story":
                if post.post_state in ("scheduled", "published"):
                    slugs.append(post.slug)
            elif post.artifact_state == "published":
                slugs.append(post.slug)
        return slugs

    def _story_post(self, post_reference: str) -> Optional[StoryPost]:
        post = self.config.posts.get(post_reference)
        if post is None or post.post_kind != "story":
            return None
        return post

    def _resolve_post(self, post_reference: Optional[str], story_reference: Optional[str],
                      slug: Optional[str]) -> Tuple[Optional[StoryPost], Optional[dict]]:
        supplied = [v for v in (post_reference, story_reference, slug) if v is not None]
        if not supplied:
            return None, _err(
                "identifier_required",
                "supply post_reference, story_reference or slug",
                "post_reference",
            )
        if post_reference is not None:
            post = self.config.posts.get(post_reference)
            if post is None:
                return None, _err("post_not_found", "no post matches the supplied reference", "post_reference")
            return post, None
        if story_reference is not None:
            matches = [
                p for p in self.config.posts.values()
                if p.post_kind == "story" and p.story_reference == story_reference
            ]
            matches.sort(key=lambda p: p.post_reference)
            if not matches:
                return None, _err("post_not_found", "no post matches the supplied story_reference", "story_reference")
            return matches[0], None
        matches = [p for p in self.config.posts.values() if p.slug == slug]
        matches.sort(key=lambda p: p.post_reference)
        if not matches:
            return None, _err("post_not_found", "no post matches the supplied slug", "slug")
        return matches[0], None

    def _editions_of(self, post: StoryPost) -> List[EditionPublication]:
        rows = [self.config.editions[r] for r in post.edition_references if r in self.config.editions]
        return rows

    def _edition_by_label(self, post: StoryPost, edition: str) -> Optional[EditionPublication]:
        for row in self._editions_of(post):
            if row.edition == edition:
                return row
        return None

    def _current_edition(self, post: StoryPost, edition: str) -> Optional[EditionPublication]:
        """Most recently attached edition record for a label."""
        found = None
        for row in self._editions_of(post):
            if row.edition == edition:
                found = row
        return found

    def _active_followers(self, topic_code: str) -> int:
        return sum(
            1 for f in self.config.follows.values()
            if f.topic_code == topic_code and f.state == "active"
        )

    def _is_public(self, post: StoryPost) -> bool:
        if post.post_kind == "story":
            return any(e.edition_state == "published" for e in self._editions_of(post))
        return post.artifact_state == "published"

    def _first_published_utc(self, post: StoryPost) -> Optional[str]:
        if post.post_kind == "story":
            stamps = [
                e.first_published_at_utc for e in self._editions_of(post)
                if e.first_published_at_utc is not None
            ]
            if not stamps:
                return None
            return min(stamps)
        return post.published_at_utc

    def _post_summary(self, post: StoryPost) -> dict:
        row: Dict[str, object] = {
            "post_reference": post.post_reference,
            "story_reference": post.story_reference if post.post_kind == "story" else None,
            "slug": post.slug,
            "post_kind": post.post_kind,
            "post_state": post.post_state if post.post_kind == "story" else post.artifact_state,
            "topic_codes": list(post.topic_codes),
            "first_published_at_local": None,
            "first_published_at_utc": None,
        }
        if post.post_kind == "story":
            row["editions"] = [
                {"edition": e.edition, "edition_state": e.edition_state}
                for e in self._editions_of(post)
            ]
            stamps = [e.first_published_at_local for e in self._editions_of(post) if e.first_published_at_local]
            if stamps:
                row["first_published_at_local"] = sorted(
                    stamps, key=lambda s: _parse_instant(s)
                )[0]
        else:
            row["editions"] = []
            row["first_published_at_local"] = post.published_at_local
        row["first_published_at_utc"] = self._first_published_utc(post)
        return row

    def _edition_view(self, edition: EditionPublication) -> dict:
        return {
            "edition_reference": edition.edition_reference,
            "edition": edition.edition,
            "language_tag": edition.language_tag,
            "edition_state": edition.edition_state,
            "order_reference": edition.order_reference,
            "approved_revision_reference": edition.approved_revision_reference,
            "decision_reference": edition.decision_reference,
            "byline": edition.byline.model_dump(),
            "translated_by": edition.translated_by.model_dump() if edition.translated_by else None,
            "headline": edition.headline,
            "dek": edition.dek,
            "body": edition.body,
            "scheduled_publish_local": edition.scheduled_publish_local,
            "scheduled_publish_utc": edition.scheduled_publish_utc,
            "first_published_at_local": edition.first_published_at_local,
            "first_published_at_utc": edition.first_published_at_utc,
            "published_versions": [v.model_dump() for v in edition.published_versions],
            "corrections": [c.model_dump() for c in edition.corrections],
            "amendments": [a.model_dump() for a in edition.amendments],
            "withdrawal_reason_code": edition.withdrawal_reason_code,
            "withdrawn_at": edition.withdrawn_at,
        }

    def _order_view(self, order: PublicationOrderRecord) -> dict:
        return {
            "order_reference": order.order_reference,
            "story_reference": order.story_reference,
            "edition": order.edition,
            "language_tag": order.language_tag,
            "approved_revision_reference": order.approved_revision_reference,
            "decision_reference": order.decision_reference,
            "scheduled_publish_local": order.scheduled_publish_local,
            "scheduled_publish_utc": order.scheduled_publish_utc,
            "issued_at": order.issued_at,
            "status": order.status,
            "recorded_at": order.recorded_at,
            "post_reference": order.post_reference,
            "consumed_at": order.consumed_at,
            "withdrawn_at": order.withdrawn_at,
            "withdrawal_reason_code": order.withdrawal_reason_code,
        }

    def _correction_public(self, notice: CorrectionNotice) -> dict:
        return {
            "correction_reference": notice.correction_reference,
            "correction_kind": notice.correction_kind,
            "approved_wording": notice.approved_wording,
            "placement": notice.placement,
            "applied_at_local": _local_iso(_parse_instant(notice.applied_at)),
            "applied_at_utc": notice.applied_at,
            "supersedes_correction_reference": notice.supersedes_correction_reference,
            "superseded_by_correction_reference": notice.superseded_by_correction_reference,
        }

    def _run(self, builder) -> dict:
        """Run builder against a candidate copy of the state and install on success."""
        candidate = FrontPage(self.config.model_dump())
        result = builder(candidate)
        if isinstance(result, dict) and "error" in result:
            return result
        MainModel(**candidate.config.model_dump())
        self.config = candidate.config
        return result

    def _paginate(self, rows: List[dict], page: int, per_page: int):
        total = len(rows)
        total_pages = (total + per_page - 1) // per_page if total else 0
        start = (page - 1) * per_page
        return rows[start:start + per_page], {
            "pagination": {
                "page": page,
                "per_page": per_page,
                "total": total,
                "total_pages": total_pages,
            }
        }

    def _full_post_view(self, post: StoryPost) -> dict:
        view: Dict[str, object] = {
            "post_reference": post.post_reference,
            "story_reference": post.story_reference if post.post_kind == "story" else None,
            "slug": post.slug,
            "post_kind": post.post_kind,
            "post_state": post.post_state if post.post_kind == "story" else post.artifact_state,
            "canonical_path": post.canonical_path,
            "topic_codes": list(post.topic_codes),
            "created_at": post.created_at,
            "created_by": post.created_by,
            "order_references": list(post.order_references),
            "editions": [self._edition_view(e) for e in self._editions_of(post)],
            "replies": [
                {
                    "reply_reference": r.reply_reference,
                    "post_reference": r.post_reference,
                    "reader_reference": r.reader_reference,
                    "display_name": r.display_name,
                    "body_text": r.body_text,
                    "created_at_local": r.created_at_local,
                    "created_at_utc": r.created_at_utc,
                    "parent_reply_reference": r.parent_reply_reference,
                    "status": r.status,
                    "moderation_reason_code": r.moderation_reason_code,
                }
                for r in sorted(self.config.replies.values(), key=lambda x: x.reply_reference)
                if r.post_reference == post.post_reference
            ],
            "saved_notes": [
                {
                    "save_reference": n.save_reference,
                    "post_reference": n.post_reference,
                    "reader_reference": n.reader_reference,
                    "note_text": n.note_text,
                    "saved_at": n.saved_at,
                    "state": n.state,
                }
                for n in sorted(self.config.saved_notes.values(), key=lambda x: x.save_reference)
                if n.post_reference == post.post_reference
            ],
            "topic_follows": [
                {"topic_code": code, "active_followers": self._active_followers(code)}
                for code in post.topic_codes
            ],
            "publication_history": [
                {
                    "event_reference": ev.event_reference,
                    "event_type": ev.event_type,
                    "edition": ev.edition,
                    "occurred_at": ev.occurred_at,
                    "details": dict(ev.details),
                }
                for ev in post.publication_history
            ],
        }
        if post.post_kind != "story":
            view.update(
                {
                    "caption": post.caption,
                    "credit": post.credit,
                    "body_text": post.body_text,
                    "photo_file": post.photo_file.model_dump() if post.photo_file else None,
                    "captured_at": post.captured_at,
                    "byline": post.artifact_byline.model_dump() if post.artifact_byline else None,
                    "published_at_local": post.published_at_local,
                    "published_at_utc": post.published_at_utc,
                    "state": post.artifact_state,
                    "withdrawal_reason_code": post.withdrawal_reason_code,
                }
            )
        return view

    # ------------------------------------------------------------------
    # public tools
    # ------------------------------------------------------------------
    @tool
    def list_reference_data(self) -> dict:
        """Return every closed catalogue value and the seeded local roster.

        Returns the edition labels with language tags, post kinds, post/edition/reply/
        saved-note/follow states, correction kinds, local reason codes, the topic
        catalogue, the reader roster and the site time zone. Call it before any write.
        """
        return {
            "editions": [
                {"edition": label, "language_tag": tag} for label, tag in EDITIONS.items()
            ],
            "post_kinds": list(POST_KINDS),
            "states": {
                "post": list(POST_STATES),
                "edition": list(EDITION_STATES),
                "reply": list(REPLY_STATES),
                "saved_note": list(NOTE_STATES),
                "follow": list(FOLLOW_STATES),
            },
            "correction_kinds": list(CORRECTION_KINDS),
            "reason_codes": list(REASON_CODES),
            "reply_moderation_reason_codes": list(HIDE_REASON_CODES),
            "order_statuses": list(ORDER_STATUSES),
            "topics": [
                {
                    "topic_code": t.topic_code,
                    "display_name": t.display_name,
                    "slug": t.slug,
                }
                for t in sorted(self.config.topics.values(), key=lambda x: x.topic_code)
            ],
            "readers": [
                {
                    "reader_reference": r.reader_reference,
                    "display_name": r.display_name,
                    "handle": r.handle,
                }
                for r in sorted(self.config.readers.values(), key=lambda x: x.reader_reference)
            ],
            "time_zone": {
                "name": self.config.time_zone_name,
                "utc_offset": self.config.time_zone_offset,
                "dst_note": "EDT 8 Mar - 1 Nov 2026",
            },
        }

    @tool
    def record_publication_order(
        self,
        order_reference: str,
        story_reference: str,
        edition: Literal["english", "spanish"],
        language_tag: Literal["en", "es"],
        approved_revision_reference: str,
        scheduled_publish_local: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        issued_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        decision_reference: Optional[str] = None,
    ) -> dict:
        """Register a CopyDesk publication order for exactly one story edition.

        Args:
            order_reference: CopyDesk order identifier, unique on this site.
            story_reference: Upstream story key the order belongs to.
            edition: `english` or `spanish`.
            language_tag: `en` for english, `es` for spanish; must agree with edition.
            approved_revision_reference: The StoryDesk revision CopyDesk approved.
            scheduled_publish_local: Ordered instant, ISO 8601 with -04:00, in the future.
            issued_at: Instant CopyDesk issued the order; not later than the current instant.
            decision_reference: Optional CopyDesk decision reference, stored as given.

        Returns:
            The stored order with its UTC instant and `recorded` status; pass
            `order_reference` to create_story_post or schedule_edition.
        """
        def build(env: FrontPage) -> dict:
            for name, value in (
                ("order_reference", order_reference),
                ("story_reference", story_reference),
                ("approved_revision_reference", approved_revision_reference),
            ):
                if not isinstance(value, str):
                    return _err("invalid_type", f"{name} must be a string", name)
                if not value.strip():
                    return _err("blank_value", f"{name} must not be blank", name)
            if decision_reference is not None and not isinstance(decision_reference, str):
                return _err("invalid_type", "decision_reference must be a string or null", "decision_reference")
            if edition not in EDITIONS:
                return _err("invalid_edition", "edition must be english or spanish", "edition")
            if language_tag != EDITIONS[edition]:
                return _err(
                    "language_tag_mismatch",
                    f"language_tag for {edition} must be {EDITIONS[edition]}",
                    "language_tag",
                )
            if order_reference in env.config.orders:
                return _err(
                    "duplicate_order_reference",
                    "order_reference already exists; a corrected order uses a new reference",
                    "order_reference",
                )
            if not isinstance(scheduled_publish_local, str) or not isinstance(issued_at, str):
                return _err("invalid_type", "instants must be ISO 8601 strings", "scheduled_publish_local")
            try:
                local_dt = _parse_instant(scheduled_publish_local)
            except (ValueError, TypeError):
                return _err("invalid_instant", "scheduled_publish_local is not an ISO 8601 instant", "scheduled_publish_local")
            if local_dt.utcoffset() != timedelta(hours=-4):
                return _err(
                    "invalid_local_offset",
                    "scheduled_publish_local must carry the -04:00 Arden Falls offset",
                    "scheduled_publish_local",
                )
            try:
                issued_dt = _parse_instant(issued_at)
            except (ValueError, TypeError):
                return _err("invalid_instant", "issued_at is not an ISO 8601 instant", "issued_at")
            now = env._now()
            if local_dt <= now:
                return _err("scheduled_time_in_past", "scheduled_publish_local must be after the current instant", "scheduled_publish_local")
            if issued_dt > now:
                return _err("issued_in_future", "issued_at may not be after the current instant", "issued_at")
            record = PublicationOrderRecord(
                order_reference=order_reference,
                story_reference=story_reference,
                edition=edition,
                language_tag=language_tag,
                approved_revision_reference=approved_revision_reference,
                decision_reference=decision_reference,
                scheduled_publish_local=local_dt.isoformat(),
                scheduled_publish_utc=_utc_iso(local_dt),
                issued_at=_utc_iso(issued_dt),
                status="recorded",
                recorded_at=_utc_iso(now),
            )
            env.config.orders[order_reference] = record
            return env._order_view(record)

        return self._run(build)

    @tool
    def list_publication_orders(
        self,
        story_reference: Optional[str] = None,
        edition: Optional[Literal["english", "spanish"]] = None,
        status: Optional[Literal["recorded", "consumed", "withdrawn"]] = None,
        post_reference: Optional[str] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """List recorded CopyDesk orders so an order reference can be found before writing.

        Args:
            story_reference: Filter by upstream story key.
            edition: Filter by `english` or `spanish`.
            status: Filter by `recorded`, `consumed` or `withdrawn`.
            post_reference: Filter to orders consumed onto one post.
            page: Page number, default 1.
            per_page: Rows per page, default 20, maximum 100.

        Returns:
            `rows` of order summaries plus `meta.pagination` with page, per_page, total
            and total_pages; rows are ordered by order_reference.
        """
        if status is not None and status not in ORDER_STATUSES:
            return _err("invalid_status", "status must be recorded, consumed or withdrawn", "status")
        if edition is not None and edition not in EDITIONS:
            return _err("invalid_edition", "edition must be english or spanish", "edition")
        if not isinstance(page, int) or isinstance(page, bool) or page < 1:
            return _err("invalid_page", "page must be an integer of at least 1", "page")
        if not isinstance(per_page, int) or isinstance(per_page, bool) or not 1 <= per_page <= 100:
            return _err("invalid_per_page", "per_page must be an integer between 1 and 100", "per_page")
        rows = []
        for order in sorted(self.config.orders.values(), key=lambda o: o.order_reference):
            if story_reference is not None and order.story_reference != story_reference:
                continue
            if edition is not None and order.edition != edition:
                continue
            if status is not None and order.status != status:
                continue
            if post_reference is not None and order.post_reference != post_reference:
                continue
            rows.append(self._order_view(order))
        sliced, meta = self._paginate(rows, page, per_page)
        return {"rows": sliced, "meta": meta}

    @tool
    def create_story_post(
        self,
        order_reference: str,
        slug: str,
        topic_codes: List[str],
    ) -> dict:
        """Mint the single stable public post for a story from a recorded order.

        Args:
            order_reference: A `recorded` order from record_publication_order; it
                supplies the story_reference.
            slug: URL segment inherited from the story case, unique among live posts.
            topic_codes: Topic codes from list_reference_data topics.

        Returns:
            The new story post with `post_reference`, `scheduled` state and its
            `post_created` history event; use the reference to schedule an edition.
        """
        def build(env: FrontPage) -> dict:
            if not isinstance(order_reference, str) or not order_reference.strip():
                return _err("blank_value", "order_reference must not be blank", "order_reference")
            order = env.config.orders.get(order_reference)
            if order is None:
                return _err("order_not_found", "no recorded order matches order_reference", "order_reference")
            if order.status != "recorded":
                return _err(
                    "order_not_recorded",
                    f"order {order_reference} is {order.status}; only a recorded order can open a post",
                    "order_reference",
                )
            if not isinstance(slug, str):
                return _err("invalid_type", "slug must be a string", "slug")
            if not slug.strip():
                return _err("blank_value", "slug must not be blank", "slug")
            if not isinstance(topic_codes, list) or not all(isinstance(c, str) for c in topic_codes):
                return _err("invalid_type", "topic_codes must be a list of topic codes", "topic_codes")
            problem = env._topic_codes_valid(topic_codes)
            if problem:
                return problem
            for post in env.config.posts.values():
                if post.post_kind == "story" and post.story_reference == order.story_reference \
                        and post.post_state in ("scheduled", "published"):
                    return _err(
                        "story_post_exists",
                        f"story {order.story_reference} already has live post {post.post_reference}",
                        "order_reference",
                    )
            if slug in env._live_slugs():
                return _err("slug_taken", "slug is already used by a live post", "slug")
            post = StoryPost(
                post_reference=env._new_post_ref(),
                story_reference=order.story_reference,
                slug=slug,
                post_kind="story",
                canonical_path="",
                topic_codes=list(topic_codes),
                post_state="scheduled",
                created_at=_utc_iso(env._now()),
                created_by="audience-editor",
            )
            env._event(post, "post_created", None, {"slug": slug})
            env.config.posts[post.post_reference] = post
            return env._full_post_view(post)

        return self._run(build)

    @tool
    def update_story_post(
        self,
        post_reference: str,
        slug: Optional[str] = None,
        topic_codes: Optional[List[str]] = None,
    ) -> dict:
        """Correct the slug or topic tags of a story post before anything publishes.

        Args:
            post_reference: Live story post from create_story_post or list_posts.
            slug: Replacement URL segment; only while no edition has published.
            topic_codes: Replacement topic codes from the topic catalogue.

        Returns:
            The updated post header with `slug`, `topic_codes`, `post_state` and the
            appended `post_updated` history event recording prior and new values.
        """
        def build(env: FrontPage) -> dict:
            post = env._story_post(post_reference) if isinstance(post_reference, str) else None
            if post is None:
                return _err("post_not_found", "no story post matches post_reference", "post_reference")
            if post.post_state == "withdrawn":
                return _err("post_withdrawn", "a withdrawn post cannot be updated", "post_reference")
            if slug is None and topic_codes is None:
                return _err("nothing_to_update", "supply slug or topic_codes", "slug")
            prior_slug = post.slug
            prior_topics = list(post.topic_codes)
            if slug is not None:
                if not isinstance(slug, str):
                    return _err("invalid_type", "slug must be a string", "slug")
                if not slug.strip():
                    return _err("blank_value", "slug must not be blank", "slug")
                if any(e.edition_state == "published" for e in env._editions_of(post)):
                    return _err("slug_locked", "slug cannot change after the first edition published", "slug")
                if slug != post.slug and slug in env._live_slugs(exclude_post=post.post_reference):
                    return _err("slug_taken", "slug is already used by a live post", "slug")
                post.slug = slug
            if topic_codes is not None:
                if not isinstance(topic_codes, list) or not all(isinstance(c, str) for c in topic_codes):
                    return _err("invalid_type", "topic_codes must be a list of topic codes", "topic_codes")
                problem = env._topic_codes_valid(topic_codes)
                if problem:
                    return problem
                post.topic_codes = list(topic_codes)
            env._event(
                post,
                "post_updated",
                None,
                {
                    "prior_slug": prior_slug,
                    "after_slug": post.slug,
                    "prior_topic_codes": ",".join(prior_topics),
                    "after_topic_codes": ",".join(post.topic_codes),
                },
            )
            return {
                "post_reference": post.post_reference,
                "slug": post.slug,
                "post_kind": post.post_kind,
                "topic_codes": list(post.topic_codes),
                "post_state": post.post_state,
                "canonical_path": post.canonical_path,
                "publication_history": [
                    {
                        "event_reference": ev.event_reference,
                        "event_type": ev.event_type,
                        "edition": ev.edition,
                        "occurred_at": ev.occurred_at,
                        "details": dict(ev.details),
                    }
                    for ev in post.publication_history
                ],
            }

        return self._run(build)

    @tool
    def schedule_edition(
        self,
        post_reference: str,
        order_reference: str,
        headline: str,
        body: str,
        byline: Dict[str, str],
        scheduled_publish_local: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        dek: str = "",
        translated_by: Optional[Dict[str, str]] = None,
    ) -> dict:
        """Attach one ordered edition with its approved-revision snapshot to a story post.

        Args:
            post_reference: Live story post from create_story_post.
            order_reference: A `recorded` order for this story and edition.
            headline: Headline snapshot of the approved revision.
            body: Body text snapshot of the approved revision.
            byline: Object with keys `reporter_id` and `display_name`.
            scheduled_publish_local: Ordered instant, ISO 8601 with -04:00; must equal
                the order's instant and be in the future.
            dek: Optional standfirst; empty string when none.
            translated_by: Object with `translator_id` and `display_name`; required for
                a spanish edition, omitted for english.

        Returns:
            The scheduled edition with `edition_reference`, `scheduled_publish_utc` and
            `order_status` `consumed`; publish_edition releases it once due. A post
            withdrawn before anything published returns to `scheduled` here.
        """
        def build(env: FrontPage) -> dict:
            post = env._story_post(post_reference) if isinstance(post_reference, str) else None
            if post is None:
                return _err("post_not_found", "no story post matches post_reference", "post_reference")
            # A post withdrawn before anything published stays reschedulable from a
            # new recorded order; the withdrawn edition records are kept for audit.
            reopening = post.post_state == "withdrawn"
            if reopening and any(e.edition_state == "published" for e in env._editions_of(post)):
                return _err("post_withdrawn", "a withdrawn post cannot take a new edition", "post_reference")
            order = env.config.orders.get(order_reference) if isinstance(order_reference, str) else None
            if order is None:
                return _err("order_not_found", "no recorded order matches order_reference", "order_reference")
            if order.status != "recorded":
                return _err(
                    "order_not_recorded",
                    f"order {order_reference} is {order.status}; only a recorded order schedules an edition",
                    "order_reference",
                )
            if order.story_reference != post.story_reference:
                return _err(
                    "order_story_mismatch",
                    f"order belongs to story {order.story_reference}, post to {post.story_reference}",
                    "order_reference",
                )
            if not isinstance(headline, str) or not headline.strip():
                return _err("blank_value", "headline must not be blank", "headline")
            if not isinstance(body, str) or not body.strip():
                return _err("blank_value", "body must not be blank", "body")
            if not isinstance(dek, str):
                return _err("invalid_type", "dek must be a string", "dek")
            if not isinstance(byline, dict):
                return _err("invalid_byline", "byline must be an object with reporter_id and display_name", "byline")
            reporter_id = byline.get("reporter_id")
            reporter_name = byline.get("display_name")
            if not isinstance(reporter_id, str) or not reporter_id.strip() \
                    or not isinstance(reporter_name, str) or not reporter_name.strip():
                return _err("invalid_byline", "byline needs non-blank reporter_id and display_name", "byline")
            translator = None
            if translated_by is not None:
                if not isinstance(translated_by, dict):
                    return _err("invalid_translator", "translated_by must be an object with translator_id and display_name", "translated_by")
                tid = translated_by.get("translator_id")
                tname = translated_by.get("display_name")
                if not isinstance(tid, str) or not tid.strip() or not isinstance(tname, str) or not tname.strip():
                    return _err("invalid_translator", "translated_by needs non-blank translator_id and display_name", "translated_by")
                translator = Translator(translator_id=tid, display_name=tname)
            if order.edition == "spanish" and translator is None:
                return _err("translator_required", "a spanish edition needs translated_by with translator_id and display_name", "translated_by")
            if order.edition == "english" and translator is not None:
                return _err("translator_not_allowed", "an english edition does not carry a translator", "translated_by")
            if not isinstance(scheduled_publish_local, str):
                return _err("invalid_type", "scheduled_publish_local must be an ISO 8601 string", "scheduled_publish_local")
            try:
                local_dt = _parse_instant(scheduled_publish_local)
            except (ValueError, TypeError):
                return _err("invalid_instant", "scheduled_publish_local is not an ISO 8601 instant", "scheduled_publish_local")
            if local_dt.utcoffset() != timedelta(hours=-4):
                return _err("invalid_local_offset", "scheduled_publish_local must carry the -04:00 Arden Falls offset", "scheduled_publish_local")
            if _utc_iso(local_dt) != order.scheduled_publish_utc:
                return _err(
                    "scheduled_time_mismatch",
                    f"scheduled_publish_local must match the order instant {order.scheduled_publish_local}",
                    "scheduled_publish_local",
                )
            if local_dt <= env._now():
                return _err("scheduled_time_in_past", "scheduled_publish_local must be after the current instant", "scheduled_publish_local")
            existing = env._current_edition(post, order.edition)
            if existing is not None and existing.edition_state in ("scheduled", "published"):
                return _err(
                    "edition_already_exists",
                    f"post already has a {order.edition} edition that is {existing.edition_state}",
                    "order_reference",
                )
            edition = EditionPublication(
                edition_reference=env._new_edition_ref(),
                post_reference=post.post_reference,
                edition=order.edition,
                language_tag=order.language_tag,
                order_reference=order.order_reference,
                approved_revision_reference=order.approved_revision_reference,
                decision_reference=order.decision_reference,
                headline=headline,
                dek=dek,
                body=body,
                byline=Byline(reporter_id=reporter_id, display_name=reporter_name),
                translated_by=translator,
                scheduled_publish_local=local_dt.isoformat(),
                scheduled_publish_utc=order.scheduled_publish_utc,
                edition_state="scheduled",
            )
            env.config.editions[edition.edition_reference] = edition
            post.edition_references.append(edition.edition_reference)
            if order.order_reference not in post.order_references:
                post.order_references.append(order.order_reference)
            order.status = "consumed"
            order.post_reference = post.post_reference
            order.consumed_at = _utc_iso(env._now())
            if reopening:
                post.post_state = "scheduled"
                env._event(
                    post,
                    "post_reopened",
                    edition.edition,
                    {
                        "edition_reference": edition.edition_reference,
                        "order_reference": order.order_reference,
                        "prior_post_state": "withdrawn",
                    },
                )
            env._event(
                post,
                "edition_scheduled",
                edition.edition,
                {
                    "edition_reference": edition.edition_reference,
                    "order_reference": order.order_reference,
                    "approved_revision_reference": edition.approved_revision_reference,
                    "scheduled_publish_utc": edition.scheduled_publish_utc,
                },
            )
            view = env._edition_view(edition)
            view["order_status"] = order.status
            return view

        return self._run(build)

    @tool
    def amend_scheduled_edition(
        self,
        post_reference: str,
        edition: Literal["english", "spanish"],
        reason_code: Literal[
            "schedule_error",
            "content_error",
            "source_superseded",
            "duplicate_edition",
            "editorial_request",
            "reader_report",
        ],
        headline: Optional[str] = None,
        dek: Optional[str] = None,
        body: Optional[str] = None,
        byline: Optional[Dict[str, str]] = None,
        translated_by: Optional[Dict[str, str]] = None,
        scheduled_publish_local: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
    ) -> dict:
        """Correct a not-yet-published edition under a reason code, keeping prior values.

        Args:
            post_reference: Story post owning the edition.
            edition: Edition label to amend: `english` or `spanish`.
            reason_code: Local reason code recorded with the amendment.
            headline: Replacement headline; omit to keep the current value.
            dek: Replacement dek; omit to keep the current value.
            body: Replacement body text; omit to keep the current value.
            byline: Replacement object with `reporter_id` and `display_name`.
            translated_by: Replacement translator object; spanish editions only.
            scheduled_publish_local: Replacement instant, ISO 8601 with -04:00, in the future.

        Returns:
            The amended edition with its current text and instants plus `amendments`,
            the prior-value records; the edition stays `scheduled`.
        """
        def build(env: FrontPage) -> dict:
            post = env._story_post(post_reference) if isinstance(post_reference, str) else None
            if post is None:
                return _err("post_not_found", "no story post matches post_reference", "post_reference")
            target = env._current_edition(post, edition) if edition in EDITIONS else None
            if target is None:
                return _err("edition_not_found", f"post has no {edition} edition", "edition")
            if target.edition_state == "published":
                return _err("edition_published", "published edition text changes only through a correction notice", "edition")
            if target.edition_state == "withdrawn":
                return _err("edition_withdrawn", "a withdrawn edition cannot be amended", "edition")
            if reason_code not in REASON_CODES:
                return _err("invalid_reason_code", "reason_code is not a local reason code", "reason_code")
            now = env._now()
            if now >= _parse_instant(target.scheduled_publish_utc):
                return _err(
                    "edition_due",
                    "the scheduled instant has passed; publish the edition and correct it publicly",
                    "edition",
                )
            if not any(
                v is not None
                for v in (headline, dek, body, byline, translated_by, scheduled_publish_local)
            ):
                return _err("nothing_to_update", "supply at least one amendable field", "headline")
            prior = AmendmentPriorValues()
            if headline is not None:
                if not isinstance(headline, str) or not headline.strip():
                    return _err("blank_value", "headline must not be blank", "headline")
                prior.headline = target.headline
                target.headline = headline
            if dek is not None:
                if not isinstance(dek, str):
                    return _err("invalid_type", "dek must be a string", "dek")
                prior.dek = target.dek
                target.dek = dek
            if body is not None:
                if not isinstance(body, str) or not body.strip():
                    return _err("blank_value", "body must not be blank", "body")
                prior.body = target.body
                target.body = body
            if byline is not None:
                if not isinstance(byline, dict):
                    return _err("invalid_byline", "byline must be an object with reporter_id and display_name", "byline")
                rid = byline.get("reporter_id")
                rname = byline.get("display_name")
                if not isinstance(rid, str) or not rid.strip() or not isinstance(rname, str) or not rname.strip():
                    return _err("invalid_byline", "byline needs non-blank reporter_id and display_name", "byline")
                prior.byline = target.byline
                target.byline = Byline(reporter_id=rid, display_name=rname)
            if translated_by is not None:
                if target.edition != "spanish":
                    return _err("translator_not_allowed", "an english edition does not carry a translator", "translated_by")
                if not isinstance(translated_by, dict):
                    return _err("invalid_translator", "translated_by must be an object with translator_id and display_name", "translated_by")
                tid = translated_by.get("translator_id")
                tname = translated_by.get("display_name")
                if not isinstance(tid, str) or not tid.strip() or not isinstance(tname, str) or not tname.strip():
                    return _err("invalid_translator", "translated_by needs non-blank translator_id and display_name", "translated_by")
                prior.translated_by = target.translated_by
                target.translated_by = Translator(translator_id=tid, display_name=tname)
            if scheduled_publish_local is not None:
                if not isinstance(scheduled_publish_local, str):
                    return _err("invalid_type", "scheduled_publish_local must be an ISO 8601 string", "scheduled_publish_local")
                try:
                    local_dt = _parse_instant(scheduled_publish_local)
                except (ValueError, TypeError):
                    return _err("invalid_instant", "scheduled_publish_local is not an ISO 8601 instant", "scheduled_publish_local")
                if local_dt.utcoffset() != timedelta(hours=-4):
                    return _err("invalid_local_offset", "scheduled_publish_local must carry the -04:00 Arden Falls offset", "scheduled_publish_local")
                if local_dt <= now:
                    return _err("scheduled_time_in_past", "scheduled_publish_local must be after the current instant", "scheduled_publish_local")
                prior.scheduled_publish_local = target.scheduled_publish_local
                target.scheduled_publish_local = local_dt.isoformat()
                target.scheduled_publish_utc = _utc_iso(local_dt)
            target.amendments.append(
                Amendment(amended_at=_utc_iso(now), reason_code=reason_code, prior_values=prior)
            )
            env._event(
                post,
                "edition_amended",
                target.edition,
                {
                    "edition_reference": target.edition_reference,
                    "reason_code": reason_code,
                    "scheduled_publish_utc": target.scheduled_publish_utc,
                },
            )
            return env._edition_view(target)

        return self._run(build)

    @tool
    def publish_edition(
        self,
        post_reference: str,
        edition: Literal["english", "spanish"],
    ) -> dict:
        """Release a scheduled edition at or after its due instant.

        Args:
            post_reference: Story post owning the edition.
            edition: Edition label to publish: `english` or `spanish`.

        Returns:
            The published edition with `first_published_at_local`, its immutable
            `published_versions` entry and the post's `canonical_path`; a call before the
            scheduled instant is refused and changes nothing.
        """
        def build(env: FrontPage) -> dict:
            post = env._story_post(post_reference) if isinstance(post_reference, str) else None
            if post is None:
                return _err("post_not_found", "no story post matches post_reference", "post_reference")
            target = env._current_edition(post, edition) if edition in EDITIONS else None
            if target is None:
                return _err("edition_not_found", f"post has no {edition} edition", "edition")
            if target.edition_state == "published":
                return _err("edition_already_published", "the edition is already published", "edition")
            if target.edition_state == "withdrawn":
                return _err("edition_withdrawn", "a withdrawn edition cannot be published", "edition")
            order = env.config.orders.get(target.order_reference)
            if order is None or order.status != "consumed" or order.post_reference != post.post_reference:
                return _err("order_missing", "the edition has no consumed publication order on this post", "edition")
            now = env._now()
            if now < _parse_instant(target.scheduled_publish_utc):
                return _err("not_yet_due", "edition cannot publish before its scheduled instant", "edition")
            local_iso = _local_iso(now)
            utc_iso = _utc_iso(now)
            target.edition_state = "published"
            target.first_published_at_local = local_iso
            target.first_published_at_utc = utc_iso
            target.published_versions.append(
                PublishedVersion(
                    version_number=len(target.published_versions) + 1,
                    headline=target.headline,
                    dek=target.dek,
                    body=target.body,
                    approved_revision_reference=target.approved_revision_reference,
                    published_at_local=local_iso,
                    published_at_utc=utc_iso,
                )
            )
            post.post_state = "published"
            if not post.canonical_path:
                local_dt = _parse_instant(local_iso)
                post.canonical_path = f"/{local_dt:%Y/%m/%d}/{post.slug}/"
            env._event(
                post,
                "edition_published",
                target.edition,
                {
                    "edition_reference": target.edition_reference,
                    "version_number": str(len(target.published_versions)),
                    "published_at_utc": utc_iso,
                },
            )
            return {
                "post_reference": post.post_reference,
                "post_state": post.post_state,
                "canonical_path": post.canonical_path,
                "edition_reference": target.edition_reference,
                "edition": target.edition,
                "edition_state": target.edition_state,
                "first_published_at_local": target.first_published_at_local,
                "first_published_at_utc": target.first_published_at_utc,
                "published_versions": [v.model_dump() for v in target.published_versions],
                "corrections": [c.model_dump() for c in target.corrections],
            }

        return self._run(build)

    @tool
    def withdraw_edition(
        self,
        post_reference: str,
        edition: Literal["english", "spanish"],
        reason_code: Literal[
            "schedule_error",
            "content_error",
            "source_superseded",
            "duplicate_edition",
            "editorial_request",
            "reader_report",
        ],
    ) -> dict:
        """Withdraw a scheduled edition before it publishes and release its order.

        Args:
            post_reference: Story post owning the edition.
            edition: Edition label to withdraw: `english` or `spanish`.
            reason_code: Local reason code recorded with the withdrawal.

        Returns:
            The withdrawn edition with `withdrawn_at`, its order status and the post's
            resulting `post_state`; the edition never appears publicly.
        """
        def build(env: FrontPage) -> dict:
            post = env._story_post(post_reference) if isinstance(post_reference, str) else None
            if post is None:
                return _err("post_not_found", "no story post matches post_reference", "post_reference")
            target = env._current_edition(post, edition) if edition in EDITIONS else None
            if target is None:
                return _err("edition_not_found", f"post has no {edition} edition", "edition")
            if target.edition_state == "published":
                return _err("edition_published", "a published edition cannot be withdrawn; use a correction notice", "edition")
            if target.edition_state == "withdrawn":
                return _err("edition_already_withdrawn", "the edition is already withdrawn", "edition")
            if reason_code not in REASON_CODES:
                return _err("invalid_reason_code", "reason_code is not a local reason code", "reason_code")
            now = env._now()
            utc_iso = _utc_iso(now)
            target.edition_state = "withdrawn"
            target.withdrawn_at = utc_iso
            target.withdrawal_reason_code = reason_code
            order = env.config.orders.get(target.order_reference)
            if order is not None:
                order.status = "withdrawn"
                order.withdrawn_at = utc_iso
                order.withdrawal_reason_code = reason_code
            env._event(
                post,
                "edition_cancelled",
                target.edition,
                {
                    "edition_reference": target.edition_reference,
                    "reason_code": reason_code,
                    "order_reference": target.order_reference,
                },
            )
            if not any(e.edition_state == "published" for e in env._editions_of(post)):
                post.post_state = "withdrawn"
                env._event(post, "post_withdrawn", target.edition, {"reason_code": reason_code})
            return {
                "post_reference": post.post_reference,
                "post_state": post.post_state,
                "edition_reference": target.edition_reference,
                "edition": target.edition,
                "edition_state": target.edition_state,
                "withdrawn_at": target.withdrawn_at,
                "withdrawal_reason_code": target.withdrawal_reason_code,
                "order_reference": target.order_reference,
                "order_status": order.status if order else None,
                "publicly_visible": False,
            }

        return self._run(build)

    def _correction_reference_taken(self, reference: str) -> bool:
        for edition in self.config.editions.values():
            for notice in edition.corrections:
                if notice.correction_reference == reference:
                    return True
        return False

    def _attach_correction(
        self,
        post: StoryPost,
        target: EditionPublication,
        correction_reference: str,
        correction_kind: str,
        approved_wording: str,
        approved_at: Optional[str],
        supersedes: Optional[str],
        corrected_headline: Optional[str],
        corrected_body: Optional[str],
    ) -> dict:
        """Validate and attach one CopyDesk-approved correction to one edition."""
        if correction_kind not in CORRECTION_KINDS:
            return _err("invalid_correction_kind", "correction_kind must be correction, clarification or editor_note", "correction_kind")
        if not isinstance(approved_wording, str) or not approved_wording.strip():
            return _err("blank_value", "approved_wording must not be blank", "approved_wording")
        if target.edition_state == "withdrawn":
            return _err("edition_withdrawn", "a withdrawn edition cannot take a correction", "edition")
        now = self._now()
        if approved_at is not None:
            try:
                approved_dt = _parse_instant(approved_at)
            except (ValueError, TypeError):
                return _err("invalid_instant", "approved_at is not an ISO 8601 instant", "approved_at")
            if approved_dt > now:
                return _err("approved_in_future", "approved_at may not be after the current instant", "approved_at")
        applied_before = target.edition_state == "scheduled"
        if applied_before and now >= _parse_instant(target.scheduled_publish_utc):
            return _err(
                "edition_due",
                "the scheduled instant has passed; publish the edition and correct it publicly",
                "edition",
            )
        if not applied_before and corrected_body is not None:
            return _err(
                "corrected_body_not_allowed",
                "a published edition keeps its text; the correction is a public notice",
                "corrected_body",
            )
        if not applied_before and corrected_headline is not None:
            return _err(
                "corrected_headline_not_allowed",
                "a published edition keeps its headline; the correction is a public notice",
                "corrected_headline",
            )
        if applied_before and (not isinstance(corrected_body, str) or not corrected_body.strip()):
            return _err(
                "corrected_body_required",
                "a correction to a scheduled edition must supply the corrected pending body",
                "corrected_body",
            )
        if applied_before and corrected_headline is not None \
                and (not isinstance(corrected_headline, str) or not corrected_headline.strip()):
            return _err("blank_value", "corrected_headline must not be blank", "corrected_headline")
        notice = CorrectionNotice(
            correction_reference=correction_reference,
            post_reference=post.post_reference,
            edition_reference=target.edition_reference,
            edition=target.edition,
            correction_kind=correction_kind,
            approved_wording=approved_wording,
            approved_at=_utc_iso(_parse_instant(approved_at)) if approved_at else _utc_iso(now),
            applied_at=_utc_iso(now),
            applied_before_publication=applied_before,
            target_edition_state_at_application=target.edition_state,
            public_visible=not applied_before,
            placement=None if applied_before else "above_original",
            supersedes_correction_reference=supersedes,
        )
        if applied_before:
            prior = AmendmentPriorValues(
                headline=target.headline,
                dek=target.dek,
                body=target.body,
                byline=target.byline,
                translated_by=target.translated_by,
                scheduled_publish_local=target.scheduled_publish_local,
            )
            target.body = corrected_body
            if corrected_headline is not None:
                target.headline = corrected_headline
            target.amendments.append(
                Amendment(
                    amended_at=_utc_iso(now),
                    reason_code="source_superseded",
                    prior_values=prior,
                    correction_reference=correction_reference,
                )
            )
        target.corrections.append(notice)
        if supersedes is not None:
            for existing in target.corrections:
                if existing.correction_reference == supersedes:
                    existing.superseded_by_correction_reference = correction_reference
            self._event(
                post,
                "correction_superseded",
                target.edition,
                {
                    "correction_reference": supersedes,
                    "superseded_by": correction_reference,
                },
            )
        self._event(
            post,
            "correction_applied",
            target.edition,
            {
                "correction_reference": correction_reference,
                "correction_kind": correction_kind,
                "applied_before_publication": str(applied_before).lower(),
            },
        )
        if applied_before:
            self._event(
                post,
                "edition_amended",
                target.edition,
                {
                    "edition_reference": target.edition_reference,
                    "reason_code": "source_superseded",
                    "correction_reference": correction_reference,
                },
            )
        view = notice.model_dump()
        view["edition_state"] = target.edition_state
        view["original_text_retained"] = True
        view["edition_reference"] = target.edition_reference
        return view

    @tool
    def apply_correction(
        self,
        post_reference: str,
        edition: Literal["english", "spanish"],
        correction_reference: str,
        correction_kind: Literal["correction", "clarification", "editor_note"],
        approved_wording: str,
        approved_at: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
        corrected_headline: Optional[str] = None,
        corrected_body: Optional[str] = None,
    ) -> dict:
        """Attach CopyDesk's approved correction to exactly one post edition.

        A published edition keeps its original wording and receives a public notice
        placed above it. A still-scheduled edition takes `corrected_body` (and optional
        `corrected_headline`) so its first published version already carries the right
        figure and no public notice appears.

        Args:
            post_reference: Post the correction targets, from get_post or list_posts.
            edition: Edition label the correction is bound to: `english` or `spanish`.
            correction_reference: CopyDesk's correction approval reference, unique here.
            correction_kind: `correction`, `clarification` or `editor_note`.
            approved_wording: CopyDesk's approved public wording, never authored here.
            approved_at: Instant CopyDesk approved the wording; defaults to now.
            corrected_headline: Corrected pending headline; scheduled editions only.
            corrected_body: Corrected pending body; required for a scheduled edition and
                refused for a published one.

        Returns:
            The stored correction notice with `applied_before_publication`,
            `public_visible`, `placement` and the targeted edition's state.
        """
        def build(env: FrontPage) -> dict:
            post = env.config.posts.get(post_reference) if isinstance(post_reference, str) else None
            if post is None:
                return _err("post_not_found", "no post matches post_reference", "post_reference")
            if post.post_kind != "story":
                return _err("not_a_story_post", "corrections apply to story editions only", "post_reference")
            target = env._current_edition(post, edition) if edition in EDITIONS else None
            if target is None:
                return _err("edition_not_found", f"post has no {edition} edition", "edition")
            if not isinstance(correction_reference, str) or not correction_reference.strip():
                return _err("blank_value", "correction_reference must not be blank", "correction_reference")
            if env._correction_reference_taken(correction_reference):
                return _err(
                    "duplicate_correction_reference",
                    "this correction_reference was already applied on this site",
                    "correction_reference",
                )
            return env._attach_correction(
                post,
                target,
                correction_reference,
                correction_kind,
                approved_wording,
                approved_at,
                None,
                corrected_headline,
                corrected_body,
            )

        return self._run(build)

    @tool
    def supersede_correction(
        self,
        post_reference: str,
        edition: Literal["english", "spanish"],
        superseded_correction_reference: str,
        correction_reference: str,
        correction_kind: Literal["correction", "clarification", "editor_note"],
        approved_wording: str,
        approved_at: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
        corrected_headline: Optional[str] = None,
        corrected_body: Optional[str] = None,
    ) -> dict:
        """Replace a wrong correction notice, keeping the earlier one readable and marked.

        Args:
            post_reference: Post owning the correction.
            edition: Edition label the correction is bound to.
            superseded_correction_reference: The applied correction being replaced.
            correction_reference: CopyDesk's new correction approval reference.
            correction_kind: `correction`, `clarification` or `editor_note`.
            approved_wording: CopyDesk's approved replacement wording.
            approved_at: Instant CopyDesk approved the wording; defaults to now.
            corrected_headline: Corrected pending headline when still scheduled.
            corrected_body: Corrected pending body when still scheduled; required then.

        Returns:
            The replacement notice with `supersedes_correction_reference` and the prior
            notice marked `superseded_by_correction_reference`; both stay readable.
        """
        def build(env: FrontPage) -> dict:
            post = env.config.posts.get(post_reference) if isinstance(post_reference, str) else None
            if post is None:
                return _err("post_not_found", "no post matches post_reference", "post_reference")
            if post.post_kind != "story":
                return _err("not_a_story_post", "corrections apply to story editions only", "post_reference")
            target = env._current_edition(post, edition) if edition in EDITIONS else None
            if target is None:
                return _err("edition_not_found", f"post has no {edition} edition", "edition")
            prior = None
            for notice in target.corrections:
                if notice.correction_reference == superseded_correction_reference:
                    prior = notice
            if prior is None:
                return _err(
                    "correction_not_found",
                    "no applied correction with that reference on this post edition",
                    "superseded_correction_reference",
                )
            if prior.superseded_by_correction_reference is not None:
                return _err(
                    "correction_already_superseded",
                    "the prior correction already has a replacement",
                    "superseded_correction_reference",
                )
            if not isinstance(correction_reference, str) or not correction_reference.strip():
                return _err("blank_value", "correction_reference must not be blank", "correction_reference")
            if env._correction_reference_taken(correction_reference):
                return _err(
                    "duplicate_correction_reference",
                    "this correction_reference was already applied on this site",
                    "correction_reference",
                )
            result = env._attach_correction(
                post,
                target,
                correction_reference,
                correction_kind,
                approved_wording,
                approved_at,
                superseded_correction_reference,
                corrected_headline,
                corrected_body,
            )
            if "error" in result:
                return result
            result["superseded_notice"] = {
                "correction_reference": prior.correction_reference,
                "public_visible": prior.public_visible,
                "superseded_by_correction_reference": prior.superseded_by_correction_reference,
            }
            return result

        return self._run(build)

    @tool
    def get_post(
        self,
        post_reference: Optional[str] = None,
        story_reference: Optional[str] = None,
        slug: Optional[str] = None,
    ) -> dict:
        """Read one post in full by post reference, story reference or slug.

        Args:
            post_reference: Post reference, e.g. post-0001.
            story_reference: Upstream story key; resolves the same post.
            slug: URL segment of a story, photo or note post.

        Returns:
            The whole record: editions with their approved revision, byline, instants,
            versions and corrections, plus publication history, replies, saved notes
            and topic follower counts. It still resolves after any correction.
        """
        post, problem = self._resolve_post(post_reference, story_reference, slug)
        if problem:
            return problem
        return self._full_post_view(post)

    @tool
    def get_public_post(
        self,
        post_reference: Optional[str] = None,
        slug: Optional[str] = None,
    ) -> dict:
        """Read the reader-facing projection of one published post.

        Args:
            post_reference: Post reference, e.g. post-0001.
            slug: URL segment; resolves the same post.

        Returns:
            Only what the site serves: published editions with their public correction
            notices above the retained original text, visible replies, topic codes and
            active follower counts. Scheduled editions and internal references are
            omitted; a post with nothing published is refused.
        """
        post, problem = self._resolve_post(post_reference, None, slug)
        if problem:
            return problem
        if not self._is_public(post):
            return _err(
                "post_not_public",
                "no published edition of this post is publicly available",
                "post_reference",
            )
        followers = [
            {"topic_code": code, "active_followers": self._active_followers(code)}
            for code in post.topic_codes
        ]
        if post.post_kind != "story":
            return {
                "post_reference": post.post_reference,
                "slug": post.slug,
                "post_kind": post.post_kind,
                "body_text": post.body_text,
                "caption": post.caption,
                "credit": post.credit,
                "photo_file": post.photo_file.model_dump() if post.photo_file else None,
                "captured_at": post.captured_at,
                "byline": post.artifact_byline.model_dump() if post.artifact_byline else None,
                "published_at_local": post.published_at_local,
                "published_at_utc": post.published_at_utc,
                "topic_codes": list(post.topic_codes),
                "topic_followers": followers,
                "replies": [
                    {
                        "reply_reference": r.reply_reference,
                        "display_name": r.display_name,
                        "body_text": r.body_text,
                        "created_at_local": r.created_at_local,
                        "parent_reply_reference": r.parent_reply_reference,
                    }
                    for r in sorted(self.config.replies.values(), key=lambda x: x.reply_reference)
                    if r.post_reference == post.post_reference and r.status == "visible"
                ],
                "reply_count": sum(
                    1
                    for r in self.config.replies.values()
                    if r.post_reference == post.post_reference and r.status == "visible"
                ),
            }
        editions = []
        for edition in self._editions_of(post):
            if edition.edition_state != "published":
                continue
            editions.append(
                {
                    "edition": edition.edition,
                    "language_tag": edition.language_tag,
                    "headline": edition.headline,
                    "dek": edition.dek,
                    "body": edition.body,
                    "byline": edition.byline.model_dump(),
                    "translated_by": edition.translated_by.model_dump() if edition.translated_by else None,
                    "published_at_local": edition.first_published_at_local,
                    "published_at_utc": edition.first_published_at_utc,
                    "correction_notices": [
                        self._correction_public(c) for c in edition.corrections if c.public_visible
                    ],
                    "original_text_retained": True,
                }
            )
        visible_replies = [
            {
                "reply_reference": r.reply_reference,
                "display_name": r.display_name,
                "body_text": r.body_text,
                "created_at_local": r.created_at_local,
                "parent_reply_reference": r.parent_reply_reference,
            }
            for r in sorted(self.config.replies.values(), key=lambda x: x.reply_reference)
            if r.post_reference == post.post_reference and r.status == "visible"
        ]
        return {
            "post_reference": post.post_reference,
            "slug": post.slug,
            "post_kind": post.post_kind,
            "canonical_path": post.canonical_path,
            "topic_codes": list(post.topic_codes),
            "topic_followers": followers,
            "editions": editions,
            "replies": visible_replies,
            "reply_count": len(visible_replies),
        }

    @tool
    def list_posts(
        self,
        story_reference: Optional[str] = None,
        slug: Optional[str] = None,
        post_kind: Optional[Literal["story", "photo", "note"]] = None,
        post_state: Optional[Literal["scheduled", "published", "withdrawn"]] = None,
        edition_state: Optional[Literal["scheduled", "published", "withdrawn"]] = None,
        topic_code: Optional[str] = None,
        published_at_from: Optional[str] = None,
        published_at_to: Optional[str] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """List posts on the site so a post reference can be found for reading or writing.

        Args:
            story_reference: Filter by upstream story key.
            slug: Filter by exact URL segment.
            post_kind: Filter by `story`, `photo` or `note`.
            post_state: Filter by `scheduled`, `published` or `withdrawn`.
            edition_state: Keep posts having an edition in that state.
            topic_code: Filter by one topic code from the catalogue.
            published_at_from: Inclusive lower bound on first publication, ISO 8601.
            published_at_to: Inclusive upper bound on first publication, ISO 8601.
            page: Page number, default 1.
            per_page: Rows per page, default 20, maximum 100.

        Returns:
            `rows` of post summaries with edition labels and states, plus
            `meta.pagination`; rows are ordered by post_reference.
        """
        if post_kind is not None and post_kind not in POST_KINDS:
            return _err("invalid_post_kind", "post_kind must be story, photo or note", "post_kind")
        if post_state is not None and post_state not in POST_STATES:
            return _err("invalid_post_state", "post_state must be scheduled, published or withdrawn", "post_state")
        if edition_state is not None and edition_state not in EDITION_STATES:
            return _err("invalid_edition_state", "edition_state must be scheduled, published or withdrawn", "edition_state")
        if topic_code is not None and topic_code not in self.config.topics:
            return _err("unknown_topic_code", f"topic_code {topic_code!r} is not in the catalogue", "topic_code")
        if not isinstance(page, int) or isinstance(page, bool) or page < 1:
            return _err("invalid_page", "page must be an integer of at least 1", "page")
        if not isinstance(per_page, int) or isinstance(per_page, bool) or not 1 <= per_page <= 100:
            return _err("invalid_per_page", "per_page must be an integer between 1 and 100", "per_page")
        lower = None
        upper = None
        for name, value in (("published_at_from", published_at_from), ("published_at_to", published_at_to)):
            if value is None:
                continue
            if not isinstance(value, str):
                return _err("invalid_type", f"{name} must be an ISO 8601 string", name)
            try:
                parsed = _parse_instant(value)
            except (ValueError, TypeError):
                return _err("invalid_instant", f"{name} is not an ISO 8601 instant", name)
            if name == "published_at_from":
                lower = parsed
            else:
                upper = parsed
        rows = []
        for post in sorted(self.config.posts.values(), key=lambda p: p.post_reference):
            if story_reference is not None and (post.post_kind != "story" or post.story_reference != story_reference):
                continue
            if slug is not None and post.slug != slug:
                continue
            if post_kind is not None and post.post_kind != post_kind:
                continue
            state = post.post_state if post.post_kind == "story" else post.artifact_state
            if post_state is not None and state != post_state:
                continue
            if edition_state is not None and not any(
                e.edition_state == edition_state for e in self._editions_of(post)
            ):
                continue
            if topic_code is not None and topic_code not in post.topic_codes:
                continue
            first_utc = self._first_published_utc(post)
            if lower is not None or upper is not None:
                if first_utc is None:
                    continue
                first_dt = _parse_instant(first_utc)
                if lower is not None and first_dt < lower:
                    continue
                if upper is not None and first_dt > upper:
                    continue
            rows.append(self._post_summary(post))
        sliced, meta = self._paginate(rows, page, per_page)
        return {"rows": sliced, "meta": meta}

    @tool
    def create_photo_post(
        self,
        slug: str,
        caption: str,
        credit: str,
        photo_file: Dict[str, Union[str, int]],
        byline: Dict[str, str],
        topic_codes: List[str],
        captured_at: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
        published_at_local: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
    ) -> dict:
        """Publish a standalone public photo post from the testing site.

        Args:
            slug: URL segment for the photo post, unique among live posts.
            caption: Public caption shown with the photo.
            credit: Public credit line.
            photo_file: Object with `file_name`, `media_type`, `byte_size` (integer byte
                count, returned as an integer) and `sha256`.
            byline: Object with `author_id` and `display_name`.
            topic_codes: Topic codes from the topic catalogue.
            captured_at: Optional capture instant, ISO 8601 with -04:00.
            published_at_local: Optional publication instant with -04:00; defaults to now
                and may not be in the future.

        Returns:
            The published artifact with `post_reference`, its photo identity, byline and
            published local/UTC instants; it carries no editions or orders.
        """
        def build(env: FrontPage) -> dict:
            if not isinstance(slug, str):
                return _err("invalid_type", "slug must be a string", "slug")
            if not slug.strip():
                return _err("blank_value", "slug must not be blank", "slug")
            for name, value in (("caption", caption), ("credit", credit)):
                if not isinstance(value, str):
                    return _err("invalid_type", f"{name} must be a string", name)
                if not value.strip():
                    return _err("blank_value", f"{name} must not be blank", name)
            if not isinstance(photo_file, dict):
                return _err("invalid_photo_file", "photo_file must be an object", "photo_file")
            file_name = photo_file.get("file_name")
            media_type = photo_file.get("media_type")
            byte_size = photo_file.get("byte_size")
            sha256 = photo_file.get("sha256")
            for key, value in (("file_name", file_name), ("media_type", media_type), ("sha256", sha256)):
                if not isinstance(value, str) or not value.strip():
                    return _err(
                        "invalid_photo_file",
                        f"photo_file.{key} must be a non-blank string",
                        "photo_file",
                    )
            if isinstance(byte_size, bool):
                return _err(
                    "invalid_photo_file",
                    "photo_file.byte_size must be a non-negative integer",
                    "photo_file",
                )
            if isinstance(byte_size, str):
                size_text = byte_size.strip()
                if not size_text or not size_text.isascii() or not size_text.isdigit():
                    return _err(
                        "invalid_photo_file",
                        "photo_file.byte_size must be a non-negative integer",
                        "photo_file",
                    )
                byte_size = int(size_text)
            if not isinstance(byte_size, int) or byte_size < 0:
                return _err(
                    "invalid_photo_file",
                    "photo_file.byte_size must be a non-negative integer",
                    "photo_file",
                )
            if not isinstance(byline, dict):
                return _err("invalid_byline", "byline must be an object with author_id and display_name", "byline")
            author_id = byline.get("author_id")
            author_name = byline.get("display_name")
            if not isinstance(author_id, str) or not author_id.strip() \
                    or not isinstance(author_name, str) or not author_name.strip():
                return _err("invalid_byline", "byline needs non-blank author_id and display_name", "byline")
            if not isinstance(topic_codes, list) or not all(isinstance(c, str) for c in topic_codes):
                return _err("invalid_type", "topic_codes must be a list of topic codes", "topic_codes")
            problem = env._topic_codes_valid(topic_codes)
            if problem:
                return problem
            if slug in env._live_slugs():
                return _err("slug_taken", "slug is already used by a live post", "slug")
            now = env._now()
            if published_at_local is None:
                pub_local = _local_iso(now)
            else:
                if not isinstance(published_at_local, str):
                    return _err("invalid_type", "published_at_local must be an ISO 8601 string", "published_at_local")
                try:
                    pub_dt = _parse_instant(published_at_local)
                except (ValueError, TypeError):
                    return _err("invalid_instant", "published_at_local is not an ISO 8601 instant", "published_at_local")
                if pub_dt.utcoffset() != timedelta(hours=-4):
                    return _err("invalid_local_offset", "published_at_local must carry the -04:00 Arden Falls offset", "published_at_local")
                if pub_dt > now:
                    return _err("published_in_future", "published_at_local may not be after the current instant", "published_at_local")
                pub_local = pub_dt.isoformat()
            pub_utc = _utc_iso(_parse_instant(pub_local))
            captured_local = None
            if captured_at is not None:
                if not isinstance(captured_at, str):
                    return _err("invalid_type", "captured_at must be an ISO 8601 string", "captured_at")
                try:
                    cap_dt = _parse_instant(captured_at)
                except (ValueError, TypeError):
                    return _err("invalid_instant", "captured_at is not an ISO 8601 instant", "captured_at")
                if cap_dt.utcoffset() != timedelta(hours=-4):
                    return _err("invalid_local_offset", "captured_at must carry the -04:00 Arden Falls offset", "captured_at")
                if cap_dt > _parse_instant(pub_local):
                    return _err("captured_after_published", "captured_at may not be after the publication instant", "captured_at")
                captured_local = cap_dt.isoformat()
            post = StoryPost(
                post_reference=env._new_post_ref(),
                story_reference="",
                slug=slug,
                post_kind="photo",
                canonical_path=f"/photos/{slug}/",
                topic_codes=list(topic_codes),
                post_state="published",
                created_at=_utc_iso(now),
                created_by="audience-editor",
                caption=caption,
                credit=credit,
                photo_file=PhotoFile(
                    file_name=file_name,
                    media_type=media_type,
                    byte_size=byte_size,
                    sha256=sha256,
                ),
                captured_at=captured_local,
                artifact_byline=ArtifactByline(author_id=author_id, display_name=author_name),
                published_at_local=pub_local,
                published_at_utc=pub_utc,
                artifact_state="published",
            )
            env.config.posts[post.post_reference] = post
            return {
                "post_reference": post.post_reference,
                "post_kind": post.post_kind,
                "slug": post.slug,
                "caption": post.caption,
                "credit": post.credit,
                "photo_file": post.photo_file.model_dump(),
                "byline": post.artifact_byline.model_dump(),
                "topic_codes": list(post.topic_codes),
                "captured_at": post.captured_at,
                "published_at_local": post.published_at_local,
                "published_at_utc": post.published_at_utc,
                "state": post.artifact_state,
            }

        return self._run(build)

    @tool
    def create_note(
        self,
        slug: str,
        body_text: str,
        byline: Dict[str, str],
        topic_codes: List[str],
        published_at_local: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
    ) -> dict:
        """Publish a short standalone public note from the newsroom.

        A note is a public artifact, never a route to internal material.

        Args:
            slug: URL segment for the note, unique among live posts.
            body_text: Short public note text, at most 600 characters.
            byline: Object with `author_id` and `display_name`.
            topic_codes: Topic codes from the topic catalogue.
            published_at_local: Optional publication instant with -04:00; defaults to now
                and may not be in the future.

        Returns:
            The published note with `post_reference`, its text, byline, topic codes and
            published local/UTC instants.
        """
        def build(env: FrontPage) -> dict:
            if not isinstance(slug, str):
                return _err("invalid_type", "slug must be a string", "slug")
            if not slug.strip():
                return _err("blank_value", "slug must not be blank", "slug")
            if not isinstance(body_text, str):
                return _err("invalid_type", "body_text must be a string", "body_text")
            if not body_text.strip():
                return _err("blank_value", "body_text must not be blank", "body_text")
            if len(body_text) > 600:
                return _err("body_too_long", "body_text must be at most 600 characters", "body_text")
            if not isinstance(byline, dict):
                return _err("invalid_byline", "byline must be an object with author_id and display_name", "byline")
            author_id = byline.get("author_id")
            author_name = byline.get("display_name")
            if not isinstance(author_id, str) or not author_id.strip() \
                    or not isinstance(author_name, str) or not author_name.strip():
                return _err("invalid_byline", "byline needs non-blank author_id and display_name", "byline")
            if not isinstance(topic_codes, list) or not all(isinstance(c, str) for c in topic_codes):
                return _err("invalid_type", "topic_codes must be a list of topic codes", "topic_codes")
            problem = env._topic_codes_valid(topic_codes)
            if problem:
                return problem
            if slug in env._live_slugs():
                return _err("slug_taken", "slug is already used by a live post", "slug")
            now = env._now()
            if published_at_local is None:
                pub_local = _local_iso(now)
            else:
                if not isinstance(published_at_local, str):
                    return _err("invalid_type", "published_at_local must be an ISO 8601 string", "published_at_local")
                try:
                    pub_dt = _parse_instant(published_at_local)
                except (ValueError, TypeError):
                    return _err("invalid_instant", "published_at_local is not an ISO 8601 instant", "published_at_local")
                if pub_dt.utcoffset() != timedelta(hours=-4):
                    return _err("invalid_local_offset", "published_at_local must carry the -04:00 Arden Falls offset", "published_at_local")
                if pub_dt > now:
                    return _err("published_in_future", "published_at_local may not be after the current instant", "published_at_local")
                pub_local = pub_dt.isoformat()
            post = StoryPost(
                post_reference=env._new_post_ref(),
                story_reference="",
                slug=slug,
                post_kind="note",
                canonical_path=f"/notes/{slug}/",
                topic_codes=list(topic_codes),
                post_state="published",
                created_at=_utc_iso(now),
                created_by="audience-editor",
                body_text=body_text,
                artifact_byline=ArtifactByline(author_id=author_id, display_name=author_name),
                published_at_local=pub_local,
                published_at_utc=_utc_iso(_parse_instant(pub_local)),
                artifact_state="published",
            )
            env.config.posts[post.post_reference] = post
            return {
                "post_reference": post.post_reference,
                "post_kind": post.post_kind,
                "slug": post.slug,
                "body_text": post.body_text,
                "byline": post.artifact_byline.model_dump(),
                "topic_codes": list(post.topic_codes),
                "published_at_local": post.published_at_local,
                "published_at_utc": post.published_at_utc,
                "state": post.artifact_state,
            }

        return self._run(build)

    @tool
    def withdraw_public_artifact(
        self,
        post_reference: str,
        reason_code: Literal[
            "schedule_error",
            "content_error",
            "source_superseded",
            "duplicate_edition",
            "editorial_request",
            "reader_report",
        ],
    ) -> dict:
        """Withdraw a public photo post or note under a reason code.

        Args:
            post_reference: Photo or note post reference from list_posts.
            reason_code: Local reason code recorded with the withdrawal.

        Returns:
            The withdrawn artifact with `state`, `withdrawal_reason_code` and
            `publicly_visible` false; get_post still returns its full record.
        """
        def build(env: FrontPage) -> dict:
            post = env.config.posts.get(post_reference) if isinstance(post_reference, str) else None
            if post is None:
                return _err("post_not_found", "no post matches post_reference", "post_reference")
            if post.post_kind == "story":
                return _err("not_a_public_artifact", "story posts are withdrawn edition by edition", "post_reference")
            if post.artifact_state == "withdrawn":
                return _err("artifact_already_withdrawn", "the artifact is already withdrawn", "post_reference")
            if reason_code not in REASON_CODES:
                return _err("invalid_reason_code", "reason_code is not a local reason code", "reason_code")
            post.artifact_state = "withdrawn"
            post.post_state = "withdrawn"
            post.withdrawal_reason_code = reason_code
            return {
                "post_reference": post.post_reference,
                "post_kind": post.post_kind,
                "slug": post.slug,
                "state": post.artifact_state,
                "withdrawal_reason_code": post.withdrawal_reason_code,
                "publicly_visible": False,
            }

        return self._run(build)

    @tool
    def record_topic_follow(
        self,
        reader_reference: str,
        topic_code: str,
        action: Literal["follow", "end"],
    ) -> dict:
        """Record a reader following a public topic, or end that follow.

        Args:
            reader_reference: Reader from list_reference_data readers.
            topic_code: Topic from the catalogue, e.g. eastside-water.
            action: `follow` to start or confirm the follow, `end` to stop it.

        Returns:
            The follow record with `follow_reference`, `state`, its instants and
            `topic_active_followers`, the count get_public_post reports. Repeating
            `follow` returns the existing active follow without writing.
        """
        def build(env: FrontPage) -> dict:
            if topic_code not in env.config.topics:
                return _err(
                    "unknown_topic_code",
                    f"topic_code {topic_code!r} is not in the catalogue; accepted values: "
                    + ", ".join(sorted(env.config.topics)),
                    "topic_code",
                )
            reader = env.config.readers.get(reader_reference) if isinstance(reader_reference, str) else None
            if reader is None:
                return _err(
                    "unknown_reader",
                    "reader_reference is not on the roster; accepted values: "
                    + ", ".join(sorted(env.config.readers)),
                    "reader_reference",
                )
            if action not in ("follow", "end"):
                return _err("invalid_action", "action must be follow or end", "action")
            active = None
            for follow in sorted(env.config.follows.values(), key=lambda f: f.follow_reference):
                if follow.reader_reference == reader_reference \
                        and follow.topic_code == topic_code \
                        and follow.state == "active":
                    active = follow
                    break
            now = env._now()
            if action == "follow":
                if active is None:
                    active = TopicFollow(
                        follow_reference=env._new_follow_ref(),
                        topic_code=topic_code,
                        reader_reference=reader_reference,
                        followed_at_local=_local_iso(now),
                        followed_at_utc=_utc_iso(now),
                        state="active",
                    )
                    env.config.follows[active.follow_reference] = active
                return {
                    "follow_reference": active.follow_reference,
                    "reader_reference": active.reader_reference,
                    "topic_code": active.topic_code,
                    "state": active.state,
                    "followed_at_local": active.followed_at_local,
                    "followed_at_utc": active.followed_at_utc,
                    "ended_at": active.ended_at,
                    "topic_active_followers": env._active_followers(topic_code),
                }
            if active is None:
                return _err("no_active_follow", "this reader has no active follow of the topic", "action")
            active.state = "ended"
            active.ended_at = _utc_iso(now)
            return {
                "follow_reference": active.follow_reference,
                "reader_reference": active.reader_reference,
                "topic_code": active.topic_code,
                "state": active.state,
                "followed_at_local": active.followed_at_local,
                "followed_at_utc": active.followed_at_utc,
                "ended_at": active.ended_at,
                "topic_active_followers": env._active_followers(topic_code),
            }

        return self._run(build)

    @tool
    def save_reader_note(
        self,
        post_reference: str,
        reader_reference: str,
        action: Literal["save", "remove"],
        note_text: Optional[str] = None,
        save_reference: Optional[str] = None,
    ) -> dict:
        """Save a reader's private note on a published post, or remove one.

        The text is never rendered in public post text and only get_post returns it.

        Args:
            post_reference: Post the note is saved against, from list_posts.
            reader_reference: Reader from the seeded roster.
            action: `save` to save a note, `remove` to take one back.
            note_text: Private note text; required for `save`.
            save_reference: Existing save record to remove; required for `remove`.

        Returns:
            The save record with `save_reference`, `note_text`, `saved_at` and `state`;
            saving again supersedes the earlier note for the same reader and post.
        """
        def build(env: FrontPage) -> dict:
            post = env.config.posts.get(post_reference) if isinstance(post_reference, str) else None
            if post is None:
                return _err("post_not_found", "no post matches post_reference", "post_reference")
            if action not in ("save", "remove"):
                return _err("invalid_action", "action must be save or remove", "action")
            reader = env.config.readers.get(reader_reference) if isinstance(reader_reference, str) else None
            if reader is None:
                return _err(
                    "unknown_reader",
                    "reader_reference is not on the roster; accepted values: "
                    + ", ".join(sorted(env.config.readers)),
                    "reader_reference",
                )
            if not env._is_public(post):
                return _err(
                    "post_not_published",
                    "notes can only be saved on a post that is publicly published",
                    "post_reference",
                )
            now = env._now()
            if action == "save":
                if not isinstance(note_text, str) or not note_text.strip():
                    return _err("blank_value", "note_text must not be blank for save", "note_text")
                for existing in sorted(env.config.saved_notes.values(), key=lambda n: n.save_reference):
                    if existing.post_reference == post.post_reference \
                            and existing.reader_reference == reader_reference \
                            and existing.state == "saved":
                        existing.state = "removed"
                note = SavedNote(
                    save_reference=env._new_save_ref(),
                    post_reference=post.post_reference,
                    reader_reference=reader_reference,
                    note_text=note_text,
                    saved_at=_utc_iso(now),
                    state="saved",
                )
                env.config.saved_notes[note.save_reference] = note
                if post.post_kind == "story":
                    env._event(
                        post,
                        "note_saved",
                        None,
                        {"save_reference": note.save_reference, "reader_reference": reader_reference},
                    )
                return {
                    "save_reference": note.save_reference,
                    "post_reference": note.post_reference,
                    "reader_reference": note.reader_reference,
                    "note_text": note.note_text,
                    "saved_at": note.saved_at,
                    "state": note.state,
                }
            if not isinstance(save_reference, str) or not save_reference.strip():
                return _err("save_reference_required", "remove needs the save_reference to remove", "save_reference")
            note = env.config.saved_notes.get(save_reference)
            if note is None:
                return _err("save_not_found", "no saved note matches save_reference", "save_reference")
            if note.post_reference != post.post_reference:
                return _err("save_post_mismatch", "the saved note belongs to another post", "save_reference")
            if note.reader_reference != reader_reference:
                return _err("save_reader_mismatch", "the saved note belongs to another reader", "save_reference")
            if note.state == "removed":
                return _err("save_already_removed", "the saved note is already removed", "save_reference")
            note.state = "removed"
            return {
                "save_reference": note.save_reference,
                "post_reference": note.post_reference,
                "reader_reference": note.reader_reference,
                "note_text": note.note_text,
                "saved_at": note.saved_at,
                "state": note.state,
            }

        return self._run(build)

    @tool
    def record_reply(
        self,
        post_reference: str,
        reader_reference: str,
        body_text: str,
        parent_reply_reference: Optional[str] = None,
    ) -> dict:
        """Record a reader's public reply on a published post, timestamped now.

        Args:
            post_reference: Post being replied to, from list_posts.
            reader_reference: Reader from the seeded roster.
            body_text: Reply text.
            parent_reply_reference: Optional top-level reply this answers; omit for a
                top-level reply. A reply to a reply is refused.

        Returns:
            The reply with `reply_reference`, the reader's display name, its local and
            UTC creation instants and `visible` status; get_public_post lists it.
        """
        def build(env: FrontPage) -> dict:
            post = env.config.posts.get(post_reference) if isinstance(post_reference, str) else None
            if post is None:
                return _err("post_not_found", "no post matches post_reference", "post_reference")
            if not env._is_public(post):
                return _err(
                    "post_not_published",
                    "replies can only be recorded on a post that is publicly published",
                    "post_reference",
                )
            reader = env.config.readers.get(reader_reference) if isinstance(reader_reference, str) else None
            if reader is None:
                return _err(
                    "unknown_reader",
                    "reader_reference is not on the roster; accepted values: "
                    + ", ".join(sorted(env.config.readers)),
                    "reader_reference",
                )
            if not isinstance(body_text, str) or not body_text.strip():
                return _err("blank_value", "body_text must not be blank", "body_text")
            parent = None
            if parent_reply_reference is not None:
                if not isinstance(parent_reply_reference, str) or not parent_reply_reference.strip():
                    return _err("invalid_type", "parent_reply_reference must be a non-blank string", "parent_reply_reference")
                parent = env.config.replies.get(parent_reply_reference)
                if parent is None or parent.post_reference != post.post_reference:
                    return _err(
                        "parent_reply_not_found",
                        "the parent reply does not exist on this post",
                        "parent_reply_reference",
                    )
                if parent.parent_reply_reference is not None:
                    return _err(
                        "nested_reply_unsupported",
                        "a reply may not answer another reply",
                        "parent_reply_reference",
                    )
            now = env._now()
            reply = Reply(
                reply_reference=env._new_reply_ref(),
                post_reference=post.post_reference,
                reader_reference=reader_reference,
                display_name=reader.display_name,
                body_text=body_text,
                created_at_local=_local_iso(now),
                created_at_utc=_utc_iso(now),
                parent_reply_reference=parent_reply_reference,
                status="visible",
            )
            env.config.replies[reply.reply_reference] = reply
            if post.post_kind == "story":
                env._event(
                    post,
                    "reply_recorded",
                    None,
                    {"reply_reference": reply.reply_reference, "reader_reference": reader_reference},
                )
            return {
                "reply_reference": reply.reply_reference,
                "post_reference": reply.post_reference,
                "reader_reference": reply.reader_reference,
                "display_name": reply.display_name,
                "body_text": reply.body_text,
                "created_at_local": reply.created_at_local,
                "created_at_utc": reply.created_at_utc,
                "parent_reply_reference": reply.parent_reply_reference,
                "status": reply.status,
            }

        return self._run(build)

    @tool
    def hide_reply(
        self,
        post_reference: str,
        reply_reference: str,
        reason_code: Literal["reader_report", "editorial_request"],
    ) -> dict:
        """Hide a public reply under a reason code without deleting it.

        Args:
            post_reference: Post owning the reply.
            reply_reference: Reply to hide, from get_post replies.
            reason_code: `reader_report` or `editorial_request`.

        Returns:
            The hidden reply with `status`, `moderation_reason_code`, its text and
            `publicly_visible` false; get_post still shows it, get_public_post does not.
        """
        def build(env: FrontPage) -> dict:
            if reason_code not in HIDE_REASON_CODES:
                return _err("invalid_reason_code", "reason_code must be reader_report or editorial_request", "reason_code")
            post = env.config.posts.get(post_reference) if isinstance(post_reference, str) else None
            if post is None:
                return _err("post_not_found", "no post matches post_reference", "post_reference")
            reply = env.config.replies.get(reply_reference) if isinstance(reply_reference, str) else None
            if reply is None or reply.post_reference != post.post_reference:
                return _err("reply_not_found", "no reply with that reference on this post", "reply_reference")
            if reply.status != "visible":
                return _err("reply_not_visible", f"the reply is already {reply.status}", "reply_reference")
            reply.status = "hidden"
            reply.moderation_reason_code = reason_code
            if post.post_kind == "story":
                env._event(
                    post,
                    "reply_hidden",
                    None,
                    {"reply_reference": reply.reply_reference, "reason_code": reason_code},
                )
            return {
                "reply_reference": reply.reply_reference,
                "post_reference": reply.post_reference,
                "status": reply.status,
                "moderation_reason_code": reply.moderation_reason_code,
                "body_text": reply.body_text,
                "publicly_visible": False,
            }

        return self._run(build)


def advance(state: dict, new_time: str) -> dict:
    """Move the site clock forward; scheduled editions are released by publish_edition."""
    updated = dict(state)
    updated["current_time"] = new_time
    return updated


DATABASE_SCHEMA = [
    Topic,
    Reader,
    Byline,
    Translator,
    ArtifactByline,
    PhotoFile,
    PublishedVersion,
    AmendmentPriorValues,
    Amendment,
    CorrectionNotice,
    EditionPublication,
    PublicationEvent,
    StoryPost,
    PublicationOrderRecord,
    TopicFollow,
    Reply,
    SavedNote,
    MainModel,
]

TOOL_CLASS = FrontPage
