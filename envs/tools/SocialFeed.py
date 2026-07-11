from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Set, Tuple, Any
from src.utils.decorator import tool
import re

# ============================================================
# Database Schema — Pydantic v2 Models
# ============================================================

class PostMetrics(BaseModel):
    """Public metrics for a Post."""
    retweet_count: int = Field(default=0, ge=0, description="Number of retweets")
    reply_count: int = Field(default=0, ge=0, description="Number of replies")
    like_count: int = Field(default=0, ge=0, description="Number of likes")
    quote_count: int = Field(default=0, ge=0, description="Number of quotes")
    bookmark_count: int = Field(default=0, ge=0, description="Number of bookmarks")
    impression_count: int = Field(default=0, ge=0, description="Number of impressions")


class ReferencedTweet(BaseModel):
    """A reference to another tweet (retweeted, quoted, replied_to)."""
    type: str = Field(..., pattern=r"^(retweeted|quoted|replied_to)$", description="Type of reference")
    id: str = Field(..., pattern=r"^[0-9]{1,19}$", description="Referenced Post ID")


class PostAttachments(BaseModel):
    """Media and poll attachments for a Post."""
    media_keys: List[str] = Field(default=[], description="Attached media keys")
    poll_ids: List[str] = Field(default=[], description="Attached poll IDs")


class Post(BaseModel):
    """A social media post (tweet)."""
    id: str = Field(..., pattern=r"^[0-9]{1,19}$", description="Unique numeric string identifier")
    text: str = Field(..., description="UTF-8 text content")
    edit_history_tweet_ids: List[str] = Field(..., min_length=1, description="All version IDs of this post")
    author_id: str = Field(..., pattern=r"^[0-9]{1,19}$", description="User ID of the author")
    created_at: str = Field(..., description="ISO 8601 creation timestamp")
    conversation_id: str = Field(..., pattern=r"^[0-9]{1,19}$", description="Conversation thread ID")
    in_reply_to_user_id: Optional[str] = Field(default=None, pattern=r"^[0-9]{1,19}$", description="If reply, author ID of parent")
    referenced_tweets: List[ReferencedTweet] = Field(default=[], description="Referenced tweets")
    attachments: Optional[PostAttachments] = Field(default=None, description="Media/poll attachments")
    public_metrics: PostMetrics = Field(default=PostMetrics(), description="Engagement metrics")
    reply_settings: str = Field(default="everyone", pattern=r"^(everyone|mentioned_users|followers)$", description="Who can reply")
    possibly_sensitive: bool = Field(default=False, description="Whether content may be sensitive")
    lang: Optional[str] = Field(default=None, description="BCP47 language tag")
    note_tweet: Optional[dict] = Field(default=None, description="Long-form post content")
    source: str = Field(default="SocialFeed", max_length=255, description="App used to create post")
    withheld: Optional[dict] = Field(default=None, description="Withholding details")


class UserPublicMetrics(BaseModel):
    """Public metrics for a User."""
    followers_count: int = Field(default=0, ge=0, description="Number of followers")
    following_count: int = Field(default=0, ge=0, description="Number of users they follow")
    tweet_count: int = Field(default=0, ge=0, description="Number of tweets authored")
    listed_count: int = Field(default=0, ge=0, description="Number of lists they are on")


class User(BaseModel):
    """A social media user account."""
    id: str = Field(..., pattern=r"^[0-9]{1,19}$", description="Unique numeric string identifier")
    name: str = Field(..., max_length=50, description="Display name")
    username: str = Field(..., max_length=15, pattern=r"^[a-zA-Z0-9_]+$", description="Unique handle")
    created_at: str = Field(..., description="Account creation timestamp")
    description: Optional[str] = Field(default=None, max_length=160, description="Profile bio")
    location: Optional[str] = Field(default=None, max_length=30, description="Freeform location")
    url: Optional[str] = Field(default=None, description="Profile URL")
    protected: bool = Field(default=False, description="If true, posts only visible to followers")
    verified: bool = Field(default=False, description="Verified account flag")
    verified_type: Optional[str] = Field(default=None, pattern=r"^(blue|business|government)$", description="Verification type")
    public_metrics: UserPublicMetrics = Field(default=UserPublicMetrics(), description="User metrics")
    profile_image_url: Optional[str] = Field(default=None, description="URL to profile image")
    pinned_tweet_id: Optional[str] = Field(default=None, pattern=r"^[0-9]{1,19}$", description="Pinned post ID")
    connection_status: List[str] = Field(default=[], description="Connection status with auth user")
    subscription_type: str = Field(default="None", pattern=r"^(None|Basic|Premium|PremiumPlus)$", description="Subscription tier")


class MediaPublicMetrics(BaseModel):
    """Public metrics for Media."""
    view_count: int = Field(default=0, ge=0, description="View count for video")


class Media(BaseModel):
    """Media attachment (image, video, or GIF)."""
    media_key: str = Field(..., pattern=r"^\d+_\d+$", description="Unique identifier")
    type: str = Field(..., pattern=r"^(photo|video|animated_gif)$", description="Media type")
    url: Optional[str] = Field(default=None, description="Direct URL to media file")
    preview_image_url: Optional[str] = Field(default=None, description="Static preview URL")
    alt_text: Optional[str] = Field(default=None, max_length=1000, description="Accessibility description")
    width: int = Field(default=0, ge=0, description="Width in pixels")
    height: int = Field(default=0, ge=0, description="Height in pixels")
    duration_ms: Optional[int] = Field(default=None, ge=0, description="Duration in ms for video")
    public_metrics: MediaPublicMetrics = Field(default=MediaPublicMetrics(), description="Media metrics")


class PollOption(BaseModel):
    """A single poll option."""
    position: int = Field(..., ge=0, description="Option position")
    label: str = Field(..., description="Option label")
    votes: int = Field(default=0, ge=0, description="Number of votes")


class Poll(BaseModel):
    """A poll embedded in a Post."""
    id: str = Field(..., description="Unique identifier")
    options: List[PollOption] = Field(..., min_length=2, max_length=4, description="Poll options")
    duration_minutes: int = Field(default=1440, ge=5, le=10080, description="Duration in minutes")
    end_datetime: str = Field(..., description="ISO 8601 end time")
    voting_status: str = Field(default="open", pattern=r"^(open|closed)$", description="Voting status")


class ListItem(BaseModel):
    """A curated collection of Users."""
    id: str = Field(..., description="Unique identifier")
    name: str = Field(..., max_length=25, description="List name")
    description: Optional[str] = Field(default=None, max_length=100, description="List description")
    private: bool = Field(default=False, description="If true, only owner can see")
    follower_count: int = Field(default=0, ge=0, description="Users following this list")
    member_count: int = Field(default=0, ge=0, description="Users on this list")
    owner_id: str = Field(..., pattern=r"^[0-9]{1,19}$", description="Owner User ID")
    created_at: str = Field(..., description="Creation timestamp")


class Trend(BaseModel):
    """A trending topic at a location."""
    trend_name: str = Field(..., description="Trending hashtag or phrase")
    tweet_count: int = Field(..., ge=0, description="Estimated volume")
    woeid: int = Field(..., description="WOEID location identifier")


# ============================================================
# Main State Model
# ============================================================

class SocialFeedState(BaseModel):
    """Top-level state model holding the full social media environment."""
    current_time: str = Field(default="2024-06-15T12:00:00Z", description="Current simulation time (ISO 8601)")
    authenticated_user_id: str = Field(default="1009", description="ID of the authenticated agent user")
    users: Dict[str, User] = Field(default={}, description="All users, keyed by user ID")
    posts: Dict[str, Post] = Field(default={}, description="All posts, keyed by post ID (including deleted)")
    media: Dict[str, Media] = Field(default={}, description="All media attachments, keyed by media_key")
    polls: Dict[str, Poll] = Field(default={}, description="All polls, keyed by poll ID")
    lists: Dict[str, ListItem] = Field(default={}, description="All lists, keyed by list ID")
    trends_by_woeid: Dict[int, List[Trend]] = Field(default={}, description="Trending topics by WOEID")

    # Relationship stores
    following: Dict[str, List[str]] = Field(default={}, description="user_id -> sorted list of followed user IDs")
    liked_posts: Dict[str, List[str]] = Field(default={}, description="user_id -> sorted list of liked post IDs")
    bookmarked_posts: Dict[str, List[str]] = Field(default={}, description="user_id -> sorted list of bookmarked post IDs")
    reposted_posts: Dict[str, List[str]] = Field(default={}, description="user_id -> sorted list of reposted original post IDs")
    list_members: Dict[str, List[str]] = Field(default={}, description="list_id -> sorted list of member user IDs")

    # Soft-deleted post IDs
    deleted_posts: Set[str] = Field(default=set(), description="Set of deleted post IDs")

    # Deterministic ID counters
    next_post_id: int = Field(default=2013, ge=0, description="Next auto-generated post ID")
    next_media_id: int = Field(default=1, ge=0, description="Next auto-generated media sequence number")
    next_poll_id: int = Field(default=1, ge=0, description="Next auto-generated poll ID")
    next_list_id: int = Field(default=2, ge=0, description="Next auto-generated list ID")

    # Rate limit tracking: key -> list of ISO timestamps (only recorded after full validation)
    rate_limit_hits: Dict[str, List[str]] = Field(default={}, description="Rate limit timestamps by rate-limit key")


DATABASE_SCHEMA = [PostMetrics, ReferencedTweet, PostAttachments, Post, UserPublicMetrics, User,
                   MediaPublicMetrics, Media, PollOption, Poll, ListItem, Trend, SocialFeedState]


# ============================================================
# Environment Class — SocialFeed
# ============================================================

class SocialFeed:
    """Social media platform environment based on X/Twitter API v2."""

    # Rate limit configuration: (limit, window_minutes) or (limit, window_minutes, limit_24h)
    RATE_LIMITS = {
        "create_post": (100, 15),
        "delete_post": (50, 15),
        "search_posts": (300, 15),
        "get_post": (900, 15),
        "get_user": (900, 15),
        "search_users": (900, 15),
        "follow_unfollow": (50, 15),
        "like_unlike": (50, 15, 1000),
        "repost_unrepost": (50, 15),
        "bookmark_remove_bookmark": (50, 15),
        "get_bookmarks": (180, 15),
        "get_user_timeline": (900, 15),
        "get_followers_following": (300, 15),
        "get_liking_users": (75, 15),
        "get_trends": (75, 15),
        "create_delete_list": (300, 15),
        "add_remove_list_member": (300, 15),
    }

    # Rate limit key mapping from tool name to rate limit key
    RATE_LIMIT_KEY_MAP = {
        "create_post": "create_post",
        "delete_post": "delete_post",
        "search_posts": "search_posts",
        "get_post": "get_post",
        "get_user": "get_user",
        "search_users": "search_users",
        "follow_user": "follow_unfollow",
        "unfollow_user": "follow_unfollow",
        "like_post": "like_unlike",
        "unlike_post": "like_unlike",
        "repost_post": "repost_unrepost",
        "unrepost_post": "repost_unrepost",
        "bookmark_post": "bookmark_remove_bookmark",
        "remove_bookmark": "bookmark_remove_bookmark",
        "get_bookmarks": "get_bookmarks",
        "get_user_timeline": "get_user_timeline",
        "get_followers": "get_followers_following",
        "get_following": "get_followers_following",
        "get_liking_users": "get_liking_users",
        "get_trends": "get_trends",
        "create_list": "create_delete_list",
        "delete_list": "create_delete_list",
        "add_list_member": "add_remove_list_member",
        "remove_list_member": "add_remove_list_member",
    }

    # Supported WOEIDs
    SUPPORTED_WOEIDS = {1, 23424977, 23424975, 23424856, 23424768, 23424848, 2459115, 44418, 1118370, 2487956}

    def __init__(self, config: dict):
        """Initialize the environment with seed data."""
        self.config = SocialFeedState(**config)
        if not self.config.users:
            self._seed_data()

    def _seed_data(self):
        """Populate seed users, posts, relationships, lists, and trends."""
        self._seed_users()
        self._seed_posts()
        self._seed_relationships()
        self._seed_lists()
        self._seed_trends()

    def _seed_users(self):
        """Create the 10 seed users."""
        self.config.users = {
            "1001": User(
                id="1001", name="Alex Rivera", username="alexrivera",
                created_at="2020-03-15T10:30:00Z", description="Tech journalist covering AI and startups.",
                location="San Francisco", verified=True, verified_type="blue",
                public_metrics=UserPublicMetrics(followers_count=15200, following_count=843, tweet_count=4560),
                profile_image_url="https://example.com/avatars/1001.jpg",
            ),
            "1002": User(
                id="1002", name="Sam Chen", username="samchen",
                created_at="2019-07-22T08:15:00Z", description="Data scientist & Python enthusiast.",
                location="New York",
                public_metrics=UserPublicMetrics(followers_count=3400, following_count=1200, tweet_count=2150),
                profile_image_url="https://example.com/avatars/1002.jpg",
            ),
            "1003": User(
                id="1003", name="Jordan Taylor", username="jt_creates",
                created_at="2021-01-10T14:00:00Z", description="Digital artist and illustrator 🎨",
                location="Los Angeles",
                public_metrics=UserPublicMetrics(followers_count=8900, following_count=567, tweet_count=3200),
                profile_image_url="https://example.com/avatars/1003.jpg",
            ),
            "1004": User(
                id="1004", name="Priya Sharma", username="priyawrites",
                created_at="2018-11-05T09:45:00Z", description='Author of "The Algorithmic Heart"',
                location="London", verified=True, verified_type="blue",
                public_metrics=UserPublicMetrics(followers_count=28500, following_count=1020, tweet_count=6780),
                profile_image_url="https://example.com/avatars/1004.jpg",
            ),
            "1005": User(
                id="1005", name="Marcus Johnson", username="mjohnson_dev",
                created_at="2022-04-18T16:30:00Z", description="Full-stack dev. Building the future.",
                location="Seattle", protected=True,
                public_metrics=UserPublicMetrics(followers_count=1200, following_count=890, tweet_count=890),
                profile_image_url="https://example.com/avatars/1005.jpg",
            ),
            "1006": User(
                id="1006", name="Lee Watanabe", username="leewatanabe",
                created_at="2017-06-30T11:00:00Z", description="Climate researcher. Views my own.",
                location="Tokyo", verified=True, verified_type="blue",
                public_metrics=UserPublicMetrics(followers_count=42100, following_count=2340, tweet_count=12300),
                profile_image_url="https://example.com/avatars/1006.jpg",
            ),
            "1007": User(
                id="1007", name="Emma Foster", username="emma_foster",
                created_at="2020-09-12T13:20:00Z", description="Product manager @ TechCorp",
                location="San Francisco",
                public_metrics=UserPublicMetrics(followers_count=5600, following_count=980, tweet_count=1450),
                profile_image_url="https://example.com/avatars/1007.jpg",
            ),
            "1008": User(
                id="1008", name="Carlos Mendez", username="carlosm",
                created_at="2019-02-28T07:15:00Z", description="Sports photographer 📸",
                location="Chicago",
                public_metrics=UserPublicMetrics(followers_count=18200, following_count=654, tweet_count=9800),
                profile_image_url="https://example.com/avatars/1008.jpg",
            ),
            "1009": User(
                id="1009", name="Agent User", username="agent_user",
                created_at="2023-01-01T00:00:00Z", description="The authenticated agent user",
                location="Virtual", verified=True, verified_type="blue",
                public_metrics=UserPublicMetrics(followers_count=500, following_count=200, tweet_count=100),
                profile_image_url="https://example.com/avatars/1009.jpg",
                subscription_type="Premium",
            ),
            "1010": User(
                id="1010", name="NewsBot", username="newsbot_hq",
                created_at="2016-12-01T06:00:00Z", description="Breaking news and updates 24/7",
                location="Global", verified=True, verified_type="business",
                public_metrics=UserPublicMetrics(followers_count=95000, following_count=10, tweet_count=56000),
                profile_image_url="https://example.com/avatars/1010.jpg",
            ),
        }

    def _seed_posts(self):
        """Create the 12 seed posts."""
        self.config.posts = {
            "2001": Post(
                id="2001", text="Just got early access to the new GPT model. First impressions: mind-blowing. Thread incoming 🧵",
                edit_history_tweet_ids=["2001"], author_id="1001",
                created_at="2024-06-15T10:00:00Z", conversation_id="2001",
                public_metrics=PostMetrics(retweet_count=450, reply_count=230, like_count=1500, quote_count=89, bookmark_count=620, impression_count=45000),
                source="Twitter Web App",
            ),
            "2002": Post(
                id="2002", text="Python tip: use `functools.lru_cache` for memoization. Your recursive functions will thank you.",
                edit_history_tweet_ids=["2002"], author_id="1002",
                created_at="2024-06-15T10:15:00Z", conversation_id="2002",
                public_metrics=PostMetrics(retweet_count=230, reply_count=45, like_count=890, quote_count=34, bookmark_count=410, impression_count=23000),
                source="Twitter for iPhone",
            ),
            "2003": Post(
                id="2003", text="New piece just finished! Acrylic on canvas, 36x48. 'Digital Dawn' 🎨",
                edit_history_tweet_ids=["2003"], author_id="1003",
                created_at="2024-06-15T10:30:00Z", conversation_id="2003",
                public_metrics=PostMetrics(retweet_count=450, reply_count=67, like_count=2100, quote_count=120, bookmark_count=890, impression_count=67000),
                source="Twitter for Android",
            ),
            "2004": Post(
                id="2004", text="Chapter 12 done. The protagonist finally confronts the AI that's been haunting her. Only 3 chapters left!",
                edit_history_tweet_ids=["2004"], author_id="1004",
                created_at="2024-06-15T11:00:00Z", conversation_id="2004",
                public_metrics=PostMetrics(retweet_count=560, reply_count=180, like_count=3200, quote_count=200, bookmark_count=1500, impression_count=89000),
                source="Twitter Web App",
            ),
            "2005": Post(
                id="2005", text="Working on something exciting. Can't say much yet but it involves Rust and web assembly.",
                edit_history_tweet_ids=["2005"], author_id="1005",
                created_at="2024-06-15T11:30:00Z", conversation_id="2005",
                public_metrics=PostMetrics(retweet_count=78, reply_count=56, like_count=234, quote_count=12, bookmark_count=89, impression_count=5600),
                source="Twitter for Mac",
            ),
            "2006": Post(
                id="2006", text="New study confirms: Arctic sea ice minimum reached record low this September. We need urgent action.",
                edit_history_tweet_ids=["2006"], author_id="1006",
                created_at="2024-06-15T12:00:00Z", conversation_id="2006",
                public_metrics=PostMetrics(retweet_count=2100, reply_count=890, like_count=4500, quote_count=560, bookmark_count=2300, impression_count=156000),
                source="Twitter Web App",
            ),
            "2007": Post(
                id="2007", text="Great product launch today! The team crushed it. 🚀 Key metric: 40% faster load times.",
                edit_history_tweet_ids=["2007"], author_id="1007",
                created_at="2024-06-15T12:30:00Z", conversation_id="2007",
                reply_settings="followers",
                public_metrics=PostMetrics(retweet_count=156, reply_count=89, like_count=670, quote_count=34, bookmark_count=210, impression_count=18000),
                source="Twitter for iPhone",
            ),
            "2008": Post(
                id="2008", text="Incredible shot from last night's game. The lighting was perfect. 📸",
                edit_history_tweet_ids=["2008"], author_id="1008",
                created_at="2024-06-15T13:00:00Z", conversation_id="2008",
                public_metrics=PostMetrics(retweet_count=890, reply_count=120, like_count=3400, quote_count=230, bookmark_count=760, impression_count=95000),
                source="Twitter for Android",
            ),
            "2009": Post(
                id="2009", text="Replying to: @samchen — Great tip! I'd add that `cachetools` is also excellent for more complex caching patterns.",
                edit_history_tweet_ids=["2009"], author_id="1001",
                created_at="2024-06-15T10:20:00Z", conversation_id="2002",
                in_reply_to_user_id="1002",
                referenced_tweets=[ReferencedTweet(type="replied_to", id="2002")],
                public_metrics=PostMetrics(retweet_count=8, reply_count=12, like_count=45, quote_count=0, bookmark_count=15, impression_count=1200),
                source="Twitter Web App",
            ),
            "2010": Post(
                id="2010", text="BREAKING: Major tech companies announce joint AI safety framework. Details to follow.",
                edit_history_tweet_ids=["2010"], author_id="1010",
                created_at="2024-06-15T14:00:00Z", conversation_id="2010",
                public_metrics=PostMetrics(retweet_count=3400, reply_count=1500, like_count=8900, quote_count=890, bookmark_count=5600, impression_count=450000),
                source="NewsBot Publisher",
            ),
            "2011": Post(
                id="2011", text="",
                edit_history_tweet_ids=["2011"], author_id="1004",
                created_at="2024-06-15T11:05:00Z", conversation_id="2004",
                referenced_tweets=[ReferencedTweet(type="retweeted", id="2004")],
                public_metrics=PostMetrics(retweet_count=0, reply_count=23, like_count=450, quote_count=67, bookmark_count=120, impression_count=15000),
                source="Twitter for iPhone",
            ),
            "2012": Post(
                id="2012", text="Check out @jt_creates' new piece 'Digital Dawn' — absolutely stunning work!",
                edit_history_tweet_ids=["2012"], author_id="1003",
                created_at="2024-06-15T10:35:00Z", conversation_id="2003",
                referenced_tweets=[ReferencedTweet(type="quoted", id="2003")],
                public_metrics=PostMetrics(retweet_count=230, reply_count=34, like_count=890, quote_count=45, bookmark_count=310, impression_count=28000),
                source="Twitter for Android",
            ),
        }

    def _seed_relationships(self):
        """Set up pre-existing follow relationships.

        Seed public_metrics (followers_count, following_count) reflect TOTAL counts
        including untracked background users. The following dict tracks only
        explicitly-known relationships; seed metrics are preserved as baselines.
        """
        self.config.following["1009"] = sorted(["1001", "1002", "1003", "1004", "1005", "1006", "1010"])
        self.config.following["1001"] = sorted(["1002", "1004", "1009", "1006"])

    def _seed_lists(self):
        """Create a seed list owned by user 1001 (non-agent) so that non-owned list operations are testable."""
        lst = ListItem(
            id="1",
            name="Tech Journalists",
            description="Top voices in tech journalism",
            private=False,
            owner_id="1001",
            created_at="2024-06-10T08:00:00Z",
        )
        self.config.lists["1"] = lst
        self.config.list_members["1"] = sorted(["1002", "1004", "1006"])

    def _seed_trends(self):
        """Create trending topics for supported WOEIDs."""
        self.config.trends_by_woeid = {
            1: [
                Trend(trend_name="#AI", tweet_count=125000, woeid=1),
                Trend(trend_name="#ClimateChange", tweet_count=89000, woeid=1),
                Trend(trend_name="#TechNews", tweet_count=72000, woeid=1),
                Trend(trend_name="#Python", tweet_count=45000, woeid=1),
                Trend(trend_name="#DigitalArt", tweet_count=38000, woeid=1),
                Trend(trend_name="#Sports", tweet_count=95000, woeid=1),
                Trend(trend_name="#BreakingNews", tweet_count=150000, woeid=1),
                Trend(trend_name="#Photography", tweet_count=56000, woeid=1),
                Trend(trend_name="#Startup", tweet_count=34000, woeid=1),
                Trend(trend_name="#DataScience", tweet_count=29000, woeid=1),
            ],
            23424977: [
                Trend(trend_name="#Election2024", tweet_count=98000, woeid=23424977),
                Trend(trend_name="#Tech", tweet_count=67000, woeid=23424977),
                Trend(trend_name="#NBAFinals", tweet_count=82000, woeid=23424977),
                Trend(trend_name="#SiliconValley", tweet_count=34000, woeid=23424977),
                Trend(trend_name="#MLB", tweet_count=45000, woeid=23424977),
            ],
            23424975: [
                Trend(trend_name="#RoyalFamily", tweet_count=45000, woeid=23424975),
                Trend(trend_name="#Brexit", tweet_count=23000, woeid=23424975),
                Trend(trend_name="#PremierLeague", tweet_count=78000, woeid=23424975),
                Trend(trend_name="#LondonTech", tweet_count=12000, woeid=23424975),
            ],
            23424856: [
                Trend(trend_name="#Anime", tweet_count=92000, woeid=23424856),
                Trend(trend_name="#Technology", tweet_count=56000, woeid=23424856),
                Trend(trend_name="#Gaming", tweet_count=78000, woeid=23424856),
            ],
            23424768: [
                Trend(trend_name="#Carnival", tweet_count=67000, woeid=23424768),
                Trend(trend_name="#Futebol", tweet_count=89000, woeid=23424768),
            ],
            23424848: [
                Trend(trend_name="#Bollywood", tweet_count=72000, woeid=23424848),
                Trend(trend_name="#Cricket", tweet_count=91000, woeid=23424848),
                Trend(trend_name="#StartupIndia", tweet_count=34000, woeid=23424848),
            ],
            2459115: [
                Trend(trend_name="#NYCFashion", tweet_count=23000, woeid=2459115),
                Trend(trend_name="#Broadway", tweet_count=15000, woeid=2459115),
                Trend(trend_name="#NYTech", tweet_count=12000, woeid=2459115),
            ],
            44418: [
                Trend(trend_name="#LondonWeather", tweet_count=18000, woeid=44418),
                Trend(trend_name="#WestEnd", tweet_count=12000, woeid=44418),
            ],
            1118370: [
                Trend(trend_name="#Shibuya", tweet_count=34000, woeid=1118370),
                Trend(trend_name="#TokyoNight", tweet_count=28000, woeid=1118370),
            ],
            2487956: [
                Trend(trend_name="#SFBay", tweet_count=16000, woeid=2487956),
                Trend(trend_name="#StartupLife", tweet_count=11000, woeid=2487956),
            ],
        }

    # ----------------------------------------------------------
    # Helper Methods
    # ----------------------------------------------------------

    def _get_auth_user_id(self) -> str:
        return self.config.authenticated_user_id

    def _get_next_post_id(self) -> str:
        nid = self.config.next_post_id
        self.config.next_post_id = nid + 1
        return str(nid)

    def _get_next_media_key(self) -> str:
        mid = self.config.next_media_id
        self.config.next_media_id = mid + 1
        return f"{self._get_auth_user_id()}_{mid}"

    def _get_next_poll_id(self) -> str:
        pid = self.config.next_poll_id
        self.config.next_poll_id = pid + 1
        return str(pid)

    def _get_next_list_id(self) -> str:
        lid = self.config.next_list_id
        self.config.next_list_id = lid + 1
        return str(lid)

    def _get_current_time(self) -> str:
        return self.config.current_time

    def _user_exists(self, user_id: str) -> bool:
        return user_id in self.config.users

    def _get_post(self, post_id: str) -> Optional[Post]:
        if post_id in self.config.posts and post_id not in self.config.deleted_posts:
            return self.config.posts[post_id]
        return None

    def _get_user(self, user_id: str) -> Optional[User]:
        return self.config.users.get(user_id)

    def _is_following(self, follower_id: str, followed_id: str) -> bool:
        following_list = self.config.following.get(follower_id, [])
        return followed_id in following_list

    def _can_view_post(self, post: Post) -> bool:
        auth_id = self._get_auth_user_id()
        author = self._get_user(post.author_id)
        if author and author.protected:
            if post.author_id == auth_id:
                return True
            return self._is_following(auth_id, post.author_id)
        return True

    # ----------------------------------------------------------
    # Rate limit helpers (check runs early, record only after validation)
    # ----------------------------------------------------------

    def _rate_limit_check(self, tool_name: str) -> None:
        """Check whether the rate limit has been reached (read-only). Raises if exceeded."""
        rl_key = self.RATE_LIMIT_KEY_MAP.get(tool_name)
        if rl_key is None:
            return
        limits = self.RATE_LIMITS.get(rl_key)
        if limits is None:
            return

        limit_15min = limits[0]
        window_minutes = limits[1]
        limit_24h = limits[2] if len(limits) > 2 else None
        current_time = self._get_current_time()
        hits = self.config.rate_limit_hits.get(rl_key, [])

        # Prune old entries (outside window)
        fresh_hits = [ts for ts in hits if self._time_diff_minutes(current_time, ts) < window_minutes]

        if len(fresh_hits) >= limit_15min:
            raise ValueError({
                "error": {"code": 429, "message": f"Rate limit exceeded for {tool_name}. Limit: {limit_15min} per {window_minutes} minutes."}
            })

        if limit_24h is not None:
            day_hits = [ts for ts in hits if self._time_diff_minutes(current_time, ts) < 1440]
            if len(day_hits) >= limit_24h:
                raise ValueError({
                    "error": {"code": 429, "message": f"Daily rate limit exceeded for {tool_name}. Limit: {limit_24h} per 24 hours."}
                })

    def _rate_limit_record(self, tool_name: str) -> None:
        """Record a rate-limit hit (call only after all validation passes)."""
        rl_key = self.RATE_LIMIT_KEY_MAP.get(tool_name)
        if rl_key is None:
            return
        current_time = self._get_current_time()
        hits = self.config.rate_limit_hits.get(rl_key, [])
        # Prune stale entries for cleanliness
        window_minutes = self.RATE_LIMITS[rl_key][1] if rl_key in self.RATE_LIMITS else 15
        hits = [ts for ts in hits if self._time_diff_minutes(current_time, ts) < window_minutes]
        hits.append(current_time)
        self.config.rate_limit_hits[rl_key] = hits

    def _time_diff_minutes(self, later: str, earlier: str) -> float:
        if later == earlier:
            return 0.0

        def _parse_iso(s: str):
            parts = s.replace("Z", "").split("T")
            date_part = parts[0]
            time_part = parts[1] if len(parts) > 1 else "00:00:00"
            y, m, d = [int(x) for x in date_part.split("-")]
            h, mi, sec = [int(x) for x in time_part.split(":")]
            return (y, m, d, h, mi, sec)

        lt = _parse_iso(later)
        et = _parse_iso(earlier)
        later_total = lt[0]*525600 + lt[1]*43200 + lt[2]*1440 + lt[3]*60 + lt[4] + lt[5]/60.0
        earlier_total = et[0]*525600 + et[1]*43200 + et[2]*1440 + et[3]*60 + et[4] + et[5]/60.0
        return later_total - earlier_total

    def _compute_connection_status(self, user_id: str) -> List[str]:
        auth_id = self._get_auth_user_id()
        if user_id == auth_id:
            return []
        status = []
        if self._is_following(auth_id, user_id):
            status.append("following")
        if self._is_following(user_id, auth_id):
            status.append("followed_by")
        return status

    def _build_user_response(self, user_id: str) -> dict:
        user = self._get_user(user_id)
        if user is None:
            raise ValueError({"error": {"code": 404, "message": "User not found."}})
        user_dict = user.model_dump()
        user_dict["connection_status"] = self._compute_connection_status(user_id)
        return user_dict

    def _paginate(self, items: List, max_results: int, pagination_token: Optional[str]) -> Tuple[List, Optional[str]]:
        start_idx = 0
        if pagination_token is not None:
            try:
                start_idx = int(pagination_token)
            except ValueError:
                start_idx = 0
        end_idx = start_idx + max_results
        page = items[start_idx:end_idx]
        next_token = str(end_idx) if end_idx < len(items) else None
        return page, next_token

    def _advance_time_internal(self, minutes: int) -> str:
        """Advance current_time by the given number of minutes and return the new time."""
        cur = self._get_current_time()
        parts = cur.replace("Z", "").split("T")
        date_part = parts[0]
        time_part = parts[1] if len(parts) > 1 else "00:00:00"
        y, m, d = [int(x) for x in date_part.split("-")]
        h, mi, sec = [int(x) for x in time_part.split(":")]

        total_minutes = h * 60 + mi + minutes
        extra_days = total_minutes // (24 * 60)
        new_hour = (total_minutes // 60) % 24
        new_minute = total_minutes % 60
        new_day = d + extra_days

        new_time = f"{y:04d}-{m:02d}-{new_day:02d}T{new_hour:02d}:{new_minute:02d}:{sec:02d}Z"
        self.config.current_time = new_time
        return new_time

    def _refresh_poll_statuses(self):
        """Check all polls and close any whose end_datetime has passed current_time."""
        cur = self._get_current_time()
        for poll in self.config.polls.values():
            if poll.voting_status == "open" and self._time_diff_minutes(cur, poll.end_datetime) >= 0:
                poll.voting_status = "closed"

    # ----------------------------------------------------------
    # Post Management Tools
    # ----------------------------------------------------------

    @tool
    def create_post(self, text: str, reply: Optional[dict] = None, quote_tweet_id: Optional[str] = None,
                    media: Optional[dict] = None, poll: Optional[dict] = None,
                    reply_settings: str = "everyone", possibly_sensitive: bool = False,
                    lang: Optional[str] = None, source: Optional[str] = None,
                    note_tweet: Optional[dict] = None, withheld: Optional[dict] = None) -> dict:
        """Creates a new Post for the authenticated user.

        Args:
            text: The text content of the Post (1-280 characters).
            reply: Optional dict with in_reply_to_tweet_id string.
            quote_tweet_id: Optional Post ID to quote.
            media: Optional dict with media_ids list.
            poll: Optional dict with options list and duration_minutes int.
            reply_settings: One of everyone, mentioned_users, followers.
            possibly_sensitive: Whether the content may be sensitive.
            lang: Optional BCP47 language tag.
            source: Optional source app name (default "SocialFeed").
            note_tweet: Optional long-form post content dict.
            withheld: Optional withholding details dict.

        Returns:
            dict with the created Post data.
        """
        self._rate_limit_check("create_post")
        auth_id = self._get_auth_user_id()

        # --- Validation ---
        if not text or len(text) < 1:
            raise ValueError({"error": {"code": 400, "message": "Post text must be between 1 and 280 characters."}})
        if len(text) > 280:
            raise ValueError({"error": {"code": 400, "message": "Post text must be between 1 and 280 characters."}})

        if reply_settings not in ("everyone", "mentioned_users", "followers"):
            raise ValueError({"error": {"code": 400, "message": f"Invalid reply_settings: {reply_settings}."}})

        if poll is not None:
            options = poll.get("options", [])
            if len(options) < 2 or len(options) > 4:
                raise ValueError({"error": {"code": 400, "message": "Poll must have between 2 and 4 options."}})
            duration = poll.get("duration_minutes", 1440)
            if duration < 5 or duration > 10080:
                raise ValueError({"error": {"code": 400, "message": "Poll duration_minutes must be between 5 and 10080."}})

        # Validate media_ids exist if provided
        if media is not None:
            for mid in media.get("media_ids", []):
                if mid not in self.config.media:
                    raise ValueError({"error": {"code": 400, "message": f"Media key {mid} not found."}})

        in_reply_to_tweet_id = None
        if reply is not None:
            in_reply_to_tweet_id = reply.get("in_reply_to_tweet_id")
            if in_reply_to_tweet_id is None:
                raise ValueError({"error": {"code": 400, "message": "reply object must contain in_reply_to_tweet_id."}})

        conversation_id = None
        referenced_tweets = []
        in_reply_to_user_id = None

        if in_reply_to_tweet_id:
            parent_post = self._get_post(in_reply_to_tweet_id)
            if parent_post is None:
                raise ValueError({"error": {"code": 400, "message": f"Parent post {in_reply_to_tweet_id} not found."}})
            if not self._can_view_post(parent_post):
                raise ValueError({"error": {"code": 403, "message": "Cannot reply to a post from a protected user who doesn't follow you."}})

            if parent_post.reply_settings == "mentioned_users":
                parent_author = self._get_user(parent_post.author_id)
                if parent_author and f"@{parent_author.username}" not in text:
                    raise ValueError({"error": {"code": 403, "message": f"You must mention @{parent_author.username} in your reply."}})
            elif parent_post.reply_settings == "followers":
                if auth_id != parent_post.author_id and not self._is_following(auth_id, parent_post.author_id):
                    raise ValueError({"error": {"code": 403, "message": "You must follow the author to reply to this post."}})

            conversation_id = parent_post.conversation_id
            in_reply_to_user_id = parent_post.author_id
            referenced_tweets.append(ReferencedTweet(type="replied_to", id=in_reply_to_tweet_id))

        if quote_tweet_id:
            quote_post = self._get_post(quote_tweet_id)
            if quote_post is None:
                raise ValueError({"error": {"code": 400, "message": f"Quoted post {quote_tweet_id} not found."}})
            referenced_tweets.append(ReferencedTweet(type="quoted", id=quote_tweet_id))

        # --- All validation passed: now record rate limit ---
        self._rate_limit_record("create_post")

        post_id = self._get_next_post_id()
        created_at = self._get_current_time()

        if conversation_id is None:
            conversation_id = post_id

        # Create poll entity
        poll_obj = None
        poll_id = None
        if poll is not None:
            poll_id = self._get_next_poll_id()
            poll_options = [PollOption(position=i, label=opt, votes=0) for i, opt in enumerate(poll.get("options", []))]
            duration = poll.get("duration_minutes", 1440)
            end_dt = self._compute_end_datetime(created_at, duration)
            poll_obj = Poll(id=poll_id, options=poll_options, duration_minutes=duration,
                            end_datetime=end_dt, voting_status="open")
            self.config.polls[poll_id] = poll_obj

        # Build attachments
        attachments_obj = None
        if media is not None or poll_obj is not None:
            att = {}
            if media is not None:
                att["media_keys"] = media.get("media_ids", [])
            if poll_obj is not None:
                att["poll_ids"] = [poll_obj.id]
            if att:
                attachments_obj = PostAttachments(**att)

        new_post = Post(
            id=post_id, text=text, edit_history_tweet_ids=[post_id],
            author_id=auth_id, created_at=created_at, conversation_id=conversation_id,
            in_reply_to_user_id=in_reply_to_user_id, referenced_tweets=referenced_tweets,
            attachments=attachments_obj, public_metrics=PostMetrics(),
            reply_settings=reply_settings, possibly_sensitive=possibly_sensitive,
            lang=lang, note_tweet=note_tweet, source=source or "SocialFeed",
            withheld=withheld,
        )
        self.config.posts[post_id] = new_post

        # Increment parent reply_count/quote_count and author tweet_count
        if in_reply_to_tweet_id:
            parent = self._get_post(in_reply_to_tweet_id)
            if parent:
                parent.public_metrics.reply_count += 1
        if quote_tweet_id:
            qp = self._get_post(quote_tweet_id)
            if qp:
                qp.public_metrics.quote_count += 1

        author = self._get_user(auth_id)
        if author:
            author.public_metrics.tweet_count += 1

        return {"data": new_post.model_dump()}

    def _compute_end_datetime(self, start: str, duration_minutes: int) -> str:
        parts = start.replace("Z", "").split("T")
        date_part = parts[0]
        time_part = parts[1] if len(parts) > 1 else "00:00:00"
        y, m, d = [int(x) for x in date_part.split("-")]
        h, mi, sec = [int(x) for x in time_part.split(":")]

        total_minutes = h * 60 + mi + duration_minutes
        new_hour = (total_minutes // 60) % 24
        new_day = d + (total_minutes // (24 * 60))
        new_minute = total_minutes % 60

        return f"{y:04d}-{m:02d}-{new_day:02d}T{new_hour:02d}:{new_minute:02d}:{sec:02d}Z"

    @tool
    def delete_post(self, post_id: str) -> dict:
        """Deletes a Post owned by the authenticated user.

        Args:
            post_id: The ID of the Post to delete.

        Returns:
            dict with deleted: true.
        """
        self._rate_limit_check("delete_post")
        auth_id = self._get_auth_user_id()
        post = self.config.posts.get(post_id)

        if post is None or post_id in self.config.deleted_posts:
            raise ValueError({"error": {"code": 404, "message": "Post not found."}})
        if post.author_id != auth_id:
            raise ValueError({"error": {"code": 403, "message": "You do not own this post."}})

        self._rate_limit_record("delete_post")

        self.config.deleted_posts.add(post_id)

        # Decrement parent metrics
        for ref in post.referenced_tweets:
            parent = self.config.posts.get(ref.id)
            if parent and ref.id not in self.config.deleted_posts:
                if ref.type == "replied_to":
                    parent.public_metrics.reply_count = max(0, parent.public_metrics.reply_count - 1)
                elif ref.type == "retweeted":
                    parent.public_metrics.retweet_count = max(0, parent.public_metrics.retweet_count - 1)
                elif ref.type == "quoted":
                    parent.public_metrics.quote_count = max(0, parent.public_metrics.quote_count - 1)

        author = self._get_user(auth_id)
        if author:
            author.public_metrics.tweet_count = max(0, author.public_metrics.tweet_count - 1)

        return {"data": {"deleted": True}}

    @tool
    def get_post(self, post_id: str) -> dict:
        """Retrieves a single Post by ID.

        Args:
            post_id: ID of the Post to retrieve.

        Returns:
            dict with the Post data.
        """
        self._rate_limit_check("get_post")

        post = self._get_post(post_id)
        if post is None:
            raise ValueError({"error": {"code": 404, "message": "Post not found."}})
        if not self._can_view_post(post):
            raise ValueError({"error": {"code": 403, "message": "You cannot view this post (author is protected)."}})

        self._rate_limit_record("get_post")
        return {"data": post.model_dump()}

    @tool
    def search_posts(self, query: str, max_results: int = 10, next_token: Optional[str] = None,
                     sort_order: str = "recency") -> dict:
        """Search for Posts matching a query.

        Args:
            query: Search query (max 512 chars).
            max_results: Number of results per page (10-100).
            next_token: Pagination token from a previous response.
            sort_order: One of recency or relevancy.

        Returns:
            dict with data and meta.
        """
        self._rate_limit_check("search_posts")

        if not query or len(query) < 1:
            raise ValueError({"error": {"code": 400, "message": "Query cannot be empty."}})
        if len(query) > 512:
            raise ValueError({"error": {"code": 400, "message": "Query must be at most 512 characters."}})
        if max_results < 10 or max_results > 100:
            max_results = 10
        if sort_order not in ("recency", "relevancy"):
            sort_order = "recency"

        self._rate_limit_record("search_posts")

        search_text = query.lower()
        from_user_id = None
        to_user_id = None

        from_match = re.search(r'from:(\S+)', search_text)
        if from_match:
            username = from_match.group(1)
            for uid, u in self.config.users.items():
                if u.username.lower() == username:
                    from_user_id = uid
                    break

        to_match = re.search(r'to:(\S+)', search_text)
        if to_match:
            username = to_match.group(1)
            for uid, u in self.config.users.items():
                if u.username.lower() == username:
                    to_user_id = uid
                    break

        hashtag = None
        hashtag_match = re.search(r'#(\w+)', search_text)
        if hashtag_match:
            hashtag = hashtag_match.group(1).lower()

        lang_filter = None
        lang_match = re.search(r'lang:(\w+)', search_text)
        if lang_match:
            lang_filter = lang_match.group(1)

        clean_query = re.sub(r'(from:\S+|to:\S+|#\w+|lang:\w+)', '', search_text).strip()

        matching_posts = []
        for pid, post in self.config.posts.items():
            if pid in self.config.deleted_posts:
                continue
            if not self._can_view_post(post):
                continue

            post_text = post.text.lower()

            if from_user_id and post.author_id != from_user_id:
                continue
            if to_user_id:
                if post.in_reply_to_user_id != to_user_id:
                    continue
            if hashtag and f"#{hashtag}" not in post_text:
                continue
            if lang_filter and post.lang is not None and post.lang != lang_filter:
                continue

            if clean_query:
                terms = clean_query.split()
                if not all(term in post_text for term in terms):
                    continue

            matching_posts.append(post)

        if sort_order == "recency":
            matching_posts.sort(key=lambda p: p.created_at, reverse=True)
        else:
            matching_posts.sort(key=lambda p: (
                p.public_metrics.like_count + p.public_metrics.retweet_count +
                p.public_metrics.reply_count + p.public_metrics.quote_count
            ), reverse=True)

        page, nxt = self._paginate(matching_posts, max_results, next_token)

        return {
            "data": [p.model_dump() for p in page],
            "meta": {"result_count": len(page), "next_token": nxt}
        }

    # ----------------------------------------------------------
    # User Operations Tools
    # ----------------------------------------------------------

    @tool
    def get_user(self, user_id: Optional[str] = None, username: Optional[str] = None) -> dict:
        """Look up a User by ID or username.

        Args:
            user_id: The ID of the user to retrieve.
            username: The username (handle) of the user to retrieve.

        Returns:
            dict with the User data.
        """
        self._rate_limit_check("get_user")

        target_id = None
        if user_id:
            target_id = user_id
        elif username:
            for uid, u in self.config.users.items():
                if u.username == username:
                    target_id = uid
                    break
        else:
            raise ValueError({"error": {"code": 400, "message": "Provide either user_id or username."}})

        if target_id is None or not self._user_exists(target_id):
            raise ValueError({"error": {"code": 404, "message": "User not found."}})

        self._rate_limit_record("get_user")
        return {"data": self._build_user_response(target_id)}

    @tool
    def get_authenticated_user(self) -> dict:
        """Returns the authenticated user profile.

        Returns:
            dict with the authenticated User data.
        """
        self._rate_limit_check("get_user")
        auth_id = self._get_auth_user_id()
        self._rate_limit_record("get_user")
        return {"data": self._build_user_response(auth_id)}

    @tool
    def search_users(self, query: str, max_results: int = 10) -> dict:
        """Search for Users by keyword.

        Args:
            query: Search keyword (min 1 character).
            max_results: Maximum number of results (1-1000).

        Returns:
            dict with data and meta.
        """
        self._rate_limit_check("search_users")

        if not query or len(query) < 1:
            raise ValueError({"error": {"code": 400, "message": "Query cannot be empty."}})
        if max_results < 1:
            max_results = 1
        if max_results > 1000:
            max_results = 1000

        self._rate_limit_record("search_users")

        q = query.lower()
        matching = []
        for uid, user in self.config.users.items():
            if q in user.name.lower() or q in user.username.lower() or (user.description and q in user.description.lower()):
                matching.append(user)

        matching.sort(key=lambda u: u.username)
        page = matching[:max_results]

        return {
            "data": [self._build_user_response(u.id) for u in page],
            "meta": {"result_count": len(page)}
        }

    @tool
    def follow_user(self, target_user_id: str) -> dict:
        """Causes the authenticated user to follow a target user.

        Args:
            target_user_id: The ID of the user to follow.

        Returns:
            dict with following status.
        """
        self._rate_limit_check("follow_user")
        auth_id = self._get_auth_user_id()

        if target_user_id == auth_id:
            raise ValueError({"error": {"code": 400, "message": "You cannot follow yourself."}})
        if not self._user_exists(target_user_id):
            raise ValueError({"error": {"code": 404, "message": "Target user not found."}})
        if self._is_following(auth_id, target_user_id):
            raise ValueError({"error": {"code": 403, "message": "You are already following this user."}})

        self._rate_limit_record("follow_user")

        follows = self.config.following.get(auth_id, [])
        follows.append(target_user_id)
        follows.sort()
        self.config.following[auth_id] = follows

        auth_user = self._get_user(auth_id)
        if auth_user:
            auth_user.public_metrics.following_count += 1
        target_user = self._get_user(target_user_id)
        if target_user:
            target_user.public_metrics.followers_count += 1

        return {"data": {"following": True, "pending_follow": False}}

    @tool
    def unfollow_user(self, target_user_id: str) -> dict:
        """Causes the authenticated user to unfollow a target user.

        Args:
            target_user_id: The ID of the user to unfollow.

        Returns:
            dict with following status.
        """
        self._rate_limit_check("unfollow_user")
        auth_id = self._get_auth_user_id()

        if not self._user_exists(target_user_id):
            raise ValueError({"error": {"code": 404, "message": "Target user not found."}})
        if not self._is_following(auth_id, target_user_id):
            raise ValueError({"error": {"code": 400, "message": "You are not currently following this user."}})

        self._rate_limit_record("unfollow_user")

        follows = self.config.following.get(auth_id, [])
        follows = [uid for uid in follows if uid != target_user_id]
        self.config.following[auth_id] = follows

        auth_user = self._get_user(auth_id)
        if auth_user:
            auth_user.public_metrics.following_count = max(0, auth_user.public_metrics.following_count - 1)
        target_user = self._get_user(target_user_id)
        if target_user:
            target_user.public_metrics.followers_count = max(0, target_user.public_metrics.followers_count - 1)

        return {"data": {"following": False}}

    @tool
    def get_user_timeline(self, user_id: str, max_results: int = 10,
                          exclude: Optional[list] = None, pagination_token: Optional[str] = None) -> dict:
        """Returns Posts authored by a specific User.

        Args:
            user_id: User ID whose posts to retrieve.
            max_results: Number of posts per page (5-100).
            exclude: Optional list containing replies and/or retweets to exclude.
            pagination_token: Token for next page.

        Returns:
            dict with data and meta.
        """
        self._rate_limit_check("get_user_timeline")

        if not self._user_exists(user_id):
            raise ValueError({"error": {"code": 404, "message": "User not found."}})

        user = self._get_user(user_id)
        if user and user.protected and user_id != self._get_auth_user_id():
            if not self._is_following(self._get_auth_user_id(), user_id):
                raise ValueError({"error": {"code": 403, "message": "This user's posts are protected."}})

        if max_results < 5:
            max_results = 5
        if max_results > 100:
            max_results = 100

        self._rate_limit_record("get_user_timeline")

        exclude_types = set()
        if exclude:
            for e in exclude:
                exclude_types.add(e.lower())

        user_posts = []
        for pid, post in self.config.posts.items():
            if pid in self.config.deleted_posts:
                continue
            if post.author_id != user_id:
                continue
            if "replies" in exclude_types and post.in_reply_to_user_id is not None:
                continue
            if "retweets" in exclude_types:
                if any(ref.type == "retweeted" for ref in post.referenced_tweets):
                    continue
            user_posts.append(post)

        user_posts.sort(key=lambda p: p.created_at, reverse=True)
        page, nxt = self._paginate(user_posts, max_results, pagination_token)

        newest_id = page[0].id if page else None
        oldest_id = page[-1].id if page else None

        return {
            "data": [p.model_dump() for p in page],
            "meta": {"result_count": len(page), "next_token": nxt, "newest_id": newest_id, "oldest_id": oldest_id}
        }

    # ----------------------------------------------------------
    # Social Actions (Likes, Reposts, Bookmarks)
    # ----------------------------------------------------------

    @tool
    def like_post(self, post_id: str) -> dict:
        """Likes a Post on behalf of the authenticated user.

        Args:
            post_id: ID of the Post to like.

        Returns:
            dict with liked status.
        """
        self._rate_limit_check("like_post")
        auth_id = self._get_auth_user_id()
        post = self._get_post(post_id)

        if post is None:
            raise ValueError({"error": {"code": 404, "message": "Post not found."}})
        if post.author_id == auth_id:
            raise ValueError({"error": {"code": 403, "message": "You cannot like your own post."}})

        self._rate_limit_record("like_post")

        liked = self.config.liked_posts.get(auth_id, [])
        if post_id in liked:
            return {"data": {"liked": True}}

        liked.append(post_id)
        liked.sort()
        self.config.liked_posts[auth_id] = liked
        post.public_metrics.like_count += 1

        return {"data": {"liked": True}}

    @tool
    def unlike_post(self, post_id: str) -> dict:
        """Removes a like from a Post.

        Args:
            post_id: ID of the Post to unlike.

        Returns:
            dict with liked status.
        """
        self._rate_limit_check("unlike_post")
        auth_id = self._get_auth_user_id()
        post = self._get_post(post_id)

        if post is None:
            raise ValueError({"error": {"code": 404, "message": "Post not found."}})

        liked = self.config.liked_posts.get(auth_id, [])
        if post_id not in liked:
            raise ValueError({"error": {"code": 400, "message": "You have not liked this post."}})

        self._rate_limit_record("unlike_post")

        liked = [pid for pid in liked if pid != post_id]
        self.config.liked_posts[auth_id] = liked
        post.public_metrics.like_count = max(0, post.public_metrics.like_count - 1)

        return {"data": {"liked": False}}

    @tool
    def get_liking_users(self, post_id: str, max_results: int = 10) -> dict:
        """Returns Users who liked a Post.

        Args:
            post_id: ID of the Post.
            max_results: Maximum number of users (1-100).

        Returns:
            dict with data and meta.
        """
        self._rate_limit_check("get_liking_users")

        post = self._get_post(post_id)
        if post is None:
            raise ValueError({"error": {"code": 404, "message": "Post not found."}})

        if max_results < 1:
            max_results = 1
        if max_results > 100:
            max_results = 100

        self._rate_limit_record("get_liking_users")

        liking_user_ids = set()
        for uid, liked_list in self.config.liked_posts.items():
            if post_id in liked_list:
                liking_user_ids.add(uid)

        sorted_ids = sorted(liking_user_ids)
        page_ids = sorted_ids[:max_results]
        users_data = [self._build_user_response(uid) for uid in page_ids]

        return {"data": users_data, "meta": {"result_count": len(users_data)}}

    @tool
    def repost_post(self, post_id: str) -> dict:
        """Reposts (retweets) a Post.

        Args:
            post_id: ID of the Post to repost.

        Returns:
            dict with repost status.
        """
        self._rate_limit_check("repost_post")
        auth_id = self._get_auth_user_id()
        original_post = self._get_post(post_id)

        if original_post is None:
            raise ValueError({"error": {"code": 404, "message": "Post not found."}})
        if original_post.author_id == auth_id:
            raise ValueError({"error": {"code": 403, "message": "You cannot repost your own post."}})
        if any(ref.type == "retweeted" for ref in original_post.referenced_tweets):
            raise ValueError({"error": {"code": 403, "message": "Cannot repost a post that is itself a repost."}})

        reposted = self.config.reposted_posts.get(auth_id, [])
        if post_id in reposted:
            raise ValueError({"error": {"code": 403, "message": "You have already reposted this post."}})

        self._rate_limit_record("repost_post")

        new_post_id = self._get_next_post_id()
        created_at = self._get_current_time()

        repost_post = Post(
            id=new_post_id, text="", edit_history_tweet_ids=[new_post_id],
            author_id=auth_id, created_at=created_at,
            conversation_id=original_post.conversation_id,
            referenced_tweets=[ReferencedTweet(type="retweeted", id=post_id)],
            public_metrics=PostMetrics(), source="SocialFeed",
        )
        self.config.posts[new_post_id] = repost_post

        reposted.append(post_id)
        reposted.sort()
        self.config.reposted_posts[auth_id] = reposted

        original_post.public_metrics.retweet_count += 1

        author = self._get_user(auth_id)
        if author:
            author.public_metrics.tweet_count += 1

        return {"data": {"id": new_post_id, "retweeted": True}}

    @tool
    def unrepost_post(self, post_id: str) -> dict:
        """Undoes a repost (retweet).

        Args:
            post_id: ID of the originally reposted Post.

        Returns:
            dict with repost status.
        """
        self._rate_limit_check("unrepost_post")
        auth_id = self._get_auth_user_id()

        reposted = self.config.reposted_posts.get(auth_id, [])
        if post_id not in reposted:
            raise ValueError({"error": {"code": 404, "message": "You have not reposted this post."}})

        self._rate_limit_record("unrepost_post")

        repost_to_delete = None
        for pid, post in self.config.posts.items():
            if pid in self.config.deleted_posts:
                continue
            if post.author_id == auth_id:
                for ref in post.referenced_tweets:
                    if ref.type == "retweeted" and ref.id == post_id:
                        repost_to_delete = pid
                        break

        if repost_to_delete is None:
            raise ValueError({"error": {"code": 404, "message": "Repost not found."}})

        self.config.deleted_posts.add(repost_to_delete)

        reposted = [rid for rid in reposted if rid != post_id]
        self.config.reposted_posts[auth_id] = reposted

        original_post = self.config.posts.get(post_id)
        if original_post and post_id not in self.config.deleted_posts:
            original_post.public_metrics.retweet_count = max(0, original_post.public_metrics.retweet_count - 1)

        author = self._get_user(auth_id)
        if author:
            author.public_metrics.tweet_count = max(0, author.public_metrics.tweet_count - 1)

        return {"data": {"retweeted": False}}

    @tool
    def bookmark_post(self, post_id: str) -> dict:
        """Bookmarks a Post for the authenticated user.

        Args:
            post_id: ID of the Post to bookmark.

        Returns:
            dict with bookmarked status.
        """
        self._rate_limit_check("bookmark_post")
        auth_id = self._get_auth_user_id()
        post = self._get_post(post_id)

        if post is None:
            raise ValueError({"error": {"code": 404, "message": "Post not found."}})

        self._rate_limit_record("bookmark_post")

        bookmarks = self.config.bookmarked_posts.get(auth_id, [])
        if post_id in bookmarks:
            return {"data": {"bookmarked": True}}

        bookmarks.append(post_id)
        bookmarks.sort()
        self.config.bookmarked_posts[auth_id] = bookmarks
        post.public_metrics.bookmark_count += 1

        return {"data": {"bookmarked": True}}

    @tool
    def remove_bookmark(self, post_id: str) -> dict:
        """Removes a bookmark from a Post.

        Args:
            post_id: ID of the Post to remove bookmark from.

        Returns:
            dict with bookmarked status.
        """
        self._rate_limit_check("remove_bookmark")
        auth_id = self._get_auth_user_id()

        bookmarks = self.config.bookmarked_posts.get(auth_id, [])
        if post_id not in bookmarks:
            raise ValueError({"error": {"code": 404, "message": "Post is not bookmarked."}})

        self._rate_limit_record("remove_bookmark")

        bookmarks = [bid for bid in bookmarks if bid != post_id]
        self.config.bookmarked_posts[auth_id] = bookmarks

        post = self.config.posts.get(post_id)
        if post and post_id not in self.config.deleted_posts:
            post.public_metrics.bookmark_count = max(0, post.public_metrics.bookmark_count - 1)

        return {"data": {"bookmarked": False}}

    @tool
    def get_bookmarks(self, max_results: int = 10, pagination_token: Optional[str] = None) -> dict:
        """Returns Posts bookmarked by the authenticated user.

        Args:
            max_results: Maximum number of posts (1-100).
            pagination_token: Token for next page.

        Returns:
            dict with data and meta.
        """
        self._rate_limit_check("get_bookmarks")

        if max_results < 1:
            max_results = 1
        if max_results > 100:
            max_results = 100

        self._rate_limit_record("get_bookmarks")

        auth_id = self._get_auth_user_id()
        bookmarks = self.config.bookmarked_posts.get(auth_id, [])

        valid_bookmarks = []
        for pid in bookmarks:
            post = self._get_post(pid)
            if post and self._can_view_post(post):
                valid_bookmarks.append(post)

        valid_bookmarks.sort(key=lambda p: p.created_at, reverse=True)
        page, nxt = self._paginate(valid_bookmarks, max_results, pagination_token)

        return {
            "data": [p.model_dump() for p in page],
            "meta": {"result_count": len(page), "next_token": nxt}
        }

    # ----------------------------------------------------------
    # Lists Tools
    # ----------------------------------------------------------

    @tool
    def create_list(self, name: str, description: Optional[str] = None, private: bool = False) -> dict:
        """Creates a new List owned by the authenticated user.

        Args:
            name: List name (1-25 characters).
            description: Optional description (max 100 characters).
            private: Whether the list is private.

        Returns:
            dict with the created List data.
        """
        self._rate_limit_check("create_list")

        if not name or len(name) < 1:
            raise ValueError({"error": {"code": 400, "message": "List name cannot be empty."}})
        if len(name) > 25:
            raise ValueError({"error": {"code": 400, "message": "List name must be at most 25 characters."}})
        if description is not None and len(description) > 100:
            raise ValueError({"error": {"code": 400, "message": "List description must be at most 100 characters."}})

        self._rate_limit_record("create_list")

        auth_id = self._get_auth_user_id()
        list_id = self._get_next_list_id()
        created_at = self._get_current_time()

        new_list = ListItem(
            id=list_id, name=name, description=description, private=private,
            owner_id=auth_id, created_at=created_at,
        )
        self.config.lists[list_id] = new_list
        self.config.list_members[list_id] = []

        auth_user = self._get_user(auth_id)
        if auth_user:
            auth_user.public_metrics.listed_count += 1

        return {"data": new_list.model_dump()}

    @tool
    def get_list(self, list_id: str) -> dict:
        """Returns a List by ID.

        Args:
            list_id: ID of the List to retrieve.

        Returns:
            dict with the List data.
        """
        lst = self.config.lists.get(list_id)
        if lst is None:
            raise ValueError({"error": {"code": 404, "message": "List not found."}})
        return {"data": lst.model_dump()}

    @tool
    def delete_list(self, list_id: str) -> dict:
        """Deletes a List owned by authenticated user.

        Args:
            list_id: ID of the List to delete.

        Returns:
            dict with deleted status.
        """
        self._rate_limit_check("delete_list")

        lst = self.config.lists.get(list_id)
        if lst is None:
            raise ValueError({"error": {"code": 404, "message": "List not found."}})

        auth_id = self._get_auth_user_id()
        if lst.owner_id != auth_id:
            raise ValueError({"error": {"code": 403, "message": "You do not own this list."}})

        self._rate_limit_record("delete_list")

        del self.config.lists[list_id]
        if list_id in self.config.list_members:
            del self.config.list_members[list_id]

        auth_user = self._get_user(auth_id)
        if auth_user:
            auth_user.public_metrics.listed_count = max(0, auth_user.public_metrics.listed_count - 1)

        return {"data": {"deleted": True}}

    @tool
    def add_list_member(self, list_id: str, user_id: str) -> dict:
        """Adds a User to a List.

        Args:
            list_id: ID of the List.
            user_id: ID of the User to add.

        Returns:
            dict with membership status.
        """
        self._rate_limit_check("add_list_member")

        lst = self.config.lists.get(list_id)
        if lst is None:
            raise ValueError({"error": {"code": 404, "message": "List not found."}})
        if not self._user_exists(user_id):
            raise ValueError({"error": {"code": 404, "message": "User not found."}})

        auth_id = self._get_auth_user_id()
        if lst.owner_id != auth_id:
            raise ValueError({"error": {"code": 403, "message": "You do not own this list."}})

        self._rate_limit_record("add_list_member")

        members = self.config.list_members.get(list_id, [])
        if user_id in members:
            return {"data": {"is_member": True}}

        members.append(user_id)
        members.sort()
        self.config.list_members[list_id] = members
        lst.member_count = len(members)

        return {"data": {"is_member": True}}

    @tool
    def remove_list_member(self, list_id: str, user_id: str) -> dict:
        """Removes a User from a List.

        Args:
            list_id: ID of the List.
            user_id: ID of the User to remove.

        Returns:
            dict with membership status.
        """
        self._rate_limit_check("remove_list_member")

        lst = self.config.lists.get(list_id)
        if lst is None:
            raise ValueError({"error": {"code": 404, "message": "List not found."}})

        members = self.config.list_members.get(list_id, [])
        if user_id not in members:
            raise ValueError({"error": {"code": 404, "message": "User is not a member of this list."}})

        self._rate_limit_record("remove_list_member")

        members = [mid for mid in members if mid != user_id]
        self.config.list_members[list_id] = members
        lst.member_count = len(members)

        return {"data": {"is_member": False}}

    @tool
    def get_list_members(self, list_id: str, max_results: int = 10) -> dict:
        """Returns members of a List.

        Args:
            list_id: ID of the List.
            max_results: Maximum number of members (1-100).

        Returns:
            dict with data and meta.
        """
        lst = self.config.lists.get(list_id)
        if lst is None:
            raise ValueError({"error": {"code": 404, "message": "List not found."}})

        if max_results < 1:
            max_results = 1
        if max_results > 100:
            max_results = 100

        members = self.config.list_members.get(list_id, [])
        page_ids = members[:max_results]
        users_data = [self._build_user_response(uid) for uid in page_ids]

        return {"data": users_data, "meta": {"result_count": len(users_data)}}

    # ----------------------------------------------------------
    # Trends Tools
    # ----------------------------------------------------------

    @tool
    def get_trends(self, woeid: int = 1) -> dict:
        """Returns trending topics for a WOEID location.

        Args:
            woeid: WOEID location identifier (default 1 for worldwide).

        Returns:
            dict with data containing trending topics.
        """
        self._rate_limit_check("get_trends")

        if woeid not in self.SUPPORTED_WOEIDS:
            raise ValueError({"error": {"code": 400, "message": f"WOEID {woeid} is not supported."}})

        self._rate_limit_record("get_trends")

        trends = self.config.trends_by_woeid.get(woeid, [])
        sorted_trends = sorted(trends, key=lambda t: (-t.tweet_count, t.trend_name))

        return {
            "data": [{"trend_name": t.trend_name, "tweet_count": t.tweet_count} for t in sorted_trends]
        }

    # ----------------------------------------------------------
    # Utility Tools
    # ----------------------------------------------------------

    @tool
    def get_followers(self, user_id: str, max_results: int = 10, pagination_token: Optional[str] = None) -> dict:
        """Returns Users following a given User.

        Args:
            user_id: ID of the user whose followers to retrieve.
            max_results: Number of followers per page (1-1000).
            pagination_token: Token for next page.

        Returns:
            dict with data and meta.
        """
        self._rate_limit_check("get_followers")

        if not self._user_exists(user_id):
            raise ValueError({"error": {"code": 404, "message": "User not found."}})

        if max_results < 1:
            max_results = 1
        if max_results > 1000:
            max_results = 1000

        self._rate_limit_record("get_followers")

        follower_ids = []
        for uid, following_list in self.config.following.items():
            if user_id in following_list:
                follower_ids.append(uid)

        follower_ids.sort()
        page, nxt = self._paginate(follower_ids, max_results, pagination_token)
        users_data = [self._build_user_response(uid) for uid in page]

        return {"data": users_data, "meta": {"result_count": len(users_data), "next_token": nxt}}

    @tool
    def get_following(self, user_id: str, max_results: int = 10, pagination_token: Optional[str] = None) -> dict:
        """Returns Users a given User follows.

        Args:
            user_id: ID of the user whose following list to retrieve.
            max_results: Number of users per page (1-1000).
            pagination_token: Token for next page.

        Returns:
            dict with data and meta.
        """
        self._rate_limit_check("get_following")

        if not self._user_exists(user_id):
            raise ValueError({"error": {"code": 404, "message": "User not found."}})

        if max_results < 1:
            max_results = 1
        if max_results > 1000:
            max_results = 1000

        self._rate_limit_record("get_following")

        following_ids = self.config.following.get(user_id, [])[:]
        following_ids.sort()
        page, nxt = self._paginate(following_ids, max_results, pagination_token)
        users_data = [self._build_user_response(uid) for uid in page]

        return {"data": users_data, "meta": {"result_count": len(users_data), "next_token": nxt}}

    # ----------------------------------------------------------
    # Time & Poll Tools
    # ----------------------------------------------------------

    @tool
    def advance_time(self, minutes: int) -> dict:
        """Advance the simulation time by the given number of minutes.

        This also refreshes poll statuses: any polls whose end_datetime has
        passed will transition to 'closed'.

        Args:
            minutes: Number of minutes to advance (must be >= 0).

        Returns:
            dict with the new current_time.
        """
        if minutes < 0:
            raise ValueError({"error": {"code": 400, "message": "minutes must be non-negative."}})

        new_time = self._advance_time_internal(minutes)
        self._refresh_poll_statuses()

        return {"data": {"current_time": new_time}}

    @tool
    def vote_poll(self, post_id: str, poll_index: int) -> dict:
        """Cast a vote in a poll attached to a Post.

        Args:
            post_id: ID of the Post containing the poll.
            poll_index: Index (0-based) of the option to vote for.

        Returns:
            dict with the poll status.
        """
        post = self._get_post(post_id)
        if post is None:
            raise ValueError({"error": {"code": 404, "message": "Post not found."}})
        if post.attachments is None or not post.attachments.poll_ids:
            raise ValueError({"error": {"code": 400, "message": "Post has no poll attached."}})

        poll_id = post.attachments.poll_ids[0]
        poll = self.config.polls.get(poll_id)
        if poll is None:
            raise ValueError({"error": {"code": 404, "message": "Poll not found."}})

        self._refresh_poll_statuses()

        if poll.voting_status == "closed":
            raise ValueError({"error": {"code": 400, "message": "Poll is closed."}})

        if poll_index < 0 or poll_index >= len(poll.options):
            raise ValueError({"error": {"code": 400, "message": f"Invalid poll index. Must be 0-{len(poll.options)-1}."}})

        poll.options[poll_index].votes += 1

        return {
            "data": {
                "poll_id": poll_id,
                "voting_status": poll.voting_status,
                "options": [o.model_dump() for o in poll.options]
            }
        }

    # ----------------------------------------------------------
    # Media Tools
    # ----------------------------------------------------------

    @tool
    def upload_media(self, media_type: str, url: Optional[str] = None,
                     preview_image_url: Optional[str] = None, alt_text: Optional[str] = None,
                     width: int = 0, height: int = 0, duration_ms: Optional[int] = None) -> dict:
        """Upload a media file (photo, video, or animated_gif).

        Args:
            media_type: One of 'photo', 'video', 'animated_gif'.
            url: Direct URL for photos.
            preview_image_url: Static preview URL for video/GIF.
            alt_text: Accessibility description (max 1000 chars).
            width: Width in pixels.
            height: Height in pixels.
            duration_ms: Duration for video (ms).

        Returns:
            dict with the created Media object.
        """
        if media_type not in ("photo", "video", "animated_gif"):
            raise ValueError({"error": {"code": 400, "message": "media_type must be photo, video, or animated_gif."}})
        if alt_text is not None and len(alt_text) > 1000:
            raise ValueError({"error": {"code": 400, "message": "alt_text must be at most 1000 characters."}})
        if media_type == "video" and duration_ms is None:
            raise ValueError({"error": {"code": 400, "message": "duration_ms is required for video."}})

        media_key = self._get_next_media_key()

        media_obj = Media(
            media_key=media_key,
            type=media_type,
            url=url,
            preview_image_url=preview_image_url,
            alt_text=alt_text,
            width=width,
            height=height,
            duration_ms=duration_ms,
        )
        self.config.media[media_key] = media_obj

        return {"data": media_obj.model_dump()}


TOOL_CLASS = SocialFeed
