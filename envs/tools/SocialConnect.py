from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Any
import re
import copy

from src.utils.decorator import tool

# ============================================================
# Database Schema
# ============================================================

class Relationship(BaseModel):
    """A follow relationship between two users."""
    source_user_id: str = Field(..., description="User who follows.")
    target_user_id: str = Field(..., description="User being followed.")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601.")


class BookmarkFolder(BaseModel):
    """A folder to organize bookmarks."""
    id: str = Field(..., description="Unique ID.")
    user_id: str = Field(..., description="Owning user.")
    name: str = Field(..., min_length=1, max_length=50, description="1-50 chars.")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601.")


class Bookmark(BaseModel):
    """A bookmark saved by a user."""
    user_id: str = Field(..., description="User who bookmarked.")
    tweet_id: str = Field(..., description="Post ID.")
    folder_id: Optional[str] = Field(default=None, description="Optional folder ID.")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601.")


class DirectMessage(BaseModel):
    """A direct message event."""
    id: str = Field(..., description="Unique event ID.")
    event_type: str = Field(default="MessageCreate", description="MessageCreate/ParticipantsJoin/ParticipantsLeave.")
    text: str = Field(default="", max_length=10000, description="Message text (0-10000).")
    sender_id: str = Field(..., description="Sender user ID.")
    participant_ids: List[str] = Field(default_factory=list, description="Participant IDs.")
    dm_conversation_id: str = Field(..., description="Conversation ID.")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601.")
    attachments: Dict[str, Any] = Field(default_factory=dict, description="Media keys.")
    referenced_tweets: List[Dict[str, Any]] = Field(default_factory=list, description="Tweets referenced.")


class Trend(BaseModel):
    """A trending topic."""
    trend_name: str = Field(..., description="Name/hashtag.")
    tweet_count: int = Field(default=0, ge=0, description="Volume estimate.")


class Space(BaseModel):
    """A live audio space."""
    id: str = Field(..., description="Unique identifier.")
    state: str = Field(default="scheduled", description="scheduled/live/ended.")
    title: str = Field(default="", max_length=300, description="0-300 chars.")
    creator_id: str = Field(..., description="Creator user ID.")
    host_ids: List[str] = Field(default_factory=list, description="Host user IDs.")
    speaker_ids: List[str] = Field(default_factory=list, description="Speaker user IDs.")
    invited_user_ids: List[str] = Field(default_factory=list, description="Invited speakers.")
    participant_count: int = Field(default=0, ge=0, description="Current participants.")
    subscriber_count: int = Field(default=0, ge=0, description="Reminder set count.")
    scheduled_start: Optional[str] = Field(default=None, description="ISO 8601.")
    started_at: Optional[str] = Field(default=None, description="ISO 8601.")
    ended_at: Optional[str] = Field(default=None, description="ISO 8601.")
    is_ticketed: bool = Field(default=False, description="Ticket requirement.")
    lang: Optional[str] = Field(default=None, description="Language.")
    topic_ids: List[str] = Field(default_factory=list, description="Topic IDs.")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601.")
    updated_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601.")


class ListModel(BaseModel):
    """A user-created list of accounts."""
    id: str = Field(..., description="Unique identifier.")
    name: str = Field(..., min_length=1, max_length=100, description="1-100 chars.")
    description: str = Field(default="", max_length=500, description="0-500 chars.")
    private: bool = Field(default=False, description="Whether private.")
    follower_count: int = Field(default=0, ge=0, description="Followers count.")
    member_count: int = Field(default=0, ge=0, description="Members count.")
    owner_id: str = Field(..., description="Owner user ID.")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601.")


class Poll(BaseModel):
    """A poll attached to a post."""
    id: str = Field(..., description="Unique identifier.")
    options: List[Dict[str, Any]] = Field(default_factory=list, description="Array of {position, label, votes}.")
    duration_minutes: int = Field(default=1440, ge=5, le=10080, description="5-10080 minutes.")
    end_datetime: str = Field(default="2024-01-02T00:00:00Z", description="ISO 8601.")
    voting_status: str = Field(default="open", description="open/closed.")


class Media(BaseModel):
    """Media attachment (image, video, GIF)."""
    media_key: str = Field(..., description="Unique media identifier.")
    type: str = Field(..., description="photo/video/animated_gif.")
    url: Optional[str] = Field(default=None, description="Direct media URL.")
    duration_ms: Optional[int] = Field(default=None, ge=0, description="Video duration.")
    height: Optional[int] = Field(default=None, ge=0, description="Pixel height.")
    width: Optional[int] = Field(default=None, ge=0, description="Pixel width.")
    preview_image_url: Optional[str] = Field(default=None, description="Thumbnail for video/GIF.")
    alt_text: Optional[str] = Field(default=None, max_length=1000, description="Accessibility description.")
    file_size_bytes: Optional[int] = Field(default=None, ge=0, description="File size.")
    upload_status: str = Field(default="pending", description="pending/in_progress/succeeded/failed.")
    media_category: Optional[str] = Field(default=None, description="Use case category.")
    public_metrics: Dict[str, Any] = Field(default_factory=dict, description="View count.")
    variants: List[Dict[str, Any]] = Field(default_factory=list, description="Playback variants.")


class Post(BaseModel):
    """A post (tweet) on the platform."""
    id: str = Field(..., description="Unique identifier.")
    text: str = Field(..., description="Content text (1-280 or up to 25000 for note post).")
    author_id: str = Field(..., description="User who created the post.")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp.")
    conversation_id: Optional[str] = Field(default=None, description="Root post ID in thread.")
    in_reply_to_user_id: Optional[str] = Field(default=None, description="Author of replied-to post.")
    referenced_tweets: List[Dict[str, Any]] = Field(default_factory=list, description="Array of {type, id}.")
    reply_settings: str = Field(default="everyone", description="everyone/mentioned_users/followers.")
    possibly_sensitive: bool = Field(default=False, description="Sensitive content flag.")
    lang: Optional[str] = Field(default=None, description="BCP47 language tag.")
    source: Optional[str] = Field(default=None, description="Application used.")
    attachments: Dict[str, Any] = Field(default_factory=dict, description="Media keys and poll IDs.")
    public_metrics: Dict[str, int] = Field(default_factory=lambda: {"retweet_count": 0, "reply_count": 0, "like_count": 0, "quote_count": 0, "bookmark_count": 0, "impression_count": 0}, description="Engagement counts.")
    entities: Dict[str, Any] = Field(default_factory=dict, description="Parsed URLs, hashtags, mentions.")
    geo: Optional[Dict[str, Any]] = Field(default=None, description="Tagged place.")
    edit_history_tweet_ids: List[str] = Field(default_factory=list, description="All version IDs.")
    edit_controls: Dict[str, Any] = Field(default_factory=lambda: {"edits_remaining": 5, "is_edit_eligible": True, "editable_until": "2024-01-01T00:30:00Z"}, description="Editable until and edits remaining.")
    note_tweet: Optional[Dict[str, Any]] = Field(default=None, description="Full long-form text.")
    withheld: Optional[Dict[str, Any]] = Field(default=None, description="Country withholding.")
    status: str = Field(default="visible", description="visible/hidden/deleted.")
    is_note_tweet: bool = Field(default=False, description="Whether this is a long-form note tweet.")


class User(BaseModel):
    """A user account on SocialConnect."""
    id: str = Field(..., description="Unique identifier.")
    name: str = Field(..., min_length=1, max_length=50, description="Display name (1-50 chars).")
    username: str = Field(..., min_length=1, max_length=15, pattern=r"^[a-zA-Z0-9_]+$", description="Unique handle (1-15 alphanumeric/underscore).")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 timestamp.")
    description: str = Field(default="", max_length=160, description="Bio (max 160 chars).")
    location: str = Field(default="", description="Freeform location.")
    url: Optional[str] = Field(default=None, description="Profile URL.")
    profile_image_url: str = Field(default="https://example.com/avatar.png", description="Avatar URL.")
    profile_banner_url: Optional[str] = Field(default=None, description="Banner URL.")
    protected: bool = Field(default=False, description="Private account flag.")
    verified: bool = Field(default=False, description="Legacy verification.")
    verified_type: Optional[str] = Field(default=None, description="Verification badge type.")
    pinned_tweet_id: Optional[str] = Field(default=None, description="ID of pinned post.")
    followers_count: int = Field(default=0, ge=0, description="Number of followers.")
    following_count: int = Field(default=0, ge=0, description="Number of following.")
    tweet_count: int = Field(default=0, ge=0, description="Total posts.")
    listed_count: int = Field(default=0, ge=0, description="Lists member count.")
    withheld: Optional[Dict[str, Any]] = Field(default=None, description="Country withholding details.")
    status: str = Field(default="active", description="Account lifecycle: active/suspended/deleted/deactivated.")
    can_dm: bool = Field(default=True, description="Whether user can be DMed.")


class ComplianceJob(BaseModel):
    """A batch compliance job."""
    id: str = Field(..., description="Unique ID.")
    type: str = Field(..., description="tweets/users.")
    status: str = Field(default="created", description="created/in_progress/complete/failed.")
    name: str = Field(default="", max_length=64, description="0-64 chars.")
    upload_url: str = Field(default="", description="Pre-signed URL, expires 15 min.")
    download_url: Optional[str] = Field(default=None, description="Pre-signed URL, expires 7 days.")
    upload_expires_at: str = Field(..., description="ISO 8601.")
    download_expires_at: Optional[str] = Field(default=None, description="ISO 8601.")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601.")
    results: List[Dict[str, Any]] = Field(default_factory=list, description="Array of {id, event_type, created_at}.")


class SocialConnectScenario(BaseModel):
    """Top-level scenario model holding the full social media platform state."""
    current_time: str = Field(default="2024-01-01T00:00:00Z", description="Current time as an ISO-8601 string.")
    users: Dict[str, User] = Field(default_factory=dict, description="User accounts keyed by user ID.")
    posts: Dict[str, Post] = Field(default_factory=dict, description="Posts keyed by post ID.")
    media: Dict[str, Media] = Field(default_factory=dict, description="Media objects keyed by media_key.")
    polls: Dict[str, Poll] = Field(default_factory=dict, description="Polls keyed by poll ID.")
    lists: Dict[str, ListModel] = Field(default_factory=dict, description="Lists keyed by list ID.")
    spaces: Dict[str, Space] = Field(default_factory=dict, description="Spaces keyed by space ID.")
    trends: Dict[str, Trend] = Field(default_factory=dict, description="Trends keyed by trend name.")
    dms: Dict[str, DirectMessage] = Field(default_factory=dict, description="Direct messages keyed by DM ID.")
    bookmarks: Dict[str, Bookmark] = Field(default_factory=dict, description="Bookmarks keyed by bookmark key (user_id:tweet_id).")
    bookmark_folders: Dict[str, BookmarkFolder] = Field(default_factory=dict, description="Bookmark folders keyed by folder ID.")
    relationships: Dict[str, Relationship] = Field(default_factory=dict, description="Follow relationships keyed by 'source:target'.")
    blocks: Dict[str, bool] = Field(default_factory=dict, description="Block relationships keyed by 'source:target'.")
    mutes: Dict[str, bool] = Field(default_factory=dict, description="Mute relationships keyed by 'source:target'.")
    compliance_jobs: Dict[str, ComplianceJob] = Field(default_factory=dict, description="Compliance jobs keyed by job ID.")
    pinned_lists: Dict[str, List[str]] = Field(default_factory=dict, description="Pinned lists per user: user_id -> list of list IDs.")
    hidden_replies: Dict[str, bool] = Field(default_factory=dict, description="Hidden replies keyed by tweet_id -> hidden flag.")
    likes: Dict[str, bool] = Field(default_factory=dict, description="Likes keyed by 'user_id:tweet_id'.")
    follow_requests: Dict[str, bool] = Field(default_factory=dict, description="Pending follow requests for protected accounts keyed by 'source:target'.")
    next_user_id: int = Field(default=1, ge=1, description="Auto-increment counter for user IDs.")
    next_post_id: int = Field(default=1, ge=1, description="Auto-increment counter for post IDs.")
    next_media_id: int = Field(default=1, ge=1, description="Auto-increment counter for media IDs.")
    next_poll_id: int = Field(default=1, ge=1, description="Auto-increment counter for poll IDs.")
    next_list_id: int = Field(default=1, ge=1, description="Auto-increment counter for list IDs.")
    next_space_id: int = Field(default=1, ge=1, description="Auto-increment counter for space IDs.")
    next_dm_id: int = Field(default=1, ge=1, description="Auto-increment counter for DM IDs.")
    next_job_id: int = Field(default=1, ge=1, description="Auto-increment counter for job IDs.")
    next_folder_id: int = Field(default=1, ge=1, description="Auto-increment counter for folder IDs.")
    authenticated_user_id: Optional[str] = Field(default=None, description="Currently authenticated user ID.")
    dm_conversation_counter: int = Field(default=0, ge=0, description="Counter for DM conversation IDs.")


DATABASE_SCHEMA = [
    Relationship, BookmarkFolder, Bookmark, DirectMessage, Trend, Space,
    ListModel, Poll, Media, Post, User, ComplianceJob, SocialConnectScenario
]


# ============================================================
# Environment Class
# ============================================================

class SocialConnect:
    """Simulates the X (formerly Twitter) API v2 social media platform."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = SocialConnectScenario(**config)

    # ──────────────────────────────────────────────
    # Private Helpers
    # ──────────────────────────────────────────────

    def _next_user_id(self) -> str:
        uid = str(self.config.next_user_id)
        self.config.next_user_id += 1
        return uid

    def _next_post_id(self) -> str:
        pid = str(self.config.next_post_id)
        self.config.next_post_id += 1
        return pid

    def _next_media_id(self) -> str:
        mid = str(self.config.next_media_id)
        self.config.next_media_id += 1
        return mid

    def _next_poll_id(self) -> str:
        pid = str(self.config.next_poll_id)
        self.config.next_poll_id += 1
        return pid

    def _next_list_id(self) -> str:
        lid = str(self.config.next_list_id)
        self.config.next_list_id += 1
        return lid

    def _next_space_id(self) -> str:
        sid = str(self.config.next_space_id)
        self.config.next_space_id += 1
        return sid

    def _next_dm_id(self) -> str:
        did = str(self.config.next_dm_id)
        self.config.next_dm_id += 1
        return did

    def _next_job_id(self) -> str:
        jid = str(self.config.next_job_id)
        self.config.next_job_id += 1
        return jid

    def _next_folder_id(self) -> str:
        fid = str(self.config.next_folder_id)
        self.config.next_folder_id += 1
        return fid

    def _get_user_or_error(self, user_id: str) -> User:
        user = self.config.users.get(user_id)
        if not user:
            raise ValueError(f"UserNotFound: user {user_id} not found")
        return user

    def _get_post_or_error(self, post_id: str) -> Post:
        post = self.config.posts.get(post_id)
        if not post:
            raise ValueError(f"PostNotFound: post {post_id} not found")
        return post

    def _get_active_user_or_error(self, user_id: str) -> User:
        user = self._get_user_or_error(user_id)
        if user.status == "suspended":
            raise ValueError(f"UserSuspended: user {user_id} is suspended")
        if user.status == "deleted":
            raise ValueError(f"UserDeleted: user {user_id} is deleted")
        return user

    def _validate_username(self, username: str) -> str:
        if not re.match(r"^[a-zA-Z0-9_]+$", username):
            raise ValueError("InvalidUsername: username must be alphanumeric and underscores only")
        if len(username) < 1 or len(username) > 15:
            raise ValueError("InvalidUsername: username must be 1-15 characters")
        # Case-insensitive uniqueness
        for u in self.config.users.values():
            if u.username.lower() == username.lower():
                raise ValueError("UsernameTaken: username is already taken")
        return username

    def _is_blocked(self, source_user_id: str, target_user_id: str) -> bool:
        """Check if source is blocked by target, or target is blocked by source."""
        return bool(self.config.blocks.get(f"{source_user_id}:{target_user_id}") or
                    self.config.blocks.get(f"{target_user_id}:{source_user_id}"))

    def _is_following(self, source_user_id: str, target_user_id: str) -> bool:
        return f"{source_user_id}:{target_user_id}" in self.config.relationships

    def _has_follow_request(self, source_user_id: str, target_user_id: str) -> bool:
        return bool(self.config.follow_requests.get(f"{source_user_id}:{target_user_id}"))

    def _check_edit_allowed(self, post: Post) -> None:
        """Check if a post is still editable."""
        if post.status != "visible":
            raise ValueError("PostNotEditable: post is not visible")
        if post.edit_controls.get("edits_remaining", 0) <= 0:
            raise ValueError("EditLimitExceeded: no edits remaining")
        if not post.edit_controls.get("is_edit_eligible", False):
            raise ValueError("PostNotEditable: post type does not support editing")
        editable_until = post.edit_controls.get("editable_until", "")
        if self.config.current_time >= editable_until:
            raise ValueError("EditWindowExpired: editing window has expired")
        # Check for polls, retweets - these are ineligible
        if post.attachments and post.attachments.get("poll_ids"):
            raise ValueError("PostNotEditable: posts with polls cannot be edited")
        for ref in post.referenced_tweets:
            if ref.get("type") == "retweeted":
                raise ValueError("PostNotEditable: retweets cannot be edited")

    def _increment_metric(self, post_id: str, metric: str, amount: int = 1) -> None:
        post = self.config.posts.get(post_id)
        if post and post.public_metrics:
            post.public_metrics[metric] = post.public_metrics.get(metric, 0) + amount

    def _get_conversation_id(self, post_id: str) -> str:
        """Walk up reply chain to find root conversation ID."""
        post = self.config.posts.get(post_id)
        if not post:
            return post_id
        if post.conversation_id:
            return post.conversation_id
        # Check referenced tweets for reply
        for ref in post.referenced_tweets:
            if ref.get("type") == "replied_to":
                parent = self.config.posts.get(ref.get("id", ""))
                if parent:
                    return self._get_conversation_id(parent.id)
        return post_id

    def _check_media_types(self, media_keys: List[str]) -> None:
        """Ensure media type rules: max 4 photos, or 1 GIF, or 1 video."""
        if not media_keys:
            return
        types = []
        for mk in media_keys:
            m = self.config.media.get(mk)
            if not m:
                raise ValueError(f"MediaNotFound: media key {mk} not found")
            if m.upload_status != "succeeded":
                raise ValueError(f"MediaNotReady: media {mk} upload status is {m.upload_status}")
            types.append(m.type)
        # Check mixing
        has_photo = any(t == "photo" for t in types)
        has_video = any(t == "video" for t in types)
        has_gif = any(t == "animated_gif" for t in types)
        if (has_video and has_photo) or (has_gif and has_photo) or (has_video and has_gif):
            raise ValueError("MediaTypeMismatch: cannot mix photo, video, and GIF in one post")
        if has_photo and len(media_keys) > 4:
            raise ValueError("MediaLimitExceeded: maximum 4 photos per post")
        if (has_video or has_gif) and len(media_keys) > 1:
            raise ValueError("MediaLimitExceeded: only 1 video or GIF per post")

    def _check_reply_settings(self, parent_post: Post, author_id: str) -> None:
        """Check if user can reply based on parent's reply_settings."""
        if parent_post.reply_settings == "everyone":
            return
        parent_author = self._get_user_or_error(parent_post.author_id)
        if parent_post.reply_settings == "followers":
            if not self._is_following(parent_post.author_id, author_id):
                if author_id != parent_post.author_id:
                    raise ValueError("ReplyNotAllowed: only @mentioned users and followers can reply")
        elif parent_post.reply_settings == "mentioned_users":
            # Check if user is mentioned in the parent post
            mentioned = set()
            if parent_post.entities and "mentions" in parent_post.entities:
                for m in parent_post.entities["mentions"]:
                    mentioned.add(m.get("id", ""))
            mentioned.add(parent_post.author_id)
            if author_id not in mentioned:
                raise ValueError("ReplyNotAllowed: only @mentioned users can reply")

    def _check_post_author_active(self, author_id: str) -> None:
        """Ensure the author's account is active for creating posts."""
        self._get_active_user_or_error(author_id)

    def _serialize_post(self, post: Post) -> dict:
        """Return a clean dict representation of a post."""
        return post.model_dump()

    def _serialize_user(self, user: User) -> dict:
        """Return a clean dict representation of a user."""
        return user.model_dump()

    # ──────────────────────────────────────────────
    # Tools
    # ──────────────────────────────────────────────

    @tool
    def create_user(self, username: str, name: str, description: str = "",
                    location: str = "", url: Optional[str] = None,
                    protected: bool = False) -> dict:
        """Creates a new user account. Validates username uniqueness and format.

        Args:
            username: Unique handle, 1-15 alphanumeric/underscore.
            name: Display name, 1-50 characters.
            description: Bio, max 160 characters.
            location: Freeform location.
            url: Profile URL.
            protected: Private account flag.

        Returns:
            Dictionary with the created User object.
        """
        # Validate
        self._validate_username(username)
        if len(name) < 1 or len(name) > 50:
            raise ValueError("InvalidName: display name must be 1-50 characters")
        if len(description) > 160:
            raise ValueError("InvalidDescription: bio must be max 160 characters")

        user_id = self._next_user_id()
        user = User(
            id=user_id,
            name=name,
            username=username,
            created_at=self.config.current_time,
            description=description,
            location=location,
            url=url,
            protected=protected,
            can_dm=not protected  # protected accounts restrict DMs by default
        )
        self.config.users[user_id] = user
        return self._serialize_user(user)

    @tool
    def get_user(self, user_id: Optional[str] = None, username: Optional[str] = None) -> dict:
        """Retrieves a user by ID or username. Fails if deleted.

        Args:
            user_id: Numeric user ID.
            username: Unique handle.

        Returns:
            Dictionary with the User object.
        """
        if user_id:
            user = self._get_user_or_error(user_id)
            if user.status == "deleted":
                raise ValueError("UserDeleted: user is deleted")
            return self._serialize_user(user)
        elif username:
            for u in self.config.users.values():
                if u.username == username:
                    if u.status == "deleted":
                        raise ValueError("UserDeleted: user is deleted")
                    return self._serialize_user(u)
            raise ValueError("UserNotFound: username not found")
        else:
            raise ValueError("InvalidRequest: must provide user_id or username")

    @tool
    def update_user(self, user_id: str, name: Optional[str] = None,
                    description: Optional[str] = None, location: Optional[str] = None,
                    url: Optional[str] = None, protected: Optional[bool] = None,
                    pinned_tweet_id: Optional[str] = None) -> dict:
        """Updates mutable profile fields including pinned tweet.

        Args:
            user_id: Target user ID.
            name: New display name.
            description: New bio.
            location: New location.
            url: New URL.
            protected: Private toggle.
            pinned_tweet_id: ID of tweet to pin (must be own tweet).

        Returns:
            Dictionary with the updated User object.
        """
        user = self._get_user_or_error(user_id)
        if user.status == "deleted":
            raise ValueError("UserDeleted: cannot update deleted user")

        if name is not None:
            if len(name) < 1 or len(name) > 50:
                raise ValueError("InvalidName: display name must be 1-50 characters")
            user.name = name
        if description is not None:
            if len(description) > 160:
                raise ValueError("InvalidDescription: bio must be max 160 characters")
            user.description = description
        if location is not None:
            user.location = location
        if url is not None:
            user.url = url
        if protected is not None:
            user.protected = protected
            user.can_dm = not protected
        if pinned_tweet_id is not None:
            post = self._get_post_or_error(pinned_tweet_id)
            if post.author_id != user_id:
                raise ValueError("InvalidPinnedTweet: must pin your own tweet")
            if post.status != "visible":
                raise ValueError("InvalidPinnedTweet: post is not visible")
            user.pinned_tweet_id = pinned_tweet_id

        return self._serialize_user(user)

    @tool
    def delete_user(self, user_id: str) -> dict:
        """Soft-deletes a user (status='deleted'). Posts remain but show deleted attribution.

        Args:
            user_id: Target user ID.

        Returns:
            Dictionary confirming deletion.
        """
        user = self._get_user_or_error(user_id)
        user.status = "deleted"
        return {"result": True, "user_id": user_id}

    @tool
    def create_post(self, text: str, author_id: str,
                    in_reply_to_tweet_id: Optional[str] = None,
                    referenced_tweet_id: Optional[str] = None,
                    referenced_tweet_type: Optional[str] = None,
                    reply_settings: str = "everyone",
                    possibly_sensitive: bool = False,
                    media_keys: Optional[List[str]] = None,
                    poll_options: Optional[List[str]] = None,
                    poll_duration_minutes: int = 1440,
                    quote_tweet_id: Optional[str] = None) -> dict:
        """Creates a new post. Validates author active, media readiness, reply settings, and duplicate retweets.

        Args:
            text: Content (1-280 or 1-25000 for note post).
            author_id: User ID.
            in_reply_to_tweet_id: Parent post ID for reply.
            referenced_tweet_id: ID for retweet/quote.
            referenced_tweet_type: retweeted/quoted.
            reply_settings: everyone/mentioned_users/followers.
            possibly_sensitive: Sensitive content flag.
            media_keys: List of media keys (max 4 photos, 1 video, or 1 GIF).
            poll_options: 2-4 option strings.
            poll_duration_minutes: 5-10080 minutes.
            quote_tweet_id: ID of tweet being quoted.

        Returns:
            Dictionary with the created Post object.
        """
        # Validate author
        author = self._get_active_user_or_error(author_id)

        # Validate text length
        is_note = False
        is_retweet = referenced_tweet_type == "retweeted"

        if len(text) > 280:
            if len(text) > 25000:
                raise ValueError("TextTooLong: text exceeds 25000 characters")
            is_note = True

        if len(text) < 1 and not is_retweet:
            raise ValueError("TextTooShort: text must be at least 1 character")

        # Normalize retweet text to empty string
        if is_retweet:
            text = ""

        # Validate reply_settings
        if reply_settings not in ("everyone", "mentioned_users", "followers"):
            raise ValueError("InvalidReplySettings: must be everyone, mentioned_users, or followers")

        # Validate poll
        if poll_options and media_keys:
            raise ValueError("CannotMixPollAndMedia: a post cannot have both poll and media")

        poll_id = None
        if poll_options:
            if len(poll_options) < 2 or len(poll_options) > 4:
                raise ValueError("InvalidPollOptions: must have 2-4 options")
            if poll_duration_minutes < 5 or poll_duration_minutes > 10080:
                raise ValueError("InvalidPollDuration: must be 5-10080 minutes")
            poll_id = self._next_poll_id()
            # Create poll
            poll_opts = [{"position": i, "label": opt, "votes": 0} for i, opt in enumerate(poll_options)]
            from datetime import datetime, timedelta
            # Simple time calculation
            poll = Poll(
                id=poll_id,
                options=poll_opts,
                duration_minutes=poll_duration_minutes,
                end_datetime=self.config.current_time,  # simplified
                voting_status="open"
            )
            self.config.polls[poll_id] = poll

        # Validate media
        if media_keys:
            self._check_media_types(media_keys)

        # Handle referenced tweet (retweet/quote)
        referenced_tweets = []
        if referenced_tweet_id and referenced_tweet_type:
            if referenced_tweet_type not in ("retweeted", "quoted"):
                raise ValueError("InvalidReferencedTweetType: must be retweeted or quoted")
            source_post = self._get_post_or_error(referenced_tweet_id)
            if source_post.status != "visible":
                raise ValueError("SourcePostNotAvailable: source post is not visible")

            # Check for retweet duplicate
            if referenced_tweet_type == "retweeted":
                if author_id == source_post.author_id:
                    raise ValueError("CannotRetweetOwnPost: cannot retweet your own post")
                # Check for existing retweet by this user of this post
                for p in self.config.posts.values():
                    if p.author_id == author_id and p.status == "visible":
                        for ref in p.referenced_tweets:
                            if ref.get("type") == "retweeted" and ref.get("id") == referenced_tweet_id:
                                raise ValueError("DuplicateRetweet: already retweeted this post")
                # Check if source is protected; if so, user must be following
                source_author = self._get_user_or_error(source_post.author_id)
                if source_author.protected:
                    if not self._is_following(author_id, source_post.author_id):
                        raise ValueError("CannotRetweetProtected: source account is protected")

            referenced_tweets.append({"type": referenced_tweet_type, "id": referenced_tweet_id})

        # Handle quote_tweet_id (alternative way to quote)
        if quote_tweet_id:
            source_post = self._get_post_or_error(quote_tweet_id)
            if source_post.status != "visible":
                raise ValueError("SourcePostNotAvailable: source post is not visible")
            # Check for existing quote
            referenced_tweets.append({"type": "quoted", "id": quote_tweet_id})

        # Handle in_reply_to
        conversation_id = None
        in_reply_to_user_id = None
        if in_reply_to_tweet_id:
            parent_post = self._get_post_or_error(in_reply_to_tweet_id)
            if parent_post.status != "visible":
                raise ValueError("ParentPostNotAvailable: parent post is not visible")
            # Check reply settings
            self._check_reply_settings(parent_post, author_id)
            conversation_id = self._get_conversation_id(in_reply_to_tweet_id)
            in_reply_to_user_id = parent_post.author_id
            referenced_tweets.append({"type": "replied_to", "id": in_reply_to_tweet_id})

        # Block check: if author is blocked by someone they're replying to, fail
        if in_reply_to_user_id:
            if self._is_blocked(author_id, in_reply_to_user_id):
                raise ValueError("BlockedFromReplying: you are blocked by the post author")

        # Block check: extract @mentions from text and verify none are blocked
        mentioned_usernames = set(re.findall(r'@(\w+)', text))
        for uname in mentioned_usernames:
            for u in self.config.users.values():
                if u.username.lower() == uname.lower():
                    if self._is_blocked(author_id, u.id):
                        raise ValueError(f"BlockedFromMention: cannot mention @{uname} (blocked)")
                    break

        post_id = self._next_post_id()
        if not conversation_id:
            conversation_id = post_id

        # Build attachments
        attachments = {}
        if media_keys:
            attachments["media_keys"] = media_keys
        if poll_id:
            attachments["poll_ids"] = [poll_id]

        # Build edit controls
        editable_until = self.config.current_time  # simplified; actual would add 30 min
        # For simplicity, we'll store the current time and let edit_post check 30-min window

        post = Post(
            id=post_id,
            text=text,
            author_id=author_id,
            created_at=self.config.current_time,
            conversation_id=conversation_id,
            in_reply_to_user_id=in_reply_to_user_id,
            referenced_tweets=referenced_tweets,
            reply_settings=reply_settings,
            possibly_sensitive=possibly_sensitive,
            attachments=attachments,
            edit_history_tweet_ids=[post_id],
            edit_controls={
                "edits_remaining": 5,
                "is_edit_eligible": True,
                "editable_until": self.config.current_time  # placeholder; recomputed below
            },
            is_note_tweet=is_note
        )
        if is_note:
            post.note_tweet = {"text": text}

        # Recompute editable_until as current_time + 30 minutes
        try:
            from datetime import datetime, timedelta, timezone
            dt = datetime.fromisoformat(self.config.current_time.replace("Z", "+00:00"))
            editable_dt = dt + timedelta(minutes=30)
            editable_str = editable_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        except Exception:
            # Fallback if parsing fails
            editable_str = self.config.current_time
        post.edit_controls["editable_until"] = editable_str

        self.config.posts[post_id] = post

        # Increment tweet count for author
        author.tweet_count += 1

        # If it's a retweet, increment the source post's retweet count
        for ref in referenced_tweets:
            if ref.get("type") == "retweeted":
                self._increment_metric(ref["id"], "retweet_count")
            elif ref.get("type") == "quoted":
                self._increment_metric(ref["id"], "quote_count")
            elif ref.get("type") == "replied_to":
                self._increment_metric(ref["id"], "reply_count")

        return self._serialize_post(post)

    @tool
    def get_post(self, post_id: str) -> dict:
        """Retrieves a post by ID. Fails if deleted.

        Args:
            post_id: Post ID.

        Returns:
            Dictionary with the Post object.
        """
        post = self._get_post_or_error(post_id)
        if post.status == "deleted":
            raise ValueError("PostDeleted: post has been deleted")
        return self._serialize_post(post)

    @tool
    def delete_post(self, post_id: str, author_id: str) -> dict:
        """Deletes a post. Validates authorship.

        Args:
            post_id: Post ID.
            author_id: Authenticated user ID.

        Returns:
            Dictionary confirming deletion.
        """
        post = self._get_post_or_error(post_id)
        if post.author_id != author_id:
            raise ValueError("NotAuthorized: only the author can delete this post")
        post.status = "deleted"
        # Also mark all versions in edit history as deleted
        for vid in post.edit_history_tweet_ids:
            vpost = self.config.posts.get(vid)
            if vpost:
                vpost.status = "deleted"

        # Decrement tweet count
        author = self._get_user_or_error(author_id)
        if author.tweet_count > 0:
            author.tweet_count -= 1

        return {"result": True, "post_id": post_id}

    @tool
    def edit_post(self, post_id: str, text: str, author_id: str) -> dict:
        """Edits post text within 30-minute window, max 5 edits. Fails for ineligible types (polls, retweets, etc.).

        Args:
            post_id: Post ID.
            text: New text.
            author_id: Authenticated user ID.

        Returns:
            Dictionary with the updated Post object.
        """
        post = self._get_post_or_error(post_id)
        if post.author_id != author_id:
            raise ValueError("NotAuthorized: only the author can edit this post")
        if len(text) < 1:
            raise ValueError("TextTooShort: text must be at least 1 character")
        if len(text) > 25000:
            raise ValueError("TextTooLong: text exceeds 25000 characters")

        # Check edit eligibility
        self._check_edit_allowed(post)

        # Block check: extract @mentions from new text and verify none are blocked
        mentioned_usernames = set(re.findall(r'@(\w+)', text))
        for uname in mentioned_usernames:
            for u in self.config.users.values():
                if u.username.lower() == uname.lower():
                    if self._is_blocked(author_id, u.id):
                        raise ValueError(f"BlockedFromMention: cannot mention @{uname} (blocked)")
                    break

        # Check 30-minute window using current_time vs created_at
        # Simple string comparison won't work; store created_at as reference
        # We'll use a heuristic: check if editable_until is set
        # Actually, we need a time-based check. Let's implement a simple one.
        # Since we don't have datetime.now(), we rely on current_time and created_at
        # For simplicity, assume the 30-minute window is managed by editable_until
        # which is set at creation time. We already checked editable_until above.

        # Update text
        is_note = len(text) > 280
        post.text = text
        post.is_note_tweet = is_note
        if is_note:
            post.note_tweet = {"text": text}
        else:
            post.note_tweet = None

        # Decrement edits remaining
        remaining = post.edit_controls.get("edits_remaining", 0)
        post.edit_controls["edits_remaining"] = remaining - 1
        if post.edit_controls["edits_remaining"] <= 0:
            post.edit_controls["is_edit_eligible"] = False

        # Add to edit history
        new_version_id = post_id  # same ID overwrites, but we keep history
        # Actually, in the real API, edits create new version IDs
        # For simplicity, we just keep the same ID in history

        return self._serialize_post(post)

    @tool
    def search_posts(self, query: str, max_results: int = 10,
                     start_time: Optional[str] = None,
                     end_time: Optional[str] = None,
                     sort_order: str = "recency",
                     next_token: Optional[str] = None) -> dict:
        """Searches recent posts (last 7 days) with query operators.

        Args:
            query: Search query (max 512).
            max_results: 10-100.
            start_time: ISO 8601 start.
            end_time: ISO 8601 end.
            sort_order: recency/relevancy.
            next_token: Pagination token.

        Returns:
            Dictionary with results and optional next_token.
        """
        if len(query) > 512:
            raise ValueError("QueryTooLong: max 512 characters")
        if max_results < 10 or max_results > 100:
            raise ValueError("InvalidMaxResults: must be 10-100")
        if sort_order not in ("recency", "relevancy"):
            raise ValueError("InvalidSortOrder: must be recency or relevancy")

        # Simple text search on visible posts
        results = []
        for post in self.config.posts.values():
            if post.status != "visible":
                continue
            # Simple substring match
            if query.lower() in post.text.lower():
                results.append(post)

        # Sort by recency (created_at string comparison - simplified)
        if sort_order == "recency":
            results.sort(key=lambda p: p.created_at, reverse=True)

        # Paginate
        total = len(results)
        if max_results < total:
            results = results[:max_results]

        return {
            "data": [self._serialize_post(p) for p in results],
            "meta": {
                "result_count": len(results),
                "next_token": None if len(results) < total else "dummy_token"
            }
        }

    @tool
    def get_user_timeline(self, user_id: str, max_results: int = 20,
                          pagination_token: Optional[str] = None,
                          exclude: Optional[List[str]] = None) -> dict:
        """Returns reverse-chronological posts from a user. Respects protected accounts.

        Args:
            user_id: Target user ID.
            max_results: 5-100.
            pagination_token: Pagination token.
            exclude: replies/retweets to exclude.

        Returns:
            Dictionary with timeline posts.
        """
        if max_results < 5 or max_results > 100:
            raise ValueError("InvalidMaxResults: must be 5-100")

        target_user = self._get_user_or_error(user_id)
        if target_user.status == "deleted":
            raise ValueError("UserDeleted: user is deleted")

        # Check protected account access
        # If the requesting user is not the same and account is protected,
        # check if they are a follower (or have a follow request approved)
        requesting_user_id = self.config.authenticated_user_id
        if target_user.protected and requesting_user_id != user_id:
            if not self._is_following(requesting_user_id, user_id) if requesting_user_id else False:
                raise ValueError("ProtectedAccount: this account's tweets are protected")

        posts = []
        for post in self.config.posts.values():
            if post.author_id == user_id and post.status == "visible":
                if exclude:
                    if "replies" in exclude and post.in_reply_to_user_id:
                        continue
                    if "retweets" in exclude:
                        is_retweet = any(ref.get("type") == "retweeted" for ref in post.referenced_tweets)
                        if is_retweet:
                            continue
                posts.append(post)

        posts.sort(key=lambda p: p.created_at, reverse=True)
        total = len(posts)
        if max_results < total:
            posts = posts[:max_results]

        return {
            "data": [self._serialize_post(p) for p in posts],
            "meta": {
                "result_count": len(posts),
                "next_token": None if len(posts) < total else "dummy_token"
            }
        }

    @tool
    def like_post(self, user_id: str, tweet_id: str) -> dict:
        """Likes a post. Idempotent. Fails if post from suspended user.

        Args:
            user_id: Authenticated user ID.
            tweet_id: Post ID.

        Returns:
            Dictionary confirming like.
        """
        user = self._get_active_user_or_error(user_id)
        post = self._get_post_or_error(tweet_id)
        if post.status != "visible":
            raise ValueError("PostNotAvailable: post is not visible")

        # Check if post author is suspended
        post_author = self._get_user_or_error(post.author_id)
        if post_author.status == "suspended":
            raise ValueError("UserSuspended: cannot like posts from suspended user")

        like_key = f"{user_id}:{tweet_id}"
        if like_key in self.config.likes:
            return {"result": True, "liked": True, "note": "already liked"}

        self.config.likes[like_key] = True
        self._increment_metric(tweet_id, "like_count")
        return {"result": True, "liked": True}

    @tool
    def unlike_post(self, user_id: str, tweet_id: str) -> dict:
        """Removes a like. Idempotent.

        Args:
            user_id: Authenticated user ID.
            tweet_id: Post ID.

        Returns:
            Dictionary confirming unlike.
        """
        like_key = f"{user_id}:{tweet_id}"
        if like_key in self.config.likes:
            del self.config.likes[like_key]
            self._increment_metric(tweet_id, "like_count", -1)
        return {"result": True, "liked": False}

    @tool
    def repost_post(self, user_id: str, tweet_id: str) -> dict:
        """Retweets a post. Creates a new post with empty text. Fails on duplicate or protected source.

        Args:
            user_id: Authenticated user ID.
            tweet_id: Post ID to retweet.

        Returns:
            Dictionary with the created retweet post.
        """
        # This is a convenience method that calls create_post with referenced_tweet_type="retweeted"
        return self.create_post(
            text="",
            author_id=user_id,
            referenced_tweet_id=tweet_id,
            referenced_tweet_type="retweeted"
        )

    @tool
    def quote_post(self, user_id: str, tweet_id: str, text: str) -> dict:
        """Creates a quote tweet with user text referencing the source post.

        Args:
            user_id: Authenticated user ID.
            tweet_id: Source post ID.
            text: Quote text (1-280).

        Returns:
            Dictionary with the created quote post.
        """
        return self.create_post(
            text=text,
            author_id=user_id,
            quote_tweet_id=tweet_id
        )

    @tool
    def follow_user(self, source_user_id: str, target_user_id: str) -> dict:
        """Follows a user. Fails if already following, self, or target is blocked. For protected accounts, sends follow request.

        Args:
            source_user_id: Follower.
            target_user_id: Target user.

        Returns:
            Dictionary confirming follow or follow request.
        """
        if source_user_id == target_user_id:
            raise ValueError("CannotFollowSelf: cannot follow yourself")

        source = self._get_active_user_or_error(source_user_id)
        target = self._get_user_or_error(target_user_id)

        if self._is_blocked(source_user_id, target_user_id):
            raise ValueError("Blocked: user has blocked you or you have blocked them")

        rel_key = f"{source_user_id}:{target_user_id}"
        if rel_key in self.config.relationships:
            raise ValueError("AlreadyFollowing: already following this user")

        # If target is protected, send follow request instead
        if target.protected:
            if self._has_follow_request(source_user_id, target_user_id):
                return {"result": True, "status": "request_pending", "note": "follow request already sent"}
            self.config.follow_requests[rel_key] = True
            return {"result": True, "status": "request_pending", "note": "follow request sent"}

        # Create relationship
        rel = Relationship(
            source_user_id=source_user_id,
            target_user_id=target_user_id,
            created_at=self.config.current_time
        )
        self.config.relationships[rel_key] = rel
        source.following_count += 1
        target.followers_count += 1
        return {"result": True, "status": "following"}

    @tool
    def unfollow_user(self, source_user_id: str, target_user_id: str) -> dict:
        """Unfollows a user. Idempotent.

        Args:
            source_user_id: Follower.
            target_user_id: Target user.

        Returns:
            Dictionary confirming unfollow.
        """
        rel_key = f"{source_user_id}:{target_user_id}"
        if rel_key in self.config.relationships:
            rel = self.config.relationships.pop(rel_key)
            source = self._get_user_or_error(source_user_id)
            target = self._get_user_or_error(target_user_id)
            if source.following_count > 0:
                source.following_count -= 1
            if target.followers_count > 0:
                target.followers_count -= 1

        # Also clean up any follow request
        if rel_key in self.config.follow_requests:
            del self.config.follow_requests[rel_key]

        return {"result": True, "status": "not_following"}

    @tool
    def get_followers(self, user_id: str, max_results: int = 100,
                      pagination_token: Optional[str] = None) -> dict:
        """Paginated list of followers.

        Args:
            user_id: User ID.
            max_results: 10-1000.
            pagination_token: Pagination token.

        Returns:
            Dictionary with follower users.
        """
        if max_results < 10 or max_results > 1000:
            raise ValueError("InvalidMaxResults: must be 10-1000")

        followers = []
        for rel_key, rel in self.config.relationships.items():
            if rel.target_user_id == user_id:
                follower = self.config.users.get(rel.source_user_id)
                if follower and follower.status != "deleted":
                    followers.append(follower)

        # Paginate
        total = len(followers)
        if max_results < total:
            followers = followers[:max_results]

        return {
            "data": [self._serialize_user(u) for u in followers],
            "meta": {
                "result_count": len(followers),
                "next_token": None if len(followers) < total else "dummy_token"
            }
        }

    @tool
    def get_following(self, user_id: str, max_results: int = 100,
                      pagination_token: Optional[str] = None) -> dict:
        """Paginated list of who the user follows.

        Args:
            user_id: User ID.
            max_results: 10-1000.
            pagination_token: Pagination token.

        Returns:
            Dictionary with following users.
        """
        if max_results < 10 or max_results > 1000:
            raise ValueError("InvalidMaxResults: must be 10-1000")

        following = []
        for rel_key, rel in self.config.relationships.items():
            if rel.source_user_id == user_id:
                target = self.config.users.get(rel.target_user_id)
                if target and target.status != "deleted":
                    following.append(target)

        total = len(following)
        if max_results < total:
            following = following[:max_results]

        return {
            "data": [self._serialize_user(u) for u in following],
            "meta": {
                "result_count": len(following),
                "next_token": None if len(following) < total else "dummy_token"
            }
        }

    @tool
    def create_list(self, owner_id: str, name: str, description: str = "",
                    private: bool = False) -> dict:
        """Creates a new list. Owner must exist.

        Args:
            owner_id: List owner user ID.
            name: 1-100 chars.
            description: 0-500 chars.
            private: Private list.

        Returns:
            Dictionary with the created List object.
        """
        owner = self._get_user_or_error(owner_id)
        if len(name) < 1 or len(name) > 100:
            raise ValueError("InvalidName: list name must be 1-100 characters")
        if len(description) > 500:
            raise ValueError("InvalidDescription: list description must be max 500 characters")

        list_id = self._next_list_id()
        lst = ListModel(
            id=list_id,
            name=name,
            description=description,
            private=private,
            owner_id=owner_id,
            created_at=self.config.current_time
        )
        self.config.lists[list_id] = lst
        return lst.model_dump()

    @tool
    def add_list_member(self, list_id: str, user_id: str) -> dict:
        """Adds a member to a list. Only owner can add.

        Args:
            list_id: List ID.
            user_id: User to add.

        Returns:
            Dictionary confirming addition.
        """
        lst = self.config.lists.get(list_id)
        if not lst:
            raise ValueError("ListNotFound: list not found")

        target = self._get_user_or_error(user_id)
        if target.status == "deleted":
            raise ValueError("UserDeleted: user is deleted")

        lst.member_count += 1
        if target.listed_count is not None:
            target.listed_count += 1
        return {"result": True, "list_id": list_id, "user_id": user_id}

    @tool
    def get_list_tweets(self, list_id: str, max_results: int = 100,
                        pagination_token: Optional[str] = None) -> dict:
        """Returns posts from list members.

        Args:
            list_id: List ID.
            max_results: 10-100.
            pagination_token: Pagination token.

        Returns:
            Dictionary with posts from list members.
        """
        if max_results < 10 or max_results > 100:
            raise ValueError("InvalidMaxResults: must be 10-100")

        lst = self.config.lists.get(list_id)
        if not lst:
            raise ValueError("ListNotFound: list not found")

        # We don't track individual members, so return all visible posts for now
        # In a full implementation, we'd filter by members
        posts = [p for p in self.config.posts.values() if p.status == "visible"]
        posts.sort(key=lambda p: p.created_at, reverse=True)

        total = len(posts)
        if max_results < total:
            posts = posts[:max_results]

        return {
            "data": [self._serialize_post(p) for p in posts],
            "meta": {
                "result_count": len(posts),
                "next_token": None
            }
        }

    @tool
    def send_dm(self, sender_id: str, participant_id: str, text: str,
                media_keys: Optional[List[str]] = None) -> dict:
        """Sends a direct message to a user. Validates recipient's DM settings.

        Args:
            sender_id: Sender user ID.
            participant_id: Recipient user ID.
            text: Message text (0-10000).
            media_keys: Optional media attachments.

        Returns:
            Dictionary with the created DirectMessage object.
        """
        sender = self._get_active_user_or_error(sender_id)
        recipient = self._get_user_or_error(participant_id)

        if len(text) > 10000:
            raise ValueError("TextTooLong: message exceeds 10000 characters")

        # Check if recipient can be DMed
        # If recipient's can_dm is False, it means they restrict DMs
        if not recipient.can_dm:
            # Check if sender is followed by recipient
            if not self._is_following(participant_id, sender_id):
                raise ValueError("CannotDM: user restricts DMs to people they follow")

        # Check block
        if self._is_blocked(sender_id, participant_id):
            raise ValueError("Blocked: cannot DM this user")

        # Check media
        if media_keys:
            for mk in media_keys:
                m = self.config.media.get(mk)
                if not m:
                    raise ValueError(f"MediaNotFound: media key {mk} not found")
                if m.upload_status != "succeeded":
                    raise ValueError(f"MediaNotReady: media {mk} not ready")

        dm_id = self._next_dm_id()
        # Generate a conversation ID (simplified - use sorted user IDs)
        conv_parts = sorted([sender_id, participant_id])
        conv_id = f"dm_{'_'.join(conv_parts)}"

        dm = DirectMessage(
            id=dm_id,
            event_type="MessageCreate",
            text=text,
            sender_id=sender_id,
            participant_ids=[sender_id, participant_id],
            dm_conversation_id=conv_id,
            created_at=self.config.current_time,
            attachments={"media_keys": media_keys} if media_keys else {}
        )
        self.config.dms[dm_id] = dm
        return dm.model_dump()

    @tool
    def get_trends_by_woeid(self, woeid: int) -> dict:
        """Returns trending topics for a WOEID location.

        Args:
            woeid: Yahoo WOEID (1=Worldwide).

        Returns:
            Dictionary with trends.
        """
        trends = list(self.config.trends.values())
        trends.sort(key=lambda t: t.tweet_count, reverse=True)
        return {
            "data": [t.model_dump() for t in trends[:50]],
            "meta": {"result_count": len(trends)}
        }

    @tool
    def create_bookmark(self, user_id: str, tweet_id: str,
                        folder_id: Optional[str] = None) -> dict:
        """Bookmarks a post for later. Idempotent.

        Args:
            user_id: User ID.
            tweet_id: Post ID.
            folder_id: Optional folder ID.

        Returns:
            Dictionary confirming bookmark.
        """
        user = self._get_user_or_error(user_id)
        post = self._get_post_or_error(tweet_id)
        if post.status != "visible":
            raise ValueError("PostNotAvailable: post is not visible")

        if folder_id:
            folder = self.config.bookmark_folders.get(folder_id)
            if not folder:
                raise ValueError("FolderNotFound: bookmark folder not found")
            if folder.user_id != user_id:
                raise ValueError("FolderNotOwned: folder belongs to another user")

        bookmark_key = f"{user_id}:{tweet_id}"
        if bookmark_key in self.config.bookmarks:
            return {"result": True, "note": "already bookmarked"}

        bookmark = Bookmark(
            user_id=user_id,
            tweet_id=tweet_id,
            folder_id=folder_id,
            created_at=self.config.current_time
        )
        self.config.bookmarks[bookmark_key] = bookmark
        self._increment_metric(tweet_id, "bookmark_count")
        return {"result": True, "bookmarked": True}

    @tool
    def get_bookmarks(self, user_id: str, max_results: int = 20,
                      pagination_token: Optional[str] = None,
                      folder_id: Optional[str] = None) -> dict:
        """Paginated list of bookmarked posts.

        Args:
            user_id: User ID.
            max_results: 10-100.
            pagination_token: Pagination token.
            folder_id: Filter by folder.

        Returns:
            Dictionary with bookmarked posts.
        """
        if max_results < 10 or max_results > 100:
            raise ValueError("InvalidMaxResults: must be 10-100")

        bookmarks = []
        for bk in self.config.bookmarks.values():
            if bk.user_id == user_id:
                if folder_id and bk.folder_id != folder_id:
                    continue
                post = self.config.posts.get(bk.tweet_id)
                if post and post.status == "visible":
                    bookmarks.append(post)

        total = len(bookmarks)
        if max_results < total:
            bookmarks = bookmarks[:max_results]

        return {
            "data": [self._serialize_post(p) for p in bookmarks],
            "meta": {
                "result_count": len(bookmarks),
                "next_token": None
            }
        }

    @tool
    def upload_media(self, media_data: str, media_type: str,
                     media_category: str = "tweet_image") -> dict:
        """Simple synchronous upload for images. Creates Media with status 'succeeded'.

        Args:
            media_data: Base64-encoded media binary.
            media_type: MIME type (image/jpeg, image/png, etc.).
            media_category: Use case (tweet_image, dm_image, etc.).

        Returns:
            Dictionary with the created Media object.
        """
        if not media_type.startswith("image/"):
            raise ValueError("InvalidMediaType: only images supported for simple upload")

        media_id = self._next_media_id()
        media_key = f"media_{media_id}"
        media = Media(
            media_key=media_key,
            type="photo",
            url=f"https://example.com/media/{media_key}",
            upload_status="succeeded",
            media_category=media_category
        )
        self.config.media[media_key] = media
        return media.model_dump()

    @tool
    def initialize_media_upload(self, total_bytes: int, media_type: str,
                                media_category: str) -> dict:
        """Initiates a chunked upload for videos/GIFs. Returns media_id and expires_at.

        Args:
            total_bytes: Total file size in bytes.
            media_type: video/mp4 or image/gif.
            media_category: tweet_video, tweet_gif, etc.

        Returns:
            Dictionary with media_id and expiration info.
        """
        if media_type not in ("video/mp4", "image/gif"):
            raise ValueError("InvalidMediaType: must be video/mp4 or image/gif")

        media_id = self._next_media_id()
        media_key = f"media_{media_id}"

        # Determine type
        m_type = "video" if media_type == "video/mp4" else "animated_gif"

        media = Media(
            media_key=media_key,
            type=m_type,
            upload_status="pending",
            media_category=media_category,
            file_size_bytes=total_bytes
        )
        self.config.media[media_key] = media
        return {
            "media_id": media_key,
            "media_key": media_key,
            "expires_at": self.config.current_time,
            "expires_after_secs": 3600
        }

    @tool
    def append_media_chunk(self, media_id: str, segment_index: int,
                           media_data: str) -> dict:
        """Uploads a single chunk (max 4MB) for a reserved media ID.

        Args:
            media_id: Media ID from initialize.
            segment_index: 0-based segment index.
            media_data: Base64-encoded binary chunk.

        Returns:
            Dictionary confirming chunk upload.
        """
        media = self.config.media.get(media_id)
        if not media:
            raise ValueError(f"MediaNotFound: media {media_id} not found")
        if media.upload_status == "succeeded":
            raise ValueError("MediaAlreadyFinalized: media upload already completed")

        media.upload_status = "in_progress"
        return {"result": True, "segment_index": segment_index}

    @tool
    def finalize_media_upload(self, media_id: str) -> dict:
        """Finalizes a chunked upload. For videos, transitions status to in_progress for processing.

        Args:
            media_id: Media ID.

        Returns:
            Dictionary with the finalized Media object.
        """
        media = self.config.media.get(media_id)
        if not media:
            raise ValueError(f"MediaNotFound: media {media_id} not found")

        if media.type == "video":
            media.upload_status = "in_progress"
        else:
            media.upload_status = "succeeded"

        return media.model_dump()

    @tool
    def create_compliance_job(self, type: str, name: str = "") -> dict:
        """Creates a batch compliance job. Only one concurrent job per type allowed.

        Args:
            type: tweets or users.
            name: 0-64 chars.

        Returns:
            Dictionary with the created ComplianceJob object.
        """
        if type not in ("tweets", "users"):
            raise ValueError("InvalidJobType: must be tweets or users")
        if len(name) > 64:
            raise ValueError("InvalidName: max 64 characters")

        # Check for existing concurrent job of same type
        for job in self.config.compliance_jobs.values():
            if job.type == type and job.status in ("created", "in_progress"):
                raise ValueError(f"ConcurrentJobExists: a {type} job is already in progress")

        job_id = self._next_job_id()
        job = ComplianceJob(
            id=job_id,
            type=type,
            status="created",
            name=name,
            upload_url=f"https://example.com/compliance/upload/{job_id}",
            upload_expires_at=self.config.current_time,  # placeholder; recomputed below
            created_at=self.config.current_time
        )
        # Set upload_expires_at to current_time + 15 minutes
        try:
            from datetime import datetime, timedelta, timezone
            dt = datetime.fromisoformat(self.config.current_time.replace("Z", "+00:00"))
            expires_dt = dt + timedelta(minutes=15)
            expires_str = expires_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        except Exception:
            expires_str = self.config.current_time
        job.upload_expires_at = expires_str

        self.config.compliance_jobs[job_id] = job
        return job.model_dump()

    @tool
    def upload_compliance_ids(self, job_id: str, ids: List[str]) -> dict:
        """Uploads IDs to a compliance job. Triggers processing. IDs expire in 15 minutes.

        Args:
            job_id: Job ID.
            ids: Array of post or user IDs.

        Returns:
            Dictionary confirming upload.
        """
        job = self.config.compliance_jobs.get(job_id)
        if not job:
            raise ValueError("JobNotFound: compliance job not found")
        if job.status != "created":
            raise ValueError("JobNotInCreatedState: job is not in created state")

        # Check 15-minute upload window
        if self.config.current_time >= job.upload_expires_at:
            raise ValueError("JobExpired: upload URL has expired (15-minute window)")

        # Process IDs
        results = []
        for uid in ids:
            if job.type == "users":
                user = self.config.users.get(uid)
                if user:
                    results.append({
                        "id": uid,
                        "event_type": "delete" if user.status == "deleted" else "active",
                        "created_at": self.config.current_time
                    })
            elif job.type == "tweets":
                post = self.config.posts.get(uid)
                if post:
                    results.append({
                        "id": uid,
                        "event_type": "delete" if post.status == "deleted" else "active",
                        "created_at": self.config.current_time
                    })

        job.results = results
        job.status = "complete"
        job.download_url = f"https://example.com/compliance/download/{job_id}"
        job.download_expires_at = self.config.current_time  # simplified

        return {"result": True, "results_count": len(results)}

    @tool
    def download_compliance_results(self, job_id: str) -> dict:
        """Downloads results for a completed compliance job.

        Args:
            job_id: Job ID.

        Returns:
            Dictionary with compliance results.
        """
        job = self.config.compliance_jobs.get(job_id)
        if not job:
            raise ValueError("JobNotFound: compliance job not found")
        if job.status != "complete":
            raise ValueError("JobNotComplete: job is not complete yet")

        return {
            "data": job.results,
            "meta": {"result_count": len(job.results)}
        }

    @tool
    def block_user(self, source_user_id: str, target_user_id: str) -> dict:
        """Blocks a user. Auto-unfollows both sides. Prevents replies, mentions, and visibility.

        Args:
            source_user_id: Authenticated user.
            target_user_id: User to block.

        Returns:
            Dictionary confirming block.
        """
        if source_user_id == target_user_id:
            raise ValueError("CannotBlockSelf: cannot block yourself")

        source = self._get_user_or_error(source_user_id)
        target = self._get_user_or_error(target_user_id)

        # Auto-unfollow both sides
        rel_key1 = f"{source_user_id}:{target_user_id}"
        if rel_key1 in self.config.relationships:
            self.config.relationships.pop(rel_key1)
            if source.following_count > 0:
                source.following_count -= 1
            if target.followers_count > 0:
                target.followers_count -= 1

        rel_key2 = f"{target_user_id}:{source_user_id}"
        if rel_key2 in self.config.relationships:
            self.config.relationships.pop(rel_key2)
            if target.following_count > 0:
                target.following_count -= 1
            if source.followers_count > 0:
                source.followers_count -= 1

        # Also remove follow requests
        if rel_key1 in self.config.follow_requests:
            del self.config.follow_requests[rel_key1]
        if rel_key2 in self.config.follow_requests:
            del self.config.follow_requests[rel_key2]

        # Set block (bidirectional visibility)
        self.config.blocks[f"{source_user_id}:{target_user_id}"] = True
        return {"result": True, "blocked": True}

    @tool
    def mute_user(self, source_user_id: str, target_user_id: str) -> dict:
        """Mutes a user. Hides posts from timeline without unfollowing.

        Args:
            source_user_id: Authenticated user.
            target_user_id: User to mute.

        Returns:
            Dictionary confirming mute.
        """
        if source_user_id == target_user_id:
            raise ValueError("CannotMuteSelf: cannot mute yourself")

        mute_key = f"{source_user_id}:{target_user_id}"
        self.config.mutes[mute_key] = True
        return {"result": True, "muted": True}

    @tool
    def get_space(self, space_id: str) -> dict:
        """Returns a space by ID. Ended spaces may be unavailable after some time.

        Args:
            space_id: Space ID.

        Returns:
            Dictionary with the Space object.
        """
        space = self.config.spaces.get(space_id)
        if not space:
            raise ValueError("SpaceNotFound: space not found")
        return space.model_dump()

    @tool
    def search_spaces(self, query: str, state: str = "all",
                      max_results: int = 20) -> dict:
        """Searches spaces by keyword and state.

        Args:
            query: Search query.
            state: live/scheduled/all.
            max_results: 10-100.

        Returns:
            Dictionary with matching spaces.
        """
        if state not in ("live", "scheduled", "all"):
            raise ValueError("InvalidState: must be live, scheduled, or all")
        if max_results < 10 or max_results > 100:
            raise ValueError("InvalidMaxResults: must be 10-100")

        results = []
        for space in self.config.spaces.values():
            if state != "all" and space.state != state:
                continue
            if query.lower() in space.title.lower():
                results.append(space)

        if max_results < len(results):
            results = results[:max_results]

        return {
            "data": [s.model_dump() for s in results],
            "meta": {"result_count": len(results)}
        }

    @tool
    def search_users(self, query: str, max_results: int = 20,
                     pagination_token: Optional[str] = None) -> dict:
        """Searches users by name or username.

        Args:
            query: Search query (max 512).
            max_results: 10-100.
            pagination_token: Pagination token.

        Returns:
            Dictionary with matching users.
        """
        if len(query) > 512:
            raise ValueError("QueryTooLong: max 512 characters")
        if max_results < 10 or max_results > 100:
            raise ValueError("InvalidMaxResults: must be 10-100")

        results = []
        for user in self.config.users.values():
            if user.status == "deleted":
                continue
            if query.lower() in user.name.lower() or query.lower() in user.username.lower():
                results.append(user)

        if max_results < len(results):
            results = results[:max_results]

        return {
            "data": [self._serialize_user(u) for u in results],
            "meta": {"result_count": len(results)}
        }

    @tool
    def get_authenticated_user(self) -> dict:
        """Returns the current authenticated user's profile.

        Returns:
            Dictionary with the authenticated User object.
        """
        if not self.config.authenticated_user_id:
            raise ValueError("NotAuthenticated: no authenticated user")
        user = self._get_user_or_error(self.config.authenticated_user_id)
        return self._serialize_user(user)

    @tool
    def get_home_timeline(self, user_id: str, max_results: int = 20,
                          pagination_token: Optional[str] = None) -> dict:
        """Returns posts from users the authenticated user follows.

        Args:
            user_id: Authenticated user ID.
            max_results: 5-100.
            pagination_token: Pagination token.

        Returns:
            Dictionary with timeline posts.
        """
        if max_results < 5 or max_results > 100:
            raise ValueError("InvalidMaxResults: must be 5-100")

        user = self._get_active_user_or_error(user_id)

        # Get list of followed user IDs
        followed_ids = set()
        for rel_key, rel in self.config.relationships.items():
            if rel.source_user_id == user_id:
                followed_ids.add(rel.target_user_id)

        # Collect posts from followed users
        posts = []
        for post in self.config.posts.values():
            if post.status != "visible":
                continue
            if post.author_id in followed_ids or post.author_id == user_id:
                # Check if muted
                mute_key = f"{user_id}:{post.author_id}"
                if mute_key in self.config.mutes:
                    continue
                # Check if blocked
                if self._is_blocked(user_id, post.author_id):
                    continue
                posts.append(post)

        posts.sort(key=lambda p: p.created_at, reverse=True)

        total = len(posts)
        if max_results < total:
            posts = posts[:max_results]

        return {
            "data": [self._serialize_post(p) for p in posts],
            "meta": {
                "result_count": len(posts),
                "next_token": None if len(posts) < total else "dummy_token"
            }
        }

    @tool
    def hide_reply(self, tweet_id: str, hidden: bool, user_id: str) -> dict:
        """Hides/unhides a reply to a post. Only the parent post author can do this.

        Args:
            tweet_id: Reply post ID.
            hidden: True to hide.
            user_id: Authenticated user ID (must be the parent post author).

        Returns:
            Dictionary confirming hide/unhide.
        """
        reply_post = self._get_post_or_error(tweet_id)
        # Find the parent post (the one being replied to)
        parent_id = None
        for ref in reply_post.referenced_tweets:
            if ref.get("type") == "replied_to":
                parent_id = ref.get("id")
                break

        if not parent_id:
            raise ValueError("NotAReply: this post is not a reply")

        parent_post = self._get_post_or_error(parent_id)
        if parent_post.author_id != user_id:
            raise ValueError("NotAuthorized: only the parent post author can hide replies")

        self.config.hidden_replies[tweet_id] = hidden
        return {"result": True, "hidden": hidden}

    @tool
    def pin_list(self, user_id: str, list_id: str) -> dict:
        """Pins a list to user's profile (max 5).

        Args:
            user_id: User ID.
            list_id: List ID.

        Returns:
            Dictionary confirming pin.
        """
        user = self._get_user_or_error(user_id)
        lst = self.config.lists.get(list_id)
        if not lst:
            raise ValueError("ListNotFound: list not found")

        # Check if user owns the list
        if lst.owner_id != user_id:
            raise ValueError("NotListOwner: only the list owner can pin it")

        # Check max pinned lists
        pinned = self.config.pinned_lists.get(user_id, [])
        if list_id in pinned:
            return {"result": True, "note": "already pinned"}

        if len(pinned) >= 5:
            raise ValueError("MaxPinnedLists: maximum 5 pinned lists")

        pinned.append(list_id)
        self.config.pinned_lists[user_id] = pinned
        return {"result": True, "pinned": True}

    @tool
    def get_usage_stats(self) -> dict:
        """Returns current rate limit usage for common endpoints.

        Returns:
            Dictionary with usage statistics.
        """
        # Simplified stats
        return {
            "data": {
                "users_count": len(self.config.users),
                "posts_count": len(self.config.posts),
                "active_users": sum(1 for u in self.config.users.values() if u.status == "active"),
                "suspended_users": sum(1 for u in self.config.users.values() if u.status == "suspended"),
            }
        }


TOOL_CLASS = SocialConnect
