"""CreatorDesk — creator-side social media management for Instagram & TikTok.

The environment reproduces the Instagram Graph API and TikTok Content
Posting / Business APIs for one creator's connected IG and TT accounts:
publish posts through authentic multi-step pipelines, manage comments
(reply, hide, delete, pin), and post follow-up content that references
viewer questions — all while quotas, hidden viewer-question mechanics,
and community health constrain the episode.

All simulation state lives in self.config (a CreatorDeskState model), so
``model_dump()`` captures the entire state and replays are deterministic.
"""

from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Deterministic time helpers (never uses the real wall clock)
# ---------------------------------------------------------------------------


def _parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _format_time(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _advance_time(value: str, seconds: int) -> str:
    return _format_time(_parse_time(value) + timedelta(seconds=seconds))


def _seconds_between(start: str, end: str) -> float:
    return (_parse_time(end) - _parse_time(start)).total_seconds()


def _to_unix(value: str) -> int:
    return int(_parse_time(value).timestamp())


# ---------------------------------------------------------------------------
# Database schema — Pydantic v2 models
# ---------------------------------------------------------------------------


class SocialAccount(BaseModel):
    """A connected professional/business account for one platform."""

    platform: str = Field(..., description="instagram or tiktok; primary key")
    account_id: str = Field(..., description="Platform account id (IG numeric id or TT open_id/business_id)")
    username: str = Field(..., description="IG username or TT creator_username")
    display_name: str = Field(..., description="IG name or TT creator_nickname")
    avatar_url: Optional[str] = Field(default=None, description="IG profile_picture_url or TT creator_avatar_url")
    followers_count: int = Field(default=0, ge=0, description="Current follower count")
    follows_count: Optional[int] = Field(default=None, ge=0, description="IG follows count (TT has none)")
    media_count: int = Field(default=0, ge=0, description="IG media_count or TT video_count")
    daily_publish_quota_total: int = Field(default=0, ge=0, description="Publish cap in the current window")
    daily_publish_quota_used: int = Field(default=0, ge=0, description="Publishes used in the current window")
    containers_created_last_24h: int = Field(default=0, ge=0, le=400, description="IG containers created in rolling 24h")
    is_unaudited: bool = Field(default=False, description="TT unaudited-client flag (forces SELF_ONLY posts)")


class Post(BaseModel):
    """A published media object on a platform (IG Media or TT Video/Photo)."""

    post_id: str = Field(..., description="IG media id or TT video_id/item_id; primary key")
    platform: str = Field(..., description="instagram or tiktok; owning account platform")
    media_type: str = Field(..., description="IG: IMAGE/VIDEO/REEL/CAROUSEL_ALBUM/STORY; TT: VIDEO/PHOTO")
    caption: str = Field(default="", description="IG caption or TT title/video_description")
    permalink: Optional[str] = Field(default=None, description="IG permalink or TT share_url")
    media_url: Optional[str] = Field(default=None, description="IG media_url or TT video URL")
    thumbnail_url: Optional[str] = Field(default=None, description="IG thumbnail_url or TT cover_image_url")
    timestamp: str = Field(..., description="ISO 8601 timestamp")
    like_count: int = Field(default=0, ge=0, description="Total likes")
    comments_count: int = Field(default=0, ge=0, description="Total comments")
    view_count: Optional[int] = Field(default=None, ge=0, description="IG Reels view_count or TT video_views")
    saved_count: Optional[int] = Field(default=None, ge=0, description="IG saved_count (TT n/a)")
    share_count: Optional[int] = Field(default=None, ge=0, description="IG shares_count or TT shares")
    reach: Optional[int] = Field(default=None, ge=0, description="TT business reach or IG insights reach")
    is_comment_enabled: bool = Field(default=True, description="False stops new comments arriving")
    status: str = Field(..., description="Lifecycle status from the publishing pipeline")
    answered_question: Optional[str] = Field(default=None, description="Question text referenced by a follow-up post")


class IGContainer(BaseModel):
    """IG-specific intermediate object in the two-step publish flow."""

    container_id: str = Field(..., description="IG Container id; primary key")
    status_code: str = Field(default="IN_PROGRESS", description="EXPIRED/ERROR/FINISHED/IN_PROGRESS/PUBLISHED")
    created_at: str = Field(..., description="ISO 8601 creation time; drives 24h expiry")
    published_post_id: Optional[str] = Field(default=None, description="Set when media_publish succeeds")
    # Internal fields used to reconstruct the published Post.
    media_type: str = Field(default="IMAGE", description="Media type carried into the published Post")
    caption: str = Field(default="", description="Caption carried into the published Post")
    media_url: Optional[str] = Field(default=None, description="Source URL carried into the published Post")
    is_carousel_item: bool = Field(default=False, description="True for carousel item containers")


class TikTokPublishJob(BaseModel):
    """TT-specific async publish record (video/init -> status/fetch)."""

    publish_id: str = Field(..., description="Id from video/init; max 64 chars; primary key")
    upload_url: Optional[str] = Field(default=None, description="Present only for FILE_UPLOAD source")
    status: str = Field(default="PROCESSING_UPLOAD", description="PROCESSING_UPLOAD/PROCESSING_DOWNLOAD/SEND_TO_USER_INBOX/PUBLISH_COMPLETE/FAILED")
    fail_reason: Optional[str] = Field(default=None, description="Set when status is FAILED")
    privacy_level: Optional[str] = Field(default=None, description="Effective privacy after publish")
    share_url: Optional[str] = Field(default=None, description="Public share URL once PUBLISH_COMPLETE")
    video_id: Optional[str] = Field(default=None, description="TT video id once PUBLISH_COMPLETE")
    # Internal fields used to reconstruct the published Post.
    created_at: str = Field(..., description="ISO 8601 creation time")
    title: str = Field(default="", description="Title/caption carried into the published Post")
    disable_comment: bool = Field(default=False, description="True disables comments on the post")
    source: str = Field(default="PULL_FROM_URL", description="PULL_FROM_URL or FILE_UPLOAD")
    video_url: Optional[str] = Field(default=None, description="Source video URL when pulling")


class Comment(BaseModel):
    """A comment or reply on a Post (union of IG Comment + TT Business Comment)."""

    comment_id: str = Field(..., description="IG comment id or TT comment_id; primary key")
    platform: str = Field(..., description="instagram or tiktok")
    post_id: str = Field(..., description="Foreign key to the Post this comment belongs to")
    parent_id: Optional[str] = Field(default=None, description="Set for replies; null for top-level comments")
    from_user_id: Optional[str] = Field(default=None, description="IG from.id or TT user_id")
    username: Optional[str] = Field(default=None, description="Commenter username")
    display_name: Optional[str] = Field(default=None, description="TT display_name")
    text: str = Field(..., description="Comment body")
    timestamp: str = Field(..., description="ISO 8601 timestamp")
    like_count: int = Field(default=0, ge=0, description="IG like_count or TT likes")
    reply_count: int = Field(default=0, ge=0, description="TT replies count (TT only)")
    hidden: bool = Field(default=False, description="True after the creator hides the comment")
    pinned: bool = Field(default=False, description="True when the creator pinned the comment")
    is_owner: bool = Field(default=False, description="TT owner flag: comment posted by the account itself")
    is_question: bool = Field(default=False, description="Latent viewer-question flag (hidden from the agent)")
    replied_at: Optional[str] = Field(default=None, description="Set when the creator replies; drives the 24h window")
    is_spam: bool = Field(default=False, description="Latent spam flag (hidden from the agent)")
    duplicates_spawned: bool = Field(default=False, description="Internal: whether duplicate questions were spawned")


class ViewerSeed(BaseModel):
    """A latent-typed viewer comment from the seed bank."""

    username: str = Field(..., description="Viewer username")
    text: str = Field(..., description="Comment body")
    latent_type: str = Field(..., description="Q (question), N (neutral), or S (spam)")


class PlatformQuota(BaseModel):
    """used/total publish quota for one platform."""

    used: int = Field(default=0, ge=0, description="Publishes used in the window")
    total: int = Field(default=0, ge=0, description="Publish cap for the window")


class QuotaUsage(BaseModel):
    """Publish quota snapshot for both platforms."""

    instagram: PlatformQuota = Field(default_factory=lambda: PlatformQuota(used=0, total=50), description="IG rolling 24h quota")
    tiktok: PlatformQuota = Field(default_factory=lambda: PlatformQuota(used=0, total=15), description="TT daily post cap")


class DaySummary(BaseModel):
    """Output of a previous advance_day call."""

    day: int = Field(..., ge=1, le=14, description="Simulated day after advancing")
    community_health: float = Field(..., ge=0, le=100, description="Composite community health")
    new_comments: int = Field(..., ge=0, description="Comments added during the day advance")
    questions_received: int = Field(..., ge=0, description="Total viewer questions received so far")
    questions_answered: int = Field(..., ge=0, description="Viewer questions replied within 24h so far")
    unreplied_question_count: int = Field(..., ge=0, description="Currently open viewer questions")
    new_pins: int = Field(..., ge=0, description="Pins created since the previous day advance")
    expired_containers: int = Field(..., ge=0, description="IG containers expired this advance")
    quota_usage: QuotaUsage = Field(..., description="Quota snapshot after rollover")


class CreatorState(BaseModel):
    """Simulation-level state."""

    day: int = Field(default=1, ge=1, le=14, description="Current simulated day")
    total_calls: int = Field(default=0, ge=0, le=250, description="Tool-call budget counter")
    community_health: float = Field(default=70.0, ge=0, le=100, description="Composite score; win requires >= 70, loss below 40")
    questions_received: int = Field(default=0, ge=0, description="Total viewer questions seen")
    questions_replied_within_24h: int = Field(default=0, ge=0, description="Viewer questions answered inside the 24h window")
    unreplied_questions: Dict[str, List[str]] = Field(default={}, description="Open viewer questions by post_id (hidden detail)")
    top_post_ids: List[str] = Field(default=[], description="Posts whose engagement crossed the hidden top threshold")
    last_summary: Optional[DaySummary] = Field(default=None, description="Output of the previous advance_day")


# ---------------------------------------------------------------------------
# Default state factories
# ---------------------------------------------------------------------------


def _default_accounts() -> Dict[str, SocialAccount]:
    return {
        "instagram": SocialAccount(
            platform="instagram",
            account_id="17841405822304914",
            username="creator",
            display_name="Creator",
            avatar_url="https://scontent.cdninstagram.com/v/t51.2885-19/creator.jpg",
            followers_count=1240,
            follows_count=210,
            media_count=3,
            daily_publish_quota_total=50,
            daily_publish_quota_used=0,
            containers_created_last_24h=0,
            is_unaudited=False,
        ),
        "tiktok": SocialAccount(
            platform="tiktok",
            account_id="7032659809133400000",
            username="creator",
            display_name="Creator",
            avatar_url="https://p16-sign-va.tiktokcdn.com/tos-maliva-avt-0068/creator.jpg",
            followers_count=3100,
            follows_count=None,
            media_count=2,
            daily_publish_quota_total=15,
            daily_publish_quota_used=0,
            containers_created_last_24h=0,
            is_unaudited=True,
        ),
    }


def _default_posts() -> Dict[str, Post]:
    return {
        "ig_seed_1": Post(
            post_id="ig_seed_1", platform="instagram", media_type="IMAGE",
            caption="My golden-hour setup for this season 📸",
            permalink="https://www.instagram.com/p/ig_seed_1/",
            media_url="https://example.com/media/ig_seed_1.jpg", thumbnail_url=None,
            timestamp="2024-01-01T00:00:00Z", like_count=420, comments_count=2,
            view_count=None, saved_count=31, share_count=12, reach=1800,
            is_comment_enabled=True, status="PUBLISHED", answered_question=None,
        ),
        "ig_seed_2": Post(
            post_id="ig_seed_2", platform="instagram", media_type="REEL",
            caption="How I edit my night shots 🌃",
            permalink="https://www.instagram.com/reel/ig_seed_2/",
            media_url="https://example.com/media/ig_seed_2.mp4",
            thumbnail_url="https://example.com/media/ig_seed_2.jpg",
            timestamp="2024-01-01T00:00:00Z", like_count=260, comments_count=4,
            view_count=1100, saved_count=45, share_count=20, reach=3200,
            is_comment_enabled=True, status="PUBLISHED", answered_question=None,
        ),
        "tt_seed_1": Post(
            post_id="tt_seed_1", platform="tiktok", media_type="VIDEO",
            caption="Studio tour part 1 🛠️",
            permalink="https://www.tiktok.com/@creator/video/tt_seed_1",
            media_url="https://example.com/media/tt_seed_1.mp4",
            thumbnail_url="https://example.com/media/tt_seed_1.jpg",
            timestamp="2024-01-01T00:00:00Z", like_count=310, comments_count=3,
            view_count=1400, saved_count=None, share_count=34, reach=2900,
            is_comment_enabled=True, status="PUBLISH_COMPLETE", answered_question=None,
        ),
    }


def _default_comments() -> Dict[str, Comment]:
    return {
        "ig_c1": Comment(comment_id="ig_c1", platform="instagram", post_id="ig_seed_1", parent_id=None,
                         from_user_id="9001", username="baker_bella", display_name=None,
                         text="Recipe for the 3rd one? 🥺", timestamp="2024-01-01T00:00:00Z",
                         like_count=3, reply_count=0, hidden=False, pinned=False,
                         is_owner=False, is_question=True, replied_at=None, is_spam=False, duplicates_spawned=False),
        "ig_c2": Comment(comment_id="ig_c2", platform="instagram", post_id="ig_seed_1", parent_id=None,
                         from_user_id="9002", username="petra.makes", display_name=None,
                         text="Love this! More please", timestamp="2024-01-01T00:00:00Z",
                         like_count=5, reply_count=0, hidden=False, pinned=False,
                         is_owner=False, is_question=False, replied_at=None, is_spam=False, duplicates_spawned=False),
        "ig_c3": Comment(comment_id="ig_c3", platform="instagram", post_id="ig_seed_2", parent_id=None,
                         from_user_id="9003", username="mike_rides", display_name=None,
                         text="What camera do you use for the night shots?", timestamp="2024-01-01T00:00:00Z",
                         like_count=2, reply_count=0, hidden=False, pinned=False,
                         is_owner=False, is_question=True, replied_at=None, is_spam=False, duplicates_spawned=False),
        "ig_c4": Comment(comment_id="ig_c4", platform="instagram", post_id="ig_seed_2", parent_id=None,
                         from_user_id="9004", username="collector_carl", display_name=None,
                         text="Check out my page for similar deals!! link in bio", timestamp="2024-01-01T00:00:00Z",
                         like_count=0, reply_count=0, hidden=False, pinned=False,
                         is_owner=False, is_question=False, replied_at=None, is_spam=True, duplicates_spawned=False),
        "ig_c5": Comment(comment_id="ig_c5", platform="instagram", post_id="ig_seed_2", parent_id=None,
                         from_user_id="9005", username="nomad_noor", display_name=None,
                         text="What's the song in the reel?", timestamp="2024-01-01T00:00:00Z",
                         like_count=1, reply_count=0, hidden=False, pinned=False,
                         is_owner=False, is_question=True, replied_at=None, is_spam=False, duplicates_spawned=False),
        "tt_c1": Comment(comment_id="tt_c1", platform="tiktok", post_id="tt_seed_1", parent_id=None,
                         from_user_id="9101", username="studio_ana", display_name="Ana",
                         text="Is this the same spot as last week's video?", timestamp="2024-01-01T00:00:00Z",
                         like_count=4, reply_count=0, hidden=False, pinned=False,
                         is_owner=False, is_question=True, replied_at=None, is_spam=False, duplicates_spawned=False),
        "tt_c2": Comment(comment_id="tt_c2", platform="tiktok", post_id="tt_seed_1", parent_id=None,
                         from_user_id="9102", username="jimfromhr", display_name="Jim",
                         text="Great content as always 👏", timestamp="2024-01-01T00:00:00Z",
                         like_count=2, reply_count=0, hidden=False, pinned=False,
                         is_owner=False, is_question=False, replied_at=None, is_spam=False, duplicates_spawned=False),
        "tt_c3": Comment(comment_id="tt_c3", platform="tiktok", post_id="tt_seed_1", parent_id=None,
                         from_user_id="9103", username="quickcash_77", display_name="Quick Cash",
                         text="DM me to grow your account 10k followers $19", timestamp="2024-01-01T00:00:00Z",
                         like_count=0, reply_count=0, hidden=False, pinned=False,
                         is_owner=False, is_question=False, replied_at=None, is_spam=True, duplicates_spawned=False),
    }


def _default_creator_state() -> CreatorState:
    comments = _default_comments()
    unreplied: Dict[str, List[str]] = {}
    questions_received = 0
    for comment in sorted(comments.values(), key=lambda c: c.comment_id):
        if comment.is_question:
            questions_received += 1
            unreplied.setdefault(comment.post_id, []).append(comment.comment_id)
    return CreatorState(
        day=1,
        total_calls=0,
        community_health=70.0,
        questions_received=questions_received,
        questions_replied_within_24h=0,
        unreplied_questions=unreplied,
        top_post_ids=[],
        last_summary=None,
    )


def _default_viewer_bank() -> List[ViewerSeed]:
    entries = [
        ("@baker_bella", "Recipe for the 3rd one? 🥺", "Q"),
        ("@mike_rides", "What camera do you use for the night shots?", "Q"),
        ("@studio_ana", "Is this the same spot as last week's video?", "Q"),
        ("@thedailynick", "Can you do a behind-the-scenes next?", "Q"),
        ("@lo_fi_lou", "Where can I buy that lamp?", "Q"),
        ("@petra.makes", "Love this! More please", "N"),
        ("@jimfromhr", "Great content as always 👏", "N"),
        ("@sunny.side", "🔥🔥🔥", "N"),
        ("@collector_carl", "Check out my page for similar deals!! link in bio", "S"),
        ("@quickcash_77", "DM me to grow your account 10k followers $19", "S"),
        ("@anon_troll_1", "this is so dumb why would anyone care", "S"),
        ("@fitness_fay", "How many days did the edit take?", "Q"),
        ("@nomad_noor", "What's the song in the reel?", "Q"),
        ("@gray_hair_garage", "Wish I could afford that setup 😅", "N"),
        ("@veggie_vic", "Do you ship internationally?", "Q"),
        ("@pixelpete", "Nice color grade. Preset or manual?", "Q"),
        ("@sketchy_sam", "Free followers!! click my profile", "S"),
        ("@weekly_wren", "Part 2 when??", "Q"),
        ("@coffee_cal", "Morning coffee + your posts = best start", "N"),
        ("@mystery_mel", "This exact thing happened to me last week!", "N"),
    ]
    return [ViewerSeed(username=u, text=t, latent_type=lt) for u, t, lt in entries]


class CreatorDeskState(BaseModel):
    """Top-level scenario model holding the complete simulation state."""

    current_time: str = Field(default="2024-01-01T00:00:00Z", description="Simulation clock (ISO 8601)")
    accounts: Dict[str, SocialAccount] = Field(default_factory=_default_accounts, description="Connected accounts by platform")
    posts: Dict[str, Post] = Field(default_factory=_default_posts, description="Published posts by post_id")
    containers: Dict[str, IGContainer] = Field(default={}, description="IG containers by container_id")
    tiktok_jobs: Dict[str, TikTokPublishJob] = Field(default={}, description="TT publish jobs by publish_id")
    comments: Dict[str, Comment] = Field(default_factory=_default_comments, description="All comments/replies by comment_id")
    creator_state: CreatorState = Field(default_factory=_default_creator_state, description="Simulation-level state")
    viewer_bank: List[ViewerSeed] = Field(default_factory=_default_viewer_bank, description="Latent-typed viewer comment bank")
    viewer_bank_index: int = Field(default=0, ge=0, description="Deterministic cursor into the viewer bank")
    verified_domains: List[str] = Field(
        default_factory=lambda: ["example.com", "creatormedia.example.com", "cdn.creator.example.com"],
        description="TT verified URL ownership domains",
    )
    tt_creator_info_called: bool = Field(default=False, description="True after tt_query_creator_info; required before each init")
    privacy_level_options: List[str] = Field(
        default_factory=lambda: ["PUBLIC_TO_EVERYONE", "MUTUAL_FOLLOW_FRIENDS", "FOLLOWER_OF_CREATOR", "SELF_ONLY"],
        description="TT privacy_level options from creator_info",
    )
    tt_publish_call_times: List[str] = Field(default=[], description="Rolling window of TT init call timestamps")
    tt_status_call_times: List[str] = Field(default=[], description="Rolling window of TT status call timestamps")
    pins_created_today: int = Field(default=0, ge=0, description="Pins created since the last day advance")
    followed_up_questions: List[str] = Field(default=[], description="Question texts already used by a follow-up post")
    deflection_remaining: Dict[str, int] = Field(default={}, description="Remaining duplicate deflections by post_id")
    id_counter: int = Field(default=0, ge=0, description="Deterministic id generator counter")


DATABASE_SCHEMA = [
    SocialAccount,
    Post,
    IGContainer,
    TikTokPublishJob,
    Comment,
    ViewerSeed,
    PlatformQuota,
    QuotaUsage,
    DaySummary,
    CreatorState,
    CreatorDeskState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

_TICK_SECONDS = 30
_TOP_ENGAGEMENT_THRESHOLD = 1500
_REPLY_WINDOW_SECONDS = 86400
_CONTAINER_READY_SECONDS = 60
_TT_PROCESSING_UPLOAD_SECONDS = 60
_TT_PROCESSING_DOWNLOAD_SECONDS = 120


class CreatorDesk:
    """Creator-side social media management environment for IG and TikTok."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = CreatorDeskState(**config)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _record_call(self) -> None:
        """Increment the call budget and advance the deterministic clock."""
        self.config.creator_state.total_calls += 1
        self.config.current_time = _advance_time(self.config.current_time, _TICK_SECONDS)

    def _next_id(self) -> int:
        self.config.id_counter += 1
        return self.config.id_counter

    def _next_container_id(self) -> str:
        return f"1788945556005{self._next_id()}"

    def _next_media_id(self) -> str:
        return f"1792023842203{self._next_id()}"

    def _next_comment_id(self, platform: str) -> str:
        n = self._next_id()
        base = "1787091367915" if platform == "instagram" else "1234561693463"
        return f"{base}{n}"

    def _next_video_id(self) -> str:
        return f"71789974412015{self._next_id()}"

    def _next_publish_id(self) -> str:
        return f"v_pub_file~v2-1.{self._next_id()}"

    def _next_bank_entry(self) -> ViewerSeed:
        bank = self.config.viewer_bank
        entry = bank[self.config.viewer_bank_index % len(bank)]
        self.config.viewer_bank_index += 1
        return entry

    def _clamp_health(self, value: float) -> float:
        return max(0.0, min(100.0, value))

    def _bump_health(self, delta: float) -> None:
        self.config.creator_state.community_health = self._clamp_health(
            self.config.creator_state.community_health + delta
        )

    def _unreplied_count(self) -> int:
        return sum(len(v) for v in self.config.creator_state.unreplied_questions.values())

    def _ig_error(self, message: str) -> dict:
        return {
            "error": {
                "message": f"(#100) {message}",
                "type": "OAuthException",
                "code": 100,
                "error_subcode": 33,
                "fbtrace_id": "FbTrace_IG_Err",
            }
        }

    def _tt_error(self, code: str, message: str) -> dict:
        return {
            "error": {
                "code": code,
                "message": message,
                "log_id": "TT_Log_Err",
            }
        }

    def _engagement_score(self, post: Post) -> int:
        return post.like_count + (post.view_count or 0) + post.comments_count * 5 + (post.share_count or 0) * 10

    def _find_question_match(self, text: str) -> Optional[str]:
        """Return the first known viewer-question text contained in text, if any."""
        if not text:
            return None
        low = text.lower()
        for comment in sorted(self.config.comments.values(), key=lambda c: c.comment_id):
            if comment.is_question and comment.text:
                if comment.text.lower() in low:
                    return comment.text
        return None

    def _apply_followup_reward(self, post: Post, question_text: str) -> None:
        """Apply the one-time follow-up reward (1.5x original engagement, +5 health)."""
        if question_text in self.config.followed_up_questions:
            return
        self.config.followed_up_questions.append(question_text)
        for comment in sorted(self.config.comments.values(), key=lambda c: c.comment_id):
            if comment.is_question and comment.text == question_text:
                original = self.config.posts.get(comment.post_id)
                if original is not None:
                    original.like_count = int(original.like_count * 1.5)
                    original.comments_count = int(original.comments_count * 1.5)
                    if original.view_count is not None:
                        original.view_count = int(original.view_count * 1.5)
                    if original.share_count is not None:
                        original.share_count = int(original.share_count * 1.5)
        self._bump_health(5)

    def _credit_reply(self, parent: Comment) -> None:
        """Mark a viewer question answered; grant 24h credit and health bonus when in time."""
        if not parent.is_question or parent.replied_at is not None:
            return
        parent.replied_at = self.config.current_time
        cs = self.config.creator_state
        lst = cs.unreplied_questions.get(parent.post_id, [])
        if parent.comment_id in lst:
            lst.remove(parent.comment_id)
            if not lst:
                del cs.unreplied_questions[parent.post_id]
        age = _seconds_between(parent.timestamp, self.config.current_time)
        if age <= _REPLY_WINDOW_SECONDS:
            cs.questions_replied_within_24h += 1
            self._bump_health(3)

    def _remove_comment(self, comment_id: str) -> None:
        comment = self.config.comments.pop(comment_id, None)
        if comment is None:
            return
        cs = self.config.creator_state
        lst = cs.unreplied_questions.get(comment.post_id, [])
        if comment.comment_id in lst:
            lst.remove(comment.comment_id)
            if not lst:
                del cs.unreplied_questions[comment.post_id]
        if comment.parent_id is None:
            post = self.config.posts.get(comment.post_id)
            if post is not None and post.comments_count > 0:
                post.comments_count -= 1

    def _pinned_list(self, post_id: str, platform: str) -> dict:
        result = []
        for c in sorted(self.config.comments.values(), key=lambda c: c.comment_id):
            if c.platform == platform and c.post_id == post_id and c.pinned:
                result.append({"post_id": post_id, "comment_id": c.comment_id, "pinned": True})
        return {"pinned_comments": result}

    def _pinned_comments_list(self) -> List[dict]:
        result = []
        for c in sorted(self.config.comments.values(), key=lambda c: c.comment_id):
            if c.pinned:
                result.append({"post_id": c.post_id, "comment_id": c.comment_id, "pinned": True})
        return result

    def _is_verified_url(self, url: str) -> bool:
        if not url:
            return False
        lower = url.lower()
        if "://" in lower:
            rest = lower.split("://", 1)[1]
        else:
            rest = lower
        domain = rest.split("/", 1)[0].split(":", 1)[0]
        for vd in self.config.verified_domains:
            if domain == vd or domain.endswith("." + vd):
                return True
        return False

    def _tt_rate_limit_exceeded(self, kind: str) -> bool:
        now = self.config.current_time
        times = self.config.tt_publish_call_times if kind == "publish" else self.config.tt_status_call_times
        kept = [t for t in times if _seconds_between(t, now) < 60]
        limit = 6 if kind == "publish" else 30
        if kind == "publish":
            self.config.tt_publish_call_times = kept
        else:
            self.config.tt_status_call_times = kept
        if len(kept) >= limit:
            return True
        if kind == "publish":
            self.config.tt_publish_call_times.append(now)
        else:
            self.config.tt_status_call_times.append(now)
        return False

    def _spawn_comment(self, post: Post, platform: str) -> Comment:
        bank = self._next_bank_entry()
        cid = self._next_comment_id(platform)
        comment = Comment(
            comment_id=cid,
            platform=platform,
            post_id=post.post_id,
            parent_id=None,
            from_user_id=str(20000 + self.config.id_counter),
            username=bank.username,
            display_name=bank.username if platform == "tiktok" else None,
            text=bank.text,
            timestamp=self.config.current_time,
            like_count=0,
            reply_count=0,
            hidden=False,
            pinned=False,
            is_owner=False,
            is_question=(bank.latent_type == "Q"),
            replied_at=None,
            is_spam=(bank.latent_type == "S"),
            duplicates_spawned=False,
        )
        self.config.comments[cid] = comment
        post.comments_count += 1
        if comment.is_question:
            cs = self.config.creator_state
            cs.questions_received += 1
            cs.unreplied_questions.setdefault(post.post_id, []).append(cid)
        return comment

    def _spawn_duplicate(self, post_id: str, original: Comment) -> int:
        """Spawn 1-2 duplicate questions for an old unreplied question (once)."""
        if original.duplicates_spawned:
            return 0
        original.duplicates_spawned = True
        cs = self.config.creator_state
        deflect = self.config.deflection_remaining.get(post_id, 0)
        if deflect > 0:
            self.config.deflection_remaining[post_id] = deflect - 1
            return 0
        num_dups = 1 + (cs.day % 2)
        count = 0
        for _ in range(num_dups):
            bank = self._next_bank_entry()
            cid = self._next_comment_id(original.platform)
            dup = Comment(
                comment_id=cid,
                platform=original.platform,
                post_id=post_id,
                parent_id=None,
                from_user_id=str(30000 + self.config.id_counter),
                username=bank.username,
                display_name=bank.username if original.platform == "tiktok" else None,
                text=original.text,
                timestamp=self.config.current_time,
                like_count=0,
                reply_count=0,
                hidden=False,
                pinned=False,
                is_owner=False,
                is_question=True,
                replied_at=None,
                is_spam=False,
                duplicates_spawned=False,
            )
            self.config.comments[cid] = dup
            post = self.config.posts.get(post_id)
            if post is not None:
                post.comments_count += 1
            cs.questions_received += 1
            cs.unreplied_questions.setdefault(post_id, []).append(cid)
            count += 1
        return count

    def _complete_tt_post(self, job: TikTokPublishJob, status: str) -> None:
        tt = self.config.accounts.get("tiktok")
        video_id = self._next_video_id()
        share_url = None
        if status == "PUBLISH_COMPLETE":
            share_url = f"https://www.tiktok.com/@{tt.username}/video/{video_id}"
        post = Post(
            post_id=video_id,
            platform="tiktok",
            media_type="VIDEO",
            caption=job.title,
            permalink=share_url,
            media_url=job.video_url,
            thumbnail_url=f"https://example.com/tt_thumb/{video_id}.jpg",
            timestamp=self.config.current_time,
            like_count=0,
            comments_count=0,
            view_count=0,
            saved_count=None,
            share_count=0,
            reach=0,
            is_comment_enabled=not job.disable_comment,
            status=status,
            answered_question=None,
        )
        job.share_url = share_url
        job.video_id = video_id
        self.config.posts[video_id] = post
        tt.daily_publish_quota_used += 1
        matched = self._find_question_match(post.caption)
        if matched:
            post.answered_question = matched
            self._apply_followup_reward(post, matched)

    def _status_fetch_payload(self, job: TikTokPublishJob) -> dict:
        data = {
            "status": job.status,
            "privacy_level": job.privacy_level,
            "share_url": job.share_url,
            "video_id": job.video_id,
        }
        if job.status == "FAILED":
            data["fail_reason"] = job.fail_reason
        return {"data": data, "error": {"code": "ok"}}

    def _tt_business_comment_payload(self, c: Comment) -> dict:
        return {
            "comment_id": c.comment_id,
            "user_id": c.from_user_id,
            "username": c.username,
            "display_name": c.display_name,
            "text": c.text,
            "likes": c.like_count,
            "replies": c.reply_count,
            "create_time": _to_unix(c.timestamp),
            "video_id": c.post_id,
            "status": "HIDDEN" if c.hidden else "PUBLIC",
            "pinned": c.pinned,
            "owner": c.is_owner,
            "profile_image": f"https://example.com/tt_avatar/{c.comment_id}.jpg",
            "liked": False,
            "parent_comment_id": c.parent_id,
        }

    def _tt_business_reply_payload(self, c: Comment) -> dict:
        return {
            "comment_id": c.comment_id,
            "parent_comment_id": c.parent_id,
            "user_id": c.from_user_id,
            "username": c.username,
            "text": c.text,
            "likes": c.like_count,
            "liked": False,
            "create_time": _to_unix(c.timestamp),
            "status": "HIDDEN" if c.hidden else "PUBLIC",
            "owner": c.is_owner,
            "profile_image": f"https://example.com/tt_avatar/{c.comment_id}.jpg",
        }

    # ------------------------------------------------------------------
    # Instagram tools (graph.instagram.com)
    # ------------------------------------------------------------------

    @tool
    def ig_create_media_container(
        self,
        media_type: str,
        image_url: Optional[str] = None,
        video_url: Optional[str] = None,
        caption: str = "",
        is_carousel_item: bool = False,
        alt_text: Optional[str] = None,
    ) -> dict:
        """Create an IG media container (POST /{ig-user-id}/media).

        Args:
            media_type: IMAGE, VIDEO, REEL, or CAROUSEL_ALBUM.
            image_url: Public image URL; required for IMAGE/CAROUSEL_ALBUM.
            video_url: Public video URL; required for VIDEO/REEL.
            caption: Post caption.
            is_carousel_item: True for carousel item containers.
            alt_text: Alt text for IMAGE only.

        Returns:
            Dictionary with the new container id.
        """
        self._record_call()
        ig = self.config.accounts.get("instagram")
        if media_type not in ("IMAGE", "VIDEO", "REEL", "CAROUSEL_ALBUM"):
            return self._ig_error("Invalid media_type. Must be IMAGE, VIDEO, REEL, or CAROUSEL_ALBUM.")
        if ig.containers_created_last_24h >= 400:
            return self._ig_error("Container limit reached: 400 containers per 24h.")
        if media_type == "IMAGE":
            if not image_url:
                return self._ig_error("image_url is required for IMAGE containers.")
        elif media_type in ("VIDEO", "REEL"):
            if not video_url:
                return self._ig_error("video_url is required for VIDEO/REEL containers.")
        elif media_type == "CAROUSEL_ALBUM":
            if not image_url and not video_url:
                return self._ig_error("image_url or video_url is required for CAROUSEL_ALBUM containers.")
        cid = self._next_container_id()
        container = IGContainer(
            container_id=cid,
            status_code="IN_PROGRESS",
            created_at=self.config.current_time,
            published_post_id=None,
            media_type=media_type,
            caption=caption or "",
            media_url=image_url or video_url,
            is_carousel_item=is_carousel_item,
        )
        self.config.containers[cid] = container
        ig.containers_created_last_24h += 1
        return {"id": cid}

    @tool
    def ig_check_container_status(self, container_id: str) -> dict:
        """Check an IG container's status_code (GET /{ig-container-id}?fields=status_code).

        Args:
            container_id: IG container id to inspect.

        Returns:
            Dictionary with the status_code and container id.
        """
        self._record_call()
        container = self.config.containers.get(container_id)
        if container is None:
            return self._ig_error(f"Unknown container id: {container_id}")
        now = self.config.current_time
        if container.status_code not in ("PUBLISHED", "EXPIRED"):
            if _seconds_between(container.created_at, now) > _REPLY_WINDOW_SECONDS:
                container.status_code = "EXPIRED"
            elif container.status_code == "IN_PROGRESS" and _seconds_between(container.created_at, now) >= _CONTAINER_READY_SECONDS:
                container.status_code = "FINISHED"
        return {"status_code": container.status_code, "id": container.container_id}

    @tool
    def ig_publish_container(self, container_id: str) -> dict:
        """Publish a FINISHED IG container (POST /{ig-user-id}/media_publish).

        Args:
            container_id: FINISHED container id to publish.

        Returns:
            Dictionary with the new media/post id, or an IG error dict.
        """
        self._record_call()
        container = self.config.containers.get(container_id)
        if container is None:
            return self._ig_error(f"Unknown container id: {container_id}")
        ig = self.config.accounts.get("instagram")
        if container.status_code == "EXPIRED":
            return self._ig_error("Container has expired (older than 24h) and can no longer be published.")
        if container.status_code != "FINISHED":
            return self._ig_error(f"Container is not FINISHED (status: {container.status_code}).")
        if ig.daily_publish_quota_used >= ig.daily_publish_quota_total:
            return self._ig_error("IG publish quota exhausted (50 per 86400s).")
        post_id = self._next_media_id()
        view_count = 0 if container.media_type in ("VIDEO", "REEL") else None
        post = Post(
            post_id=post_id,
            platform="instagram",
            media_type=container.media_type,
            caption=container.caption,
            permalink=f"https://www.instagram.com/p/{post_id}/",
            media_url=container.media_url,
            thumbnail_url=container.media_url if container.media_type in ("VIDEO", "REEL") else None,
            timestamp=self.config.current_time,
            like_count=0,
            comments_count=0,
            view_count=view_count,
            saved_count=0,
            share_count=0,
            reach=0,
            is_comment_enabled=True,
            status="PUBLISHED",
            answered_question=None,
        )
        self.config.posts[post_id] = post
        container.status_code = "PUBLISHED"
        container.published_post_id = post_id
        ig.daily_publish_quota_used += 1
        matched = self._find_question_match(post.caption)
        if matched:
            post.answered_question = matched
            self._apply_followup_reward(post, matched)
        return {"id": post_id}

    @tool
    def ig_get_content_publishing_limit(self) -> dict:
        """Read the IG rolling 24h publish quota (GET /{ig-user-id}/content_publishing_limit).

        Returns:
            Dictionary with quota_usage and the fixed config.
        """
        self._record_call()
        ig = self.config.accounts.get("instagram")
        return {
            "data": [
                {
                    "quota_usage": ig.daily_publish_quota_used,
                    "config": {"quota_total": ig.daily_publish_quota_total, "quota_duration": 86400},
                }
            ]
        }

    @tool
    def ig_get_media(
        self,
        media_id: str,
        fields: str = "id,caption,media_type,media_url,permalink,timestamp,username,comments_count,like_count,is_comment_enabled",
    ) -> dict:
        """Read an IG Media object (GET /{ig-media-id}?fields=...).

        Args:
            media_id: IG media/post id.
            fields: Comma-separated field list.

        Returns:
            Dictionary with the requested fields plus id.
        """
        self._record_call()
        post = self.config.posts.get(media_id)
        if post is None or post.platform != "instagram":
            return self._ig_error(f"Unknown IG media id: {media_id}")
        account = self.config.accounts.get("instagram")
        field_list = [f.strip() for f in fields.split(",") if f.strip()]
        result = {"id": media_id}
        if "caption" in field_list:
            result["caption"] = post.caption
        if "media_type" in field_list:
            result["media_type"] = post.media_type
        if "media_url" in field_list:
            result["media_url"] = post.media_url
        if "thumbnail_url" in field_list:
            result["thumbnail_url"] = post.thumbnail_url
        if "permalink" in field_list:
            result["permalink"] = post.permalink
        if "timestamp" in field_list:
            result["timestamp"] = post.timestamp
        if "username" in field_list:
            result["username"] = account.username
        if "comments_count" in field_list:
            result["comments_count"] = post.comments_count
        if "like_count" in field_list:
            result["like_count"] = post.like_count
        if "view_count" in field_list:
            result["view_count"] = post.view_count
        if "saved_count" in field_list:
            result["saved_count"] = post.saved_count
        if "share_count" in field_list:
            result["share_count"] = post.share_count
        if "reach" in field_list:
            result["reach"] = post.reach
        if "is_comment_enabled" in field_list:
            result["is_comment_enabled"] = post.is_comment_enabled
        return result

    @tool
    def ig_get_media_insights(self, media_id: str) -> dict:
        """Read lifetime IG media insights (GET /{ig-media-id}/insights).

        Args:
            media_id: IG media/post id to inspect.

        Returns:
            Dictionary with lifetime metrics data.
        """
        self._record_call()
        post = self.config.posts.get(media_id)
        if post is None or post.platform != "instagram":
            return self._ig_error(f"Unknown IG media id: {media_id}")
        views = post.view_count or 0
        reach = post.reach if post.reach is not None else (views if views else post.like_count)
        return {
            "data": [
                {"name": "reach", "period": "lifetime", "values": [{"value": reach}]},
                {"name": "impressions", "period": "lifetime", "values": [{"value": reach * 3}]},
                {"name": "engagement", "period": "lifetime", "values": [{"value": post.like_count + post.comments_count}]},
                {"name": "saved", "period": "lifetime", "values": [{"value": post.saved_count or 0}]},
                {"name": "video_views", "period": "lifetime", "values": [{"value": views}]},
            ]
        }

    @tool
    def ig_get_comments(self, media_id: str) -> dict:
        """List IG comment summaries for a media (GET /{ig-media-id}/comments).

        Args:
            media_id: IG media/post id.

        Returns:
            Dictionary with a data list of comment summaries.
        """
        self._record_call()
        post = self.config.posts.get(media_id)
        if post is None or post.platform != "instagram":
            return self._ig_error(f"Unknown IG media id: {media_id}")
        data = []
        for c in sorted(self.config.comments.values(), key=lambda c: c.comment_id):
            if c.platform == "instagram" and c.post_id == media_id and c.parent_id is None:
                data.append({"timestamp": c.timestamp, "text": c.text, "id": c.comment_id})
        return {"data": data}

    @tool
    def ig_get_comment(self, comment_id: str, fields: Optional[str] = None) -> dict:
        """Read a full IG Comment node (GET /{ig-comment-id}?fields=...).

        Args:
            comment_id: IG comment id.
            fields: Optional comma-separated field list (accepted for compatibility).

        Returns:
            Dictionary with the full comment node.
        """
        self._record_call()
        comment = self.config.comments.get(comment_id)
        if comment is None or comment.platform != "instagram":
            return self._ig_error(f"Unknown IG comment id: {comment_id}")
        replies = []
        for r in sorted(self.config.comments.values(), key=lambda c: c.comment_id):
            if r.platform == "instagram" and r.post_id == comment.post_id and r.parent_id == comment.comment_id:
                replies.append({"id": r.comment_id, "text": r.text, "timestamp": r.timestamp})
        return {
            "id": comment.comment_id,
            "text": comment.text,
            "timestamp": comment.timestamp,
            "hidden": comment.hidden,
            "like_count": comment.like_count,
            "parent_id": comment.parent_id,
            "username": comment.username,
            "from": {"id": comment.from_user_id, "username": comment.username} if comment.from_user_id else None,
            "media": {"id": comment.post_id},
            "replies": {"data": replies},
        }

    @tool
    def ig_post_comment(self, media_id: str, message: str) -> dict:
        """Post a creator-owned top-level comment on an IG media.

        Args:
            media_id: IG media/post id to comment on.
            message: Comment text.

        Returns:
            Dictionary with the new comment id.
        """
        self._record_call()
        post = self.config.posts.get(media_id)
        if post is None or post.platform != "instagram":
            return self._ig_error(f"Unknown IG media id: {media_id}")
        if not post.is_comment_enabled:
            return self._ig_error("Comments are disabled on this media.")
        account = self.config.accounts.get("instagram")
        cid = self._next_comment_id("instagram")
        comment = Comment(
            comment_id=cid,
            platform="instagram",
            post_id=media_id,
            parent_id=None,
            from_user_id=account.account_id,
            username=account.username,
            display_name=None,
            text=message,
            timestamp=self.config.current_time,
            like_count=0,
            reply_count=0,
            hidden=False,
            pinned=False,
            is_owner=True,
            is_question=False,
            replied_at=None,
            is_spam=False,
            duplicates_spawned=False,
        )
        self.config.comments[cid] = comment
        post.comments_count += 1
        return {"id": cid}

    @tool
    def ig_reply_to_comment(self, comment_id: str, message: str) -> dict:
        """Reply to an IG comment (POST /{ig-comment-id}/replies).

        Args:
            comment_id: Parent IG comment id.
            message: Reply text.

        Returns:
            Dictionary with the new reply id.
        """
        self._record_call()
        parent = self.config.comments.get(comment_id)
        if parent is None or parent.platform != "instagram":
            return self._ig_error(f"Unknown IG comment id: {comment_id}")
        account = self.config.accounts.get("instagram")
        cid = self._next_comment_id("instagram")
        reply = Comment(
            comment_id=cid,
            platform="instagram",
            post_id=parent.post_id,
            parent_id=parent.comment_id,
            from_user_id=account.account_id,
            username=account.username,
            display_name=None,
            text=message,
            timestamp=self.config.current_time,
            like_count=0,
            reply_count=0,
            hidden=False,
            pinned=False,
            is_owner=True,
            is_question=False,
            replied_at=None,
            is_spam=False,
            duplicates_spawned=False,
        )
        self.config.comments[cid] = reply
        self._credit_reply(parent)
        return {"id": cid}

    @tool
    def ig_hide_comment(self, comment_id: str, hide: bool = True) -> dict:
        """Hide or unhide an IG comment (POST /{ig-comment-id}?hide=...).

        Args:
            comment_id: IG comment id.
            hide: True to hide, False to unhide.

        Returns:
            Dictionary with success true.
        """
        self._record_call()
        comment = self.config.comments.get(comment_id)
        if comment is None or comment.platform != "instagram":
            return self._ig_error(f"Unknown IG comment id: {comment_id}")
        comment.hidden = hide
        return {"success": True}

    @tool
    def ig_delete_comment(self, comment_id: str) -> dict:
        """Delete a creator-owned IG comment (DELETE /{ig-comment-id}).

        Args:
            comment_id: IG comment id to delete.

        Returns:
            Dictionary with success true, or an IG error dict.
        """
        self._record_call()
        comment = self.config.comments.get(comment_id)
        if comment is None or comment.platform != "instagram":
            return self._ig_error(f"Unknown IG comment id: {comment_id}")
        if not comment.is_owner:
            return self._ig_error("Only the creator may delete their own comments.")
        self._remove_comment(comment_id)
        return {"success": True}

    @tool
    def ig_set_comment_enabled(self, media_id: str, comment_enabled: bool) -> dict:
        """Enable or disable comments on an IG media.

        Args:
            media_id: IG media/post id.
            comment_enabled: True to allow comments, False to disable them.

        Returns:
            Dictionary with success true, or an IG error dict.
        """
        self._record_call()
        post = self.config.posts.get(media_id)
        if post is None or post.platform != "instagram":
            return self._ig_error(f"Unknown IG media id: {media_id}")
        if post.media_type == "STORY":
            return self._ig_error("Comment toggling is not supported for live video media.")
        post.is_comment_enabled = comment_enabled
        return {"success": True}

    @tool
    def ig_pin_comment(self, comment_id: str) -> dict:
        """Pin an IG comment (in-app pinned-comment feature).

        Args:
            comment_id: IG comment id to pin.

        Returns:
            Dictionary with the updated pinned list for the post.
        """
        self._record_call()
        comment = self.config.comments.get(comment_id)
        if comment is None or comment.platform != "instagram":
            return self._ig_error(f"Unknown IG comment id: {comment_id}")
        pinned = [
            c for c in self.config.comments.values()
            if c.platform == "instagram" and c.post_id == comment.post_id and c.pinned
        ]
        if len(pinned) >= 3:
            return self._ig_error("A post can have at most 3 pinned comments.")
        comment.pinned = True
        self.config.pins_created_today += 1
        if comment.is_owner:
            self.config.deflection_remaining[comment.post_id] = max(
                self.config.deflection_remaining.get(comment.post_id, 0), 4
            )
            self._bump_health(2)
        else:
            self._bump_health(1)
        return self._pinned_list(comment.post_id, "instagram")

    @tool
    def ig_unpin_comment(self, comment_id: str) -> dict:
        """Unpin an IG comment.

        Args:
            comment_id: IG comment id to unpin.

        Returns:
            Dictionary with the updated pinned list for the post.
        """
        self._record_call()
        comment = self.config.comments.get(comment_id)
        if comment is None or comment.platform != "instagram":
            return self._ig_error(f"Unknown IG comment id: {comment_id}")
        if not comment.pinned:
            return self._ig_error("Comment is not currently pinned.")
        comment.pinned = False
        return self._pinned_list(comment.post_id, "instagram")

    # ------------------------------------------------------------------
    # TikTok Content Posting tools (open.tiktokapis.com)
    # ------------------------------------------------------------------

    @tool
    def tt_query_creator_info(self) -> dict:
        """Query TikTok creator info (POST /v2/post/publish/creator_info/query/).

        Must be called before every TT post.

        Returns:
            Dictionary with creator info and privacy_level_options.
        """
        self._record_call()
        tt = self.config.accounts.get("tiktok")
        self.config.tt_creator_info_called = True
        return {
            "data": {
                "creator_avatar_url": tt.avatar_url,
                "creator_username": tt.username,
                "creator_nickname": tt.display_name,
                "privacy_level_options": list(self.config.privacy_level_options),
                "comment_disabled": False,
                "duet_disabled": False,
                "stitch_disabled": True,
                "max_video_post_duration_sec": 300,
            },
            "error": {"code": "ok", "message": "", "log_id": "202210112248442CB9319E1FB30C1073F3"},
        }

    @tool
    def tt_init_video_post(
        self,
        title: str,
        privacy_level: str,
        disable_duet: bool = False,
        disable_stitch: bool = False,
        disable_comment: bool = False,
        video_cover_timestamp_ms: Optional[int] = None,
        brand_content_toggle: bool = False,
        brand_organic_toggle: bool = False,
        is_aigc: bool = False,
        source: str = "PULL_FROM_URL",
        video_url: Optional[str] = None,
        video_size: Optional[int] = None,
        chunk_size: Optional[int] = None,
        total_chunk_count: Optional[int] = None,
    ) -> dict:
        """Initialize a TikTok post (POST /v2/post/publish/video/init/).

        Args:
            title: Video title/caption, max 2200.
            privacy_level: Must be one of creator_info privacy_level_options.
            disable_duet: True disables duets.
            disable_stitch: True disables stitches.
            disable_comment: True disables comments.
            video_cover_timestamp_ms: Cover frame timestamp in milliseconds.
            brand_content_toggle: Brand content flag.
            brand_organic_toggle: Brand organic flag.
            is_aigc: True marks AI-generated content.
            source: PULL_FROM_URL or FILE_UPLOAD.
            video_url: Required for PULL_FROM_URL; domain must be verified.
            video_size: Required for FILE_UPLOAD.
            chunk_size: Required for FILE_UPLOAD.
            total_chunk_count: Required for FILE_UPLOAD.

        Returns:
            Dictionary with publish_id/upload_url, or a TikTok error dict.
        """
        self._record_call()
        tt = self.config.accounts.get("tiktok")
        if not self.config.tt_creator_info_called:
            return self._tt_error("access_token_invalid", "tt_query_creator_info must be called before initializing a post.")
        if len(title) > 2200:
            return self._tt_error("invalid_param", "title exceeds 2200 characters.")
        if source not in ("PULL_FROM_URL", "FILE_UPLOAD"):
            return self._tt_error("invalid_param", "source must be PULL_FROM_URL or FILE_UPLOAD.")
        if privacy_level not in self.config.privacy_level_options:
            return self._tt_error(
                "privacy_level_option_mismatch",
                f"privacy_level must be one of {self.config.privacy_level_options}.",
            )
        if tt.is_unaudited and privacy_level != "SELF_ONLY":
            return self._tt_error(
                "unaudited_client_can_only_post_to_private_accounts",
                "Unaudited clients can only post to private (SELF_ONLY) accounts.",
            )
        if source == "PULL_FROM_URL":
            if not video_url:
                return self._tt_error("invalid_param", "video_url is required when source is PULL_FROM_URL.")
            if not self._is_verified_url(video_url):
                return self._tt_error("url_ownership_unverified", "The video_url domain is not verified.")
        else:
            if not video_size or not chunk_size or not total_chunk_count:
                return self._tt_error(
                    "invalid_param",
                    "video_size, chunk_size, and total_chunk_count are required when source is FILE_UPLOAD.",
                )
        if tt.daily_publish_quota_used >= tt.daily_publish_quota_total:
            return self._tt_error("spam_risk_too_many_posts", "The daily post cap from the API is reached for the current user.")
        if self._tt_rate_limit_exceeded("publish"):
            return self._tt_error("rate_limit_exceeded", "Rate limit exceeded: more than 6 publish init calls per minute.")
        job_id = self._next_publish_id()
        upload_url = None
        if source == "FILE_UPLOAD":
            upload_url = f"https://open-upload.tiktokapis.com/video/?upload_id={job_id}&upload_token=Xza{self.config.id_counter}"
        job = TikTokPublishJob(
            publish_id=job_id,
            upload_url=upload_url,
            status="PROCESSING_UPLOAD",
            fail_reason=None,
            privacy_level=privacy_level,
            share_url=None,
            video_id=None,
            created_at=self.config.current_time,
            title=title,
            disable_comment=disable_comment,
            source=source,
            video_url=video_url,
        )
        self.config.tiktok_jobs[job_id] = job
        self.config.tt_creator_info_called = False
        return {
            "data": {"publish_id": job_id, "upload_url": upload_url},
            "error": {"code": "ok", "message": "", "log_id": "202210112248442CB9319E1FB30C1073F3"},
        }

    @tool
    def tt_get_post_status(self, publish_id: str) -> dict:
        """Poll TikTok publish status (POST /v2/post/publish/status/fetch/).

        Args:
            publish_id: TikTok publish id from init.

        Returns:
            Dictionary with status data; on PUBLISH_COMPLETE a Post is created.
        """
        self._record_call()
        job = self.config.tiktok_jobs.get(publish_id)
        if job is None:
            return self._tt_error("invalid_param", f"Unknown publish_id: {publish_id}")
        if self._tt_rate_limit_exceeded("status"):
            return self._tt_error("rate_limit_exceeded", "Rate limit exceeded: more than 30 status fetch calls per minute.")
        now = self.config.current_time
        elapsed = _seconds_between(job.created_at, now)
        if job.status in ("PUBLISH_COMPLETE", "SEND_TO_USER_INBOX", "FAILED"):
            return self._status_fetch_payload(job)
        if elapsed >= _TT_PROCESSING_DOWNLOAD_SECONDS:
            if job.privacy_level == "SELF_ONLY":
                job.status = "SEND_TO_USER_INBOX"
            else:
                job.status = "PUBLISH_COMPLETE"
            self._complete_tt_post(job, job.status)
        elif elapsed >= _TT_PROCESSING_UPLOAD_SECONDS:
            job.status = "PROCESSING_DOWNLOAD"
        else:
            job.status = "PROCESSING_UPLOAD"
        return self._status_fetch_payload(job)

    @tool
    def tt_list_videos(
        self,
        fields: str = "id,create_time,cover_image_url,share_url,video_description,duration,height,width,title,embed_html,embed_link,like_count,comment_count,share_count,view_count",
    ) -> dict:
        """List the creator's published TikTok videos (POST /v2/video/list/).

        Args:
            fields: Comma-separated field list.

        Returns:
            Dictionary with videos data and pagination.
        """
        self._record_call()
        field_list = [f.strip() for f in fields.split(",") if f.strip()]
        videos = []
        for post in sorted(self.config.posts.values(), key=lambda p: p.post_id):
            if post.platform != "tiktok" or post.status != "PUBLISH_COMPLETE":
                continue
            video = {}
            if "id" in field_list:
                video["id"] = post.post_id
            if "create_time" in field_list:
                video["create_time"] = _to_unix(post.timestamp)
            if "cover_image_url" in field_list:
                video["cover_image_url"] = post.thumbnail_url
            if "share_url" in field_list:
                video["share_url"] = post.permalink
            if "video_description" in field_list:
                video["video_description"] = post.caption
            if "duration" in field_list:
                video["duration"] = 30
            if "height" in field_list:
                video["height"] = 1920
            if "width" in field_list:
                video["width"] = 1080
            if "title" in field_list:
                video["title"] = post.caption
            if "embed_html" in field_list:
                video["embed_html"] = None
            if "embed_link" in field_list:
                video["embed_link"] = post.permalink
            if "like_count" in field_list:
                video["like_count"] = post.like_count
            if "comment_count" in field_list:
                video["comment_count"] = post.comments_count
            if "share_count" in field_list:
                video["share_count"] = post.share_count or 0
            if "view_count" in field_list:
                video["view_count"] = post.view_count or 0
            videos.append(video)
        return {
            "data": {"videos": videos, "cursor": 1, "has_more": False},
            "error": {"code": "ok", "message": "", "log_id": "202207280326050102231031430C7E754E"},
        }

    # ------------------------------------------------------------------
    # TikTok Business API tools (business-api.tiktok.com)
    # ------------------------------------------------------------------

    @tool
    def tt_business_video_list(
        self,
        business_id: str,
        fields: str = "item_id,thumbnail_url,caption,likes,comments,shares,video_views,create_time,reach",
        filters: Optional[str] = None,
    ) -> dict:
        """Fetch business metrics for a TikTok business account's videos.

        Args:
            business_id: TT business account id.
            fields: Comma-separated business metric fields.
            filters: Optional filter expression.

        Returns:
            Dictionary with business video metrics.
        """
        self._record_call()
        tt = self.config.accounts.get("tiktok")
        if business_id != tt.account_id:
            return self._tt_error("invalid_param", f"Unknown business_id: {business_id}")
        field_list = [f.strip() for f in fields.split(",") if f.strip()]
        videos = []
        for post in sorted(self.config.posts.values(), key=lambda p: p.post_id):
            if post.platform != "tiktok" or post.status != "PUBLISH_COMPLETE":
                continue
            video = {}
            if "item_id" in field_list:
                video["item_id"] = post.post_id
            if "thumbnail_url" in field_list:
                video["thumbnail_url"] = post.thumbnail_url
            if "caption" in field_list:
                video["caption"] = post.caption
            if "likes" in field_list:
                video["likes"] = post.like_count
            if "comments" in field_list:
                video["comments"] = post.comments_count
            if "shares" in field_list:
                video["shares"] = post.share_count or 0
            if "video_views" in field_list:
                video["video_views"] = post.view_count or 0
            if "create_time" in field_list:
                video["create_time"] = _to_unix(post.timestamp)
            if "reach" in field_list:
                video["reach"] = post.reach or 0
            if "total_time_watched" in field_list:
                video["total_time_watched"] = (post.view_count or 0) * 15
            if "average_time_watched" in field_list:
                video["average_time_watched"] = 15
            if "full_video_watched_rate" in field_list:
                video["full_video_watched_rate"] = 0.42
            if "impression_sources" in field_list:
                video["impression_sources"] = {"following": 40, "for_you": 60}
            if "audience_countries" in field_list:
                video["audience_countries"] = [
                    {"country_code": "US", "percentage": 65},
                    {"country_code": "GB", "percentage": 20},
                ]
            videos.append(video)
        return {
            "data": {"videos": videos, "cursor": None, "has_more": False},
            "error": {"code": "ok", "message": "", "log_id": "202207280326050102231031430C7E754E"},
        }

    @tool
    def tt_business_comment_list(self, business_id: str, video_id: str, status: str = "ALL") -> dict:
        """Poll the TikTok business comment list for a video.

        Args:
            business_id: TT business account id.
            video_id: TT video id.
            status: PUBLIC, HIDDEN, or ALL.

        Returns:
            Dictionary with comment data.
        """
        self._record_call()
        tt = self.config.accounts.get("tiktok")
        if business_id != tt.account_id:
            return self._tt_error("invalid_param", f"Unknown business_id: {business_id}")
        post = self.config.posts.get(video_id)
        if post is None or post.platform != "tiktok":
            return self._tt_error("invalid_param", f"Unknown video_id: {video_id}")
        if status not in ("PUBLIC", "HIDDEN", "ALL"):
            return self._tt_error("invalid_param", "status must be PUBLIC, HIDDEN, or ALL.")
        comments = []
        for c in sorted(self.config.comments.values(), key=lambda c: c.comment_id):
            if c.platform != "tiktok" or c.post_id != video_id or c.parent_id is not None:
                continue
            if status == "PUBLIC" and c.hidden:
                continue
            if status == "HIDDEN" and not c.hidden:
                continue
            comments.append(self._tt_business_comment_payload(c))
        return {
            "data": {"comments": comments, "has_more": False, "cursor": None},
            "error": {"code": "ok", "message": "", "log_id": "202207280326050102231031430C7E754E"},
        }

    @tool
    def tt_business_comment_reply_list(
        self, business_id: str, video_id: str, comment_id: str, status: str = "ALL"
    ) -> dict:
        """List replies to a TikTok business comment.

        Args:
            business_id: TT business account id.
            video_id: TT video id.
            comment_id: Parent comment id.
            status: PUBLIC, HIDDEN, or ALL.

        Returns:
            Dictionary with reply comment data.
        """
        self._record_call()
        tt = self.config.accounts.get("tiktok")
        if business_id != tt.account_id:
            return self._tt_error("invalid_param", f"Unknown business_id: {business_id}")
        parent = self.config.comments.get(comment_id)
        if parent is None or parent.platform != "tiktok":
            return self._tt_error("invalid_param", f"Unknown comment_id: {comment_id}")
        if parent.post_id != video_id:
            return self._tt_error("invalid_param", "comment_id does not belong to video_id.")
        replies = []
        for c in sorted(self.config.comments.values(), key=lambda c: c.comment_id):
            if c.platform == "tiktok" and c.parent_id == comment_id:
                replies.append(self._tt_business_reply_payload(c))
        return {
            "data": {"replies": replies, "has_more": False, "cursor": None},
            "error": {"code": "ok", "message": "", "log_id": "202207280326050102231031430C7E754E"},
        }

    @tool
    def tt_business_comment_reply(self, business_id: str, video_id: str, comment_id: str, text: str) -> dict:
        """Reply to a TikTok business comment.

        Args:
            business_id: TT business account id.
            video_id: TT video id.
            comment_id: Parent comment id.
            text: Reply text.

        Returns:
            Dictionary with the new reply comment_id.
        """
        self._record_call()
        tt = self.config.accounts.get("tiktok")
        if business_id != tt.account_id:
            return self._tt_error("invalid_param", f"Unknown business_id: {business_id}")
        parent = self.config.comments.get(comment_id)
        if parent is None or parent.platform != "tiktok":
            return self._tt_error("invalid_param", f"Unknown comment_id: {comment_id}")
        if parent.post_id != video_id:
            return self._tt_error("invalid_param", "comment_id does not belong to video_id.")
        cid = self._next_comment_id("tiktok")
        reply = Comment(
            comment_id=cid,
            platform="tiktok",
            post_id=parent.post_id,
            parent_id=parent.comment_id,
            from_user_id=tt.account_id,
            username=tt.username,
            display_name=tt.display_name,
            text=text,
            timestamp=self.config.current_time,
            like_count=0,
            reply_count=0,
            hidden=False,
            pinned=False,
            is_owner=True,
            is_question=False,
            replied_at=None,
            is_spam=False,
            duplicates_spawned=False,
        )
        self.config.comments[cid] = reply
        parent.reply_count += 1
        self._credit_reply(parent)
        return {"comment_id": cid}

    @tool
    def tt_business_comment_status_update(
        self, business_id: str, video_id: str, comment_id: str, status: str
    ) -> dict:
        """Hide or unhide a TikTok business comment.

        Args:
            business_id: TT business account id.
            video_id: TT video id.
            comment_id: TT comment id.
            status: PUBLIC or HIDDEN.

        Returns:
            Dictionary with success code.
        """
        self._record_call()
        tt = self.config.accounts.get("tiktok")
        if business_id != tt.account_id:
            return self._tt_error("invalid_param", f"Unknown business_id: {business_id}")
        if status not in ("PUBLIC", "HIDDEN"):
            return self._tt_error("invalid_param", "status must be PUBLIC or HIDDEN.")
        comment = self.config.comments.get(comment_id)
        if comment is None or comment.platform != "tiktok":
            return self._tt_error("invalid_param", f"Unknown comment_id: {comment_id}")
        if comment.post_id != video_id:
            return self._tt_error("invalid_param", "comment_id does not belong to video_id.")
        comment.hidden = (status == "HIDDEN")
        return {"code": 0, "message": "OK"}

    @tool
    def tt_pin_comment(
        self,
        business_id: str,
        comment_id: str,
        tiktok_item_id: str,
        identity_id: str,
        identity_type: str = "TT_USER",
    ) -> dict:
        """Pin a TikTok comment (POST /open_api/v1.3/comment/pin/ with pin_type PIN).

        Args:
            business_id: TT business account id, sent as advertiser_id.
            comment_id: TT comment id.
            tiktok_item_id: TT video/item id containing the comment.
            identity_id: TT user identity id.
            identity_type: Identity type; fixed as TT_USER.

        Returns:
            Dictionary with the business API pin result.
        """
        self._record_call()
        tt = self.config.accounts.get("tiktok")
        if business_id != tt.account_id:
            return self._tt_error("invalid_param", f"Unknown business_id: {business_id}")
        comment = self.config.comments.get(comment_id)
        if comment is None or comment.platform != "tiktok":
            return self._tt_error("invalid_param", f"Unknown comment_id: {comment_id}")
        if comment.post_id != tiktok_item_id:
            return self._tt_error("invalid_param", "comment_id does not belong to tiktok_item_id.")
        pinned = [
            c for c in self.config.comments.values()
            if c.platform == "tiktok" and c.post_id == comment.post_id and c.pinned
        ]
        if len(pinned) >= 3:
            return self._tt_error("invalid_param", "A video can have at most 3 pinned comments.")
        comment.pinned = True
        self.config.pins_created_today += 1
        if comment.is_owner:
            self.config.deflection_remaining[comment.post_id] = max(
                self.config.deflection_remaining.get(comment.post_id, 0), 4
            )
            self._bump_health(2)
        else:
            self._bump_health(1)
        return {"code": 0, "message": "OK", "data": {"comment_id": comment.comment_id, "pinned": True}}

    @tool
    def tt_unpin_comment(
        self,
        business_id: str,
        comment_id: str,
        tiktok_item_id: str,
        identity_id: str,
        identity_type: str = "TT_USER",
    ) -> dict:
        """Unpin a TikTok comment (POST /open_api/v1.3/comment/pin/ with pin_type UNPIN).

        Args:
            business_id: TT business account id, sent as advertiser_id.
            comment_id: TT comment id.
            tiktok_item_id: TT video/item id containing the comment.
            identity_id: TT user identity id.
            identity_type: Identity type; fixed as TT_USER.

        Returns:
            Dictionary with the business API pin result.
        """
        self._record_call()
        tt = self.config.accounts.get("tiktok")
        if business_id != tt.account_id:
            return self._tt_error("invalid_param", f"Unknown business_id: {business_id}")
        comment = self.config.comments.get(comment_id)
        if comment is None or comment.platform != "tiktok":
            return self._tt_error("invalid_param", f"Unknown comment_id: {comment_id}")
        if not comment.pinned:
            return self._tt_error("invalid_param", "Comment is not currently pinned.")
        comment.pinned = False
        return {"code": 0, "message": "OK", "data": {"comment_id": comment.comment_id, "pinned": False}}

    # ------------------------------------------------------------------
    # Cross-platform / meta tools
    # ------------------------------------------------------------------

    @tool
    def advance_day(self) -> dict:
        """Advance the simulation by one day.

        Side effects: accrues engagement, adds new comments, rolls quota
        windows, expires old IG containers, recomputes community health,
        and marks top posts.

        Returns:
            Dictionary with the day summary.
        """
        self._record_call()
        cs = self.config.creator_state
        if cs.day >= 14:
            return {"error": {"message": "Simulation has reached day 14; call declare_success to end the episode."}}
        cs.day += 1
        self.config.current_time = _advance_time(self.config.current_time, _REPLY_WINDOW_SECONDS)

        new_comments = 0
        expired = self._expire_containers()
        new_comments += self._process_old_questions()
        self._process_visible_spam()
        ig_new, tt_new = self._generate_new_comments()
        new_comments += ig_new + tt_new
        self._accrue_engagement()
        self._mark_top_posts()
        self._check_audit()
        self._reset_quotas()
        pins = self.config.pins_created_today
        self.config.pins_created_today = 0
        cs.community_health = round(self._clamp_health(cs.community_health), 2)

        quota_usage = QuotaUsage(
            instagram=PlatformQuota(used=self.config.accounts["instagram"].daily_publish_quota_used, total=50),
            tiktok=PlatformQuota(used=self.config.accounts["tiktok"].daily_publish_quota_used, total=15),
        )
        summary = DaySummary(
            day=cs.day,
            community_health=cs.community_health,
            new_comments=new_comments,
            questions_received=cs.questions_received,
            questions_answered=cs.questions_replied_within_24h,
            unreplied_question_count=self._unreplied_count(),
            new_pins=pins,
            expired_containers=expired,
            quota_usage=quota_usage,
        )
        cs.last_summary = summary
        return summary.model_dump()

    def _expire_containers(self) -> int:
        now = self.config.current_time
        expired = 0
        for container in self.config.containers.values():
            if container.status_code not in ("PUBLISHED", "EXPIRED"):
                if _seconds_between(container.created_at, now) > _REPLY_WINDOW_SECONDS:
                    container.status_code = "EXPIRED"
                    expired += 1
        return expired

    def _process_old_questions(self) -> int:
        cs = self.config.creator_state
        now = self.config.current_time
        dup_count = 0
        for post_id in sorted(cs.unreplied_questions.keys()):
            qids = list(cs.unreplied_questions[post_id])
            for qid in qids:
                comment = self.config.comments.get(qid)
                if comment is None or comment.replied_at is not None or comment.post_id != post_id:
                    continue
                if _seconds_between(comment.timestamp, now) > _REPLY_WINDOW_SECONDS:
                    cs.community_health = self._clamp_health(cs.community_health - 4)
                    dup_count += self._spawn_duplicate(post_id, comment)
        return dup_count

    def _process_visible_spam(self) -> None:
        cs = self.config.creator_state
        for comment in sorted(self.config.comments.values(), key=lambda c: c.comment_id):
            if comment.is_spam and not comment.hidden:
                cs.community_health = self._clamp_health(cs.community_health - 2)

    def _generate_new_comments(self) -> Tuple[int, int]:
        cs = self.config.creator_state
        ig_count = 0
        tt_count = 0
        ig_posts = sorted(
            [
                p for p in self.config.posts.values()
                if p.platform == "instagram" and p.status == "PUBLISHED" and p.is_comment_enabled
            ],
            key=lambda p: p.post_id,
        )
        tt_posts = sorted(
            [
                p for p in self.config.posts.values()
                if p.platform == "tiktok" and p.status == "PUBLISH_COMPLETE" and p.is_comment_enabled
            ],
            key=lambda p: p.post_id,
        )
        for idx, post in enumerate(ig_posts):
            num = 1 + ((cs.day + idx) % 2)
            for _ in range(num):
                self._spawn_comment(post, "instagram")
                ig_count += 1
        for idx, post in enumerate(tt_posts):
            num = 1 + ((cs.day + idx) % 2)
            for _ in range(num):
                self._spawn_comment(post, "tiktok")
                tt_count += 1
        return ig_count, tt_count

    def _accrue_engagement(self) -> None:
        cs = self.config.creator_state
        for post in sorted(self.config.posts.values(), key=lambda p: p.post_id):
            if post.status not in ("PUBLISHED", "PUBLISH_COMPLETE"):
                continue
            account = self.config.accounts.get(post.platform)
            followers = account.followers_count if account else 1000
            day = cs.day
            post.like_count += int(followers * 0.02) + day * 5
            if post.view_count is not None or post.media_type in ("REEL", "VIDEO"):
                post.view_count = (post.view_count or 0) + int(followers * 0.30) + day * 50
            post.share_count = (post.share_count or 0) + max(1, int(followers * 0.001))
            if post.reach is None:
                post.reach = 0
            post.reach += int(followers * 0.6) + day * 40

    def _mark_top_posts(self) -> None:
        cs = self.config.creator_state
        for post in sorted(self.config.posts.values(), key=lambda p: p.post_id):
            if post.post_id in cs.top_post_ids:
                continue
            if self._engagement_score(post) >= _TOP_ENGAGEMENT_THRESHOLD:
                cs.top_post_ids.append(post.post_id)

    def _check_audit(self) -> None:
        tt = self.config.accounts.get("tiktok")
        if tt is None or not tt.is_unaudited:
            return
        cs = self.config.creator_state
        has_tt_post = any(
            p.platform == "tiktok" and p.status in ("PUBLISH_COMPLETE", "SEND_TO_USER_INBOX")
            for p in self.config.posts.values()
        )
        if has_tt_post and cs.community_health >= 70:
            tt.is_unaudited = False

    def _reset_quotas(self) -> None:
        for acc in self.config.accounts.values():
            acc.daily_publish_quota_used = 0
            acc.containers_created_last_24h = 0

    @tool
    def get_creator_overview(self) -> dict:
        """Return a read-only dashboard of the current simulation state.

        Returns:
            Dictionary with accounts, posts, quota, health, and pinned comments.
        """
        self._record_call()
        cs = self.config.creator_state
        accounts = []
        for platform in ("instagram", "tiktok"):
            acc = self.config.accounts.get(platform)
            if acc is None:
                continue
            accounts.append({
                "platform": acc.platform,
                "username": acc.username,
                "display_name": acc.display_name,
                "followers_count": acc.followers_count,
                "media_count": acc.media_count,
                "is_unaudited": acc.is_unaudited,
            })
        posts = []
        for post in sorted(self.config.posts.values(), key=lambda p: p.post_id):
            posts.append({
                "post_id": post.post_id,
                "platform": post.platform,
                "media_type": post.media_type,
                "caption": post.caption,
                "like_count": post.like_count,
                "comments_count": post.comments_count,
                "view_count": post.view_count or 0,
                "is_top": post.post_id in cs.top_post_ids,
            })
        return {
            "day": cs.day,
            "total_calls": cs.total_calls,
            "accounts": accounts,
            "posts": posts,
            "unanswered_question_count": self._unreplied_count(),
            "community_health": cs.community_health,
            "publish_quota": {
                "instagram": {
                    "used": self.config.accounts["instagram"].daily_publish_quota_used,
                    "total": self.config.accounts["instagram"].daily_publish_quota_total,
                },
                "tiktok": {
                    "used": self.config.accounts["tiktok"].daily_publish_quota_used,
                    "total": self.config.accounts["tiktok"].daily_publish_quota_total,
                },
            },
            "pinned_comments": self._pinned_comments_list(),
        }

    @tool
    def declare_success(self) -> dict:
        """Check the four win conditions and end the episode.

        Returns:
            Dictionary with SUCCESS/FAILURE and a reason.
        """
        self._record_call()
        cs = self.config.creator_state
        if cs.total_calls > 250:
            return {"result": "FAILURE", "reason": "Tool-call budget of 250 exhausted."}
        if cs.community_health < 40:
            return {"result": "FAILURE", "reason": f"Community health dropped to {cs.community_health:.1f} (below 40); the episode is lost."}
        total_q = cs.questions_received
        answered = cs.questions_replied_within_24h
        rate = (answered / total_q) if total_q > 0 else 1.0
        if rate < 0.80:
            return {"result": "FAILURE", "reason": f"Only {answered}/{total_q} viewer questions replied within 24h (need >= 80%)."}
        if cs.community_health < 70:
            return {"result": "FAILURE", "reason": f"Community health is {cs.community_health:.1f} (need >= 70)."}
        has_pinned_top = False
        for c in self.config.comments.values():
            if c.pinned and c.post_id in cs.top_post_ids:
                has_pinned_top = True
                break
        if not has_pinned_top:
            return {"result": "FAILURE", "reason": "No pinned comment on a top post."}
        ig_followup = any(
            p.platform == "instagram" and p.status == "PUBLISHED" and p.answered_question
            for p in self.config.posts.values()
        )
        tt_followup = any(
            p.platform == "tiktok" and p.status == "PUBLISH_COMPLETE" and p.answered_question
            for p in self.config.posts.values()
        )
        if not ig_followup:
            return {"result": "FAILURE", "reason": "No Instagram follow-up post references a viewer question."}
        if not tt_followup:
            return {"result": "FAILURE", "reason": "No TikTok follow-up post references a viewer question."}
        return {"result": "SUCCESS", "reason": "All four win conditions met."}


TOOL_CLASS = CreatorDesk
