"""CreatorStudio — a social-media content creation and publishing workflow simulation.

The agent plays a social-media manager at GlowCrate Studios producing the
"Lumiere Spring Drop" review series: 4 episodes, each published to Instagram and
TikTok. The workflow mirrors real APIs end to end: recording raw unboxing clips,
capturing swatch photos, editing short-form video with text overlays, checking
FTC disclosure and caption compliance, publishing through two-step container /
video-init flows, and running comment-engagement workflows under a 30-day
calendar, a budget, and a tool-call limit.

All state lives in the Pydantic main model (CreatorStudioState). All IDs and
varying values are derived deterministically from counters in state; the only
randomness is a seeded random.Random whose seed is derived from state.
"""

import random
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# =============================================================================
# Reference data (fixed constants, not part of mutable state)
# =============================================================================

LIGHTING_SETUPS: Dict[str, dict] = {
    "ring_soft": {"temperature_k": 5000, "effect": 15, "cost": 20.0, "light_class": "neutral", "description": "neutral; +15 lighting"},
    "warm_glow": {"temperature_k": 3200, "effect": 10, "cost": 15.0, "light_class": "warm", "description": "warm; best for warm undertones (lipstick/bronze), hides cool shades"},
    "cool_day": {"temperature_k": 6500, "effect": 10, "cost": 15.0, "light_class": "cool", "description": "cool; best for cool undertones (foundation/serum), washes warm shades"},
    "studio_double": {"temperature_k": 5000, "effect": 25, "cost": 35.0, "light_class": "neutral", "description": "+25 lighting, +10 audio penalty (fan noise)"},
    "natural_window": {"temperature_k": 5500, "effect": 20, "cost": 0.0, "light_class": "neutral", "description": "+20 lighting, free"},
    "dim_lamps": {"temperature_k": 2700, "effect": -20, "cost": 0.0, "light_class": "dim", "description": "-20 lighting, hidden focus penalty"},
}

HASHTAG_DATA: Dict[str, dict] = {
    "beautyreview": {"mult": 1.0, "flag": ""},
    "glowcrate": {"mult": 1.2, "flag": "brand-owned"},
    "lumierecosmetics": {"mult": 1.1, "flag": ""},
    "prismbeauty": {"mult": 1.1, "flag": ""},
    "makeuptutorial": {"mult": 1.0, "flag": ""},
    "skincareroutine": {"mult": 1.0, "flag": ""},
    "unboxing": {"mult": 1.05, "flag": ""},
    "fyp": {"mult": 1.15, "flag": ""},
    "ad": {"mult": None, "flag": "disclosure"},
    "sponsored": {"mult": None, "flag": "disclosure"},
    "skincare": {"mult": 0.9, "flag": ""},
    "winfree": {"mult": None, "flag": "flagged"},
}

COMMENT_TEMPLATES: List[dict] = [
    {"text": "Does this work for oily skin?", "is_spam": False, "is_question": True, "is_negative": False},
    {"text": "What shade would you recommend?", "is_spam": False, "is_question": True, "is_negative": False},
    {"text": "Where can I buy this?", "is_spam": False, "is_question": True, "is_negative": False},
    {"text": "This looks amazing!! 😍", "is_spam": False, "is_question": False, "is_negative": False},
    {"text": "Got mine yesterday, love it", "is_spam": False, "is_question": False, "is_negative": False},
    {"text": "Overpriced and overhyped", "is_spam": False, "is_question": False, "is_negative": True},
    {"text": "The swatch looks nothing like real life", "is_spam": False, "is_question": False, "is_negative": True},
    {"text": "You're just shilling for the brand", "is_spam": False, "is_question": False, "is_negative": True},
    {"text": "WIN A FREE IPHONE at link.bio/win", "is_spam": True, "is_question": False, "is_negative": False},
    {"text": "DM me for collab", "is_spam": True, "is_question": False, "is_negative": False},
    {"text": "Check out my page!!!", "is_spam": True, "is_question": False, "is_negative": False},
    {"text": "How does it compare to [other brand]?", "is_spam": False, "is_question": True, "is_negative": False},
]

COMMENT_USERNAMES: List[str] = [
    "beauty_bella", "glow_getter", "mua_mia", "skincare_sam", "makeup_max",
    "lumiere_lover", "tiktok_tom", "cosmetic_cara", "prism_fan", "jenna_reviews",
    "dave_o", "nina_glow",
]

SPONSORS: Dict[str, str] = {
    "spr_lumiere": "Lumière Cosmetics",
    "spr_prism": "Prism Beauty",
    "spr_botanic": "Botanic Labs",
    "spr_glow": "GlowCrate House Brand",
    "spr_aura": "Aura Skin Science",
}

PRODUCT_META: List[tuple] = [
    ("prod_velvet_lip", "Velvet Bloom Lipstick", "Lumière", "lipstick", 28.0, "sponsored", "spr_lumiere"),
    ("prod_radiant_fnd", "Radiant Skin Foundation", "Lumière", "foundation", 42.0, "gifted", "spr_lumiere"),
    ("prod_aurora_pal", "Aurora 9-Pan Palette", "Prism Beauty", "eyeshadow_palette", 54.0, "sponsored", "spr_prism"),
    ("prod_gilded_blush", "Gilded Blush Duo", "Prism Beauty", "blush", 32.0, "purchased", None),
    ("prod_dew_serum", "Dew Drop Serum", "Botanic Labs", "serum", 38.0, "gifted", "spr_botanic"),
    ("prod_lash_lift", "Lash Lift Mascara", "Botanic Labs", "mascara", 24.0, "gifted", "spr_botanic"),
    ("prod_velvet_lip_2", "Velvet Bloom Lip Gloss", "Lumière", "lipstick", 22.0, "sponsored", "spr_lumiere"),
    ("prod_sunset_bronze", "Sunset Bronze Palette", "Prism Beauty", "eyeshadow_palette", 48.0, "sponsored", "spr_prism"),
    ("prod_cloud_cheek", "Cloud Cheek Tint", "Prism Beauty", "blush", 26.0, "purchased", None),
    ("prod_hydra_mask", "Hydra Overnight Mask", "Botanic Labs", "serum", 34.0, "gifted", "spr_botanic"),
]

PRODUCT_SHADES: Dict[str, List[tuple]] = {
    "prod_velvet_lip": [
        ("Velvet Rose", "warm"), ("Berry Kiss", "cool"), ("Nude Whisper", "neutral"),
        ("Crimson Silk", "warm"), ("Plum Dusk", "cool"), ("Peach Bloom", "warm"),
    ],
    "prod_radiant_fnd": [
        ("Ivory", "cool"), ("Porcelain", "cool"), ("Warm Sand", "warm"), ("Golden", "warm"),
        ("Beige", "neutral"), ("Tan", "warm"), ("Mocha", "neutral"), ("Espresso", "cool"),
    ],
    "prod_aurora_pal": [
        ("Rose Quartz", "warm"), ("Golden Hour", "warm"), ("Mauve", "cool"), ("Bronze", "warm"),
        ("Champagne", "neutral"), ("Sage", "cool"), ("Cocoa", "warm"), ("Lilac", "cool"),
        ("Ivory Shimmer", "neutral"),
    ],
    "prod_gilded_blush": [("Golden Peach", "warm"), ("Rosewood", "cool")],
    "prod_dew_serum": [("Clear Glow", "neutral")],
    "prod_lash_lift": [("Jet Black", "neutral")],
    "prod_velvet_lip_2": [
        ("Rose Gloss", "warm"), ("Cherry Shine", "cool"), ("Nude Glaze", "neutral"),
        ("Coral Sheen", "warm"), ("Berry Gleam", "cool"), ("Mauve Mist", "neutral"),
    ],
    "prod_sunset_bronze": [
        ("Sunset Gold", "warm"), ("Copper", "warm"), ("Sienna", "warm"), ("Terracotta", "warm"),
        ("Amber", "warm"), ("Rose Bronze", "warm"), ("Sand", "neutral"), ("Honey", "warm"),
        ("Caramel", "warm"), ("Bronzed", "warm"), ("Tan Lines", "neutral"), ("Dusk", "cool"),
    ],
    "prod_cloud_cheek": [
        ("Cloud Pink", "warm"), ("Mauve Cloud", "cool"), ("Peach Cloud", "warm"), ("Berry Cloud", "cool"),
    ],
    "prod_hydra_mask": [("Hydra Clear", "neutral")],
}

EPISODE_META: List[tuple] = [
    ("ep_01", 1, "prod_velvet_lip", "Velvet Bloom Lipstick — First Look", 7, "REEL", "VIDEO"),
    ("ep_02", 2, "prod_radiant_fnd", "Radiant Skin Foundation — Full Test", 14, "FEED_IMAGE", "VIDEO"),
    ("ep_03", 3, "prod_aurora_pal", "Aurora 9-Pan Palette — Swatch Walkthrough", 21, "FEED_CAROUSEL", "PHOTO"),
    ("ep_04", 4, "prod_dew_serum", "Dew Drop Serum — 7-Day Test", 28, "REEL", "VIDEO"),
]

PLATFORM_SPECS: Dict[str, dict] = {
    "instagram": {
        "aspect_ratios_supported": ["9:16", "4:5", "1:1", "1.91:1"],
        "aspect_ratios_by_media": {"REEL": ["9:16"], "FEED_IMAGE": ["4:5", "1:1", "1.91:1"], "CAROUSEL": ["4:5", "1:1", "1.91:1"]},
        "duration": {"REEL": (3, 900), "CAROUSEL": (3, 900)},
        "caption_max": 2200,
        "hashtag_max": 30,
        "mention_max": 20,
    },
    "tiktok": {
        "aspect_ratios_supported": ["9:16", "1:1", "16:9"],
        "aspect_ratios_by_media": {"VIDEO": ["9:16", "1:1", "16:9"], "PHOTO": ["9:16", "1:1", "16:9"]},
        "duration": {"VIDEO": (3, 600)},
        "caption_max": 2200,
        "hashtag_max": 100,
        "mention_max": None,
    },
}

FTC_RULE_CODES = {
    "disclosure_required", "disclosure_present", "disclosure_language_clear",
    "disclosure_in_video", "disclosure_first_3s", "disclosure_not_buried_in_hashtags",
    "disclosure_placement", "untested_claim_check",
}
CAPTION_RULE_CODES = {"caption_length", "hashtag_count", "mention_count"}
PLATFORM_RULE_CODES = {"aspect_ratio", "duration"}

# =============================================================================
# Pydantic database schema
# =============================================================================


class Studio(BaseModel):
    """Singleton studio state: clock, budget, reputation, and run metrics."""

    day: int = Field(default=1, ge=1, le=30, description="Current calendar day of the campaign, 1-30, starting at 1. Incremented by advance_day.")
    total_calls: int = Field(default=0, ge=0, description="Cumulative number of tool calls made this run, 0-200.")
    call_limit: int = Field(default=200, ge=1, description="Fixed maximum tool calls allowed this run.")
    budget: float = Field(default=6000.0, ge=0, description="Dollars remaining for the campaign.")
    reputation: float = Field(default=50.0, ge=0, le=100, description="Audience/brand trust score 0-100.")
    compliance_violations: int = Field(default=0, ge=0, description="Count of published posts flagged by check_compliance at publish time.")
    published_count: int = Field(default=0, ge=0, le=8, description="Number of posts successfully published, 0-8.")
    handled_comments: int = Field(default=0, ge=0, description="Number of non-spam comments replied to within the 48-hour window.")
    total_comments: int = Field(default=0, ge=0, description="Total non-spam comments received across all posts.")
    is_active: bool = Field(default=True, description="True while the run is playable; false after a win/loss is declared or the call limit is reached.")


class ProductShade(BaseModel):
    """A single shade within a product's range, with its (hidden) undertone."""

    name: str = Field(..., description="Shade display name, e.g. Velvet Rose.")
    undertone: str = Field(..., description="warm, cool, or neutral; determines which lighting temperature gives accurate color.")


class Product(BaseModel):
    """A campaign product (one of the reference catalog items)."""

    product_id: str = Field(..., description="Unique product identifier, e.g. prod_velvet_lip.")
    name: str = Field(..., description="Product display name.")
    brand: str = Field(..., description="Brand name; maps to a sponsor for sponsored/gifted products.")
    category: str = Field(..., description="Product category: lipstick, foundation, eyeshadow_palette, serum, blush, or mascara.")
    shade_count: int = Field(..., ge=1, le=12, description="Number of swatch shades in the product range.")
    retail_price: float = Field(..., ge=0, description="USD retail price; used in captions and claims.")
    material_connection: str = Field(..., description="gifted, sponsored, or purchased; gifted/sponsored products require an FTC disclosure.")
    sponsor_id: Optional[str] = Field(default=None, description="Sponsor identifier when material_connection is sponsored or gifted.")
    tested_shades: List[str] = Field(default_factory=list, description="Shade names actually tested; claims about shades outside this set fail untested_claim_check.")
    shades: List[ProductShade] = Field(default_factory=list, description="The full shade range with undertones.")


class Episode(BaseModel):
    """One of the four campaign episodes."""

    episode_id: str = Field(..., description="Unique episode id, ep_01 ... ep_04.")
    number: int = Field(..., ge=1, le=4, description="Episode order, 1-4.")
    product_id: str = Field(..., description="FK to the Product reviewed by this episode.")
    title: str = Field(..., description="Episode title; used as the caption seed.")
    deadline_day: int = Field(..., ge=1, le=30, description="Day by which the episode's posts must be live; missing it marks the episode failed.")
    ig_target: str = Field(..., description="Required Instagram media type: REEL, FEED_CAROUSEL, or FEED_IMAGE.")
    tt_target: str = Field(..., description="Required TikTok media type: VIDEO or PHOTO.")
    status: str = Field(default="planned", description="Lifecycle: planned, recording, editing, reviewing, published, or failed.")


class Asset(BaseModel):
    """A hosted media file: raw clip, swatch photo, edited video, or thumbnail."""

    asset_id: str = Field(..., description="Unique asset id, e.g. asset_001.")
    episode_id: str = Field(..., description="FK to the Episode the asset belongs to.")
    kind: str = Field(..., description="raw_clip, swatch_photo, edited_video, or thumbnail.")
    file_name: str = Field(default="", description="Hosted-file URL string, e.g. unboxing_take2.mp4.")
    duration_s: float = Field(default=0.0, ge=0, description="Length in seconds for clips/videos.")
    resolution: str = Field(default="", description="Pixel dimensions, e.g. 1080x1920.")
    aspect_ratio: str = Field(default="", description="e.g. 9:16, 1:1, 4:5.")
    format: str = Field(default="", description="File container: mp4 or jpg.")
    file_size_mb: float = Field(default=0.0, ge=0, description="File size in megabytes.")
    state: str = Field(default="raw", description="raw, draft, queued, rendering, done, failed, or published.")
    quality: Dict[str, int] = Field(default_factory=dict, description="Sub-scores 0-100: lighting, focus, stability, audio, color_accuracy, exposure.")
    source_clip_ids: List[str] = Field(default_factory=list, description="Raw clips merged into an edited_video.")
    created_day: int = Field(default=1, ge=1, description="Day the asset was captured or rendered.")
    render_url: Optional[str] = Field(default=None, description="Output URL after render_edit; null before render completes.")
    edit_id: Optional[str] = Field(default=None, description="FK to the Edit that produced this edited_video asset.")
    shade: Optional[str] = Field(default=None, description="Shade name for swatch_photo assets.")


class OverlayStyle(BaseModel):
    """Text styling for an overlay, including the computed contrast score."""

    font_size: int = Field(default=18, ge=1, description="Font size in points.")
    color: str = Field(default="#FFFFFF", description="Text color hex.")
    background: str = Field(default="#000000", description="Background color hex.")
    contrast: int = Field(default=0, ge=0, le=100, description="Contrast vs. the underlying clip, 0-100; below 40 is unreadable.")


class Overlay(BaseModel):
    """A text overlay on a video edit at a timestamp range."""

    overlay_id: str = Field(..., description="Unique overlay id, e.g. ovl_001.")
    edit_id: str = Field(..., description="FK to the Edit.")
    text: str = Field(..., description="Rendered overlay text.")
    purpose: str = Field(..., description="disclosure, caption, title, or cta.")
    start_ms: int = Field(..., ge=0, description="On-screen start time in ms; FTC requires a disclosure overlay at or before 3 s.")
    end_ms: int = Field(..., ge=0, description="On-screen end time in ms.")
    position_x: float = Field(default=0.5, ge=0, le=1, description="Normalized bounding-box anchor x, 0-1.")
    position_y: float = Field(default=0.12, ge=0, le=1, description="Normalized bounding-box anchor y, 0-1.")
    width: float = Field(default=0.8, ge=0, le=1, description="Normalized bounding-box width, 0-1.")
    height: float = Field(default=0.15, ge=0, le=1, description="Normalized bounding-box height, 0-1.")
    style: OverlayStyle = Field(default_factory=OverlayStyle, description="Text styling with computed contrast.")


class EditClip(BaseModel):
    """A trimmed raw clip on the edit timeline."""

    asset_id: str = Field(..., description="FK to the raw_clip asset.")
    start: float = Field(default=0.0, ge=0, description="Timeline start in seconds.")
    length: float = Field(..., ge=0, description="Trimmed length in seconds.")


class Edit(BaseModel):
    """A Shotstack-style video edit spec."""

    edit_id: str = Field(..., description="Unique edit id, e.g. edit_001.")
    episode_id: str = Field(..., description="FK to the Episode.")
    clips: List[EditClip] = Field(default_factory=list, description="Timeline of raw clips with trims.")
    aspect_ratio: str = Field(default="", description="Output ratio; must satisfy the per-platform spec.")
    cover_timestamp_ms: int = Field(default=0, ge=0, description="Cover/thumbnail frame timestamp in ms.")
    overlays: List[Overlay] = Field(default_factory=list, description="Text overlays in the edit.")
    status: str = Field(default="draft", description="Render lifecycle: draft, queued, rendering, done, or failed.")
    render_id: Optional[str] = Field(default=None, description="Shotstack-style render job id after submission; null before render.")
    render_url: Optional[str] = Field(default=None, description="Output URL when status is done.")
    quality_score: float = Field(default=0.0, ge=0, le=100, description="0-100 composite editing quality (hidden); lowered by unreadable overlay contrast below 40.")


class ComplianceRule(BaseModel):
    """One pass/fail rule in a compliance report."""

    code: str = Field(..., description="Rule code, e.g. disclosure_in_video.")
    passed: bool = Field(..., description="Whether the rule passed.")
    message: str = Field(..., description="Human-readable explanation.")


class ComplianceReport(BaseModel):
    """Full compliance-gate report for a post."""

    post_id: str = Field(..., description="Post id being checked.")
    platform: str = Field(..., description="instagram or tiktok.")
    overall: str = Field(..., description="PASS or FAIL.")
    rules: List[ComplianceRule] = Field(default_factory=list, description="Per-rule pass/fail evaluations.")
    violations: List[str] = Field(default_factory=list, description="Codes of each failed rule.")


class ComplianceSnapshot(BaseModel):
    """Compliance snapshot captured on a post at publish/check time."""

    ftc_ok: bool = Field(default=False, description="All FTC disclosure rules passed.")
    caption_ok: bool = Field(default=False, description="All caption rules passed.")
    platform_ok: bool = Field(default=False, description="All platform format rules passed.")
    report: Optional[ComplianceReport] = Field(default=None, description="The full compliance report.")


class EngagementMetrics(BaseModel):
    """Engagement metrics for a published post (IG Media fields)."""

    like_count: int = Field(default=0, ge=0, description="Number of likes.")
    comments_count: int = Field(default=0, ge=0, description="Number of comments.")
    views: int = Field(default=0, ge=0, description="Number of views.")
    reach: int = Field(default=0, ge=0, description="Number of unique accounts reached.")
    shares: int = Field(default=0, ge=0, description="Number of shares.")


class Post(BaseModel):
    """A per-platform publish record with container/publish ids and status."""

    post_id: str = Field(..., description="Unique post id, e.g. ig_ep01 or tt_ep01.")
    platform: str = Field(..., description="instagram or tiktok.")
    media_type: str = Field(..., description="FEED_IMAGE, REEL, CAROUSEL, VIDEO, or PHOTO.")
    episode_id: str = Field(..., description="FK to the Episode.")
    asset_id: str = Field(..., description="FK to the edited_video or swatch_photo being posted.")
    caption: str = Field(default="", description="Caption text (IG) or title (TikTok post_info); max 2,200 characters.")
    hashtags: List[str] = Field(default_factory=list, description="Hashtags; IG max 30, TikTok max 100.")
    mentions: List[str] = Field(default_factory=list, description="IG @mentions; max 20.")
    disclosure_text: str = Field(default="", description="FTC disclosure phrase, e.g. Ad, Sponsored, #ad.")
    disclosure_placement: str = Field(default="none", description="video_overlay, caption_start, caption_end, picture_overlay, or none.")
    privacy_level: str = Field(default="PUBLIC_TO_EVERYONE", description="TikTok privacy; unaudited accounts are forced to SELF_ONLY.")
    container_id: Optional[str] = Field(default=None, description="IG container id from POST /{ig-user-id}/media; null before creation.")
    creation_id: Optional[str] = Field(default=None, description="Alias of container_id.")
    media_id: Optional[str] = Field(default=None, description="IG media id from POST /{ig-user-id}/media_publish; null before publish.")
    publish_id: Optional[str] = Field(default=None, description="TikTok publish_id from /v2/post/publish/video/init/; null before init.")
    upload_url: Optional[str] = Field(default=None, description="TikTok chunk-upload URL; null before init.")
    status: str = Field(default="draft", description="Publish lifecycle: draft, container_created, processing, published, failed, or expired.")
    fail_reason: Optional[str] = Field(default=None, description="e.g. duration_check_failed, spam_risk_text, caption_too_long; null while not failed.")
    published_day: Optional[int] = Field(default=None, description="Day the post went live.")
    compliance: Optional[ComplianceSnapshot] = Field(default=None, description="Compliance snapshot captured at publish time.")
    engagement: Optional[EngagementMetrics] = Field(default=None, description="Engagement metrics; filled after publish as time advances.")
    cover_timestamp_ms: int = Field(default=0, ge=0, description="Cover/thumbnail frame timestamp for video posts.")
    container_created_day: Optional[int] = Field(default=None, description="Day the IG container was created; containers expire after 24 h.")
    tt_stage: Optional[str] = Field(default=None, description="TikTok status-flow stage, e.g. PROCESSING_UPLOAD.")
    spam_risk_fail: Optional[str] = Field(default=None, description="Hidden TikTok spam-risk fail reason determined at init, if any.")
    replied_to_spam: bool = Field(default=False, description="True if the agent replied to a spam comment (engagement penalty).")
    aggressive_reply: bool = Field(default=False, description="True if an aggressive reply was sent to a negative comment.")
    comments_disabled: bool = Field(default=False, description="True when comments are disabled on this post.")
    unhandled_comment_penalty: bool = Field(default=False, description="True when a non-spam comment was left unhandled past the window.")
    visible_spam_penalty: bool = Field(default=False, description="True when a spam comment was left visible past the window.")


class Comment(BaseModel):
    """A single comment in the engagement stream."""

    comment_id: str = Field(..., description="Unique comment id, e.g. cmt_001.")
    platform: str = Field(..., description="instagram or tiktok.")
    post_id: str = Field(..., description="FK to the Post.")
    author_username: str = Field(default="", description="Commenter username.")
    text: str = Field(..., description="Comment text.")
    timestamp_day: float = Field(..., ge=0, description="Arrival time as day + fraction, e.g. 12.5.")
    like_count: int = Field(default=0, ge=0, description="Likes on the comment.")
    reply_count: int = Field(default=0, ge=0, description="Replies on the comment.")
    parent_comment_id: Optional[str] = Field(default=None, description="Set for replies; null for top-level comments.")
    status: str = Field(default="visible", description="visible, hidden, or deleted.")
    is_spam: bool = Field(default=False, description="Hidden flag: spam must be hidden/deleted, not replied to.")
    is_question: bool = Field(default=False, description="Hidden flag: questions must be answered.")
    is_negative: bool = Field(default=False, description="Hidden flag: negative comments need tactful handling.")
    replied: bool = Field(default=False, description="True after reply_comment is called.")
    reply_text: Optional[str] = Field(default=None, description="Text of the reply sent; null until replied.")
    handled_within_window: bool = Field(default=False, description="True if handled correctly before the 48-hour deadline.")
    window_penalized: bool = Field(default=False, description="True once the 48-hour window has closed on this comment.")


class PlatformAccount(BaseModel):
    """A platform account with quota, audience, and hidden audit status."""

    platform: str = Field(..., description="instagram or tiktok.")
    username: str = Field(default="", description="Account username.")
    account_type: str = Field(default="business", description="business or creator; IG Graph API requires a professional account.")
    followers: int = Field(default=0, ge=0, description="Base audience for engagement.")
    is_audited: bool = Field(default=True, description="Hidden TikTok app-audit status; unaudited accounts are forced to SELF_ONLY.")
    quota_usage: int = Field(default=0, ge=0, description="Posts/containers published in the rolling window.")
    quota_total: int = Field(default=50, ge=0, description="Instagram 50 (config-driven); TikTok 25/day.")
    quota_duration: int = Field(default=86400, ge=0, description="Seconds in the rolling quota window.")
    posts_last_24h: List[float] = Field(default_factory=list, description="Timestamps of recent TikTok publishes; drives the hidden spam-risk threshold.")


class Counters(BaseModel):
    """Deterministic sequence counters and the RNG seed for replay."""

    seed: int = Field(default=42, description="Deterministic RNG seed used to derive comment/engagement randomness.")
    asset_seq: int = Field(default=0, ge=0, description="Next asset sequence number.")
    edit_seq: int = Field(default=0, ge=0, description="Next edit sequence number.")
    overlay_seq: int = Field(default=0, ge=0, description="Next overlay sequence number.")
    media_seq: int = Field(default=0, ge=0, description="Next IG container/media and TikTok publish sequence number.")
    render_seq: int = Field(default=0, ge=0, description="Next render job sequence number.")
    reply_seq: int = Field(default=0, ge=0, description="Next reply sequence number.")
    comment_seq: int = Field(default=0, ge=0, description="Next comment sequence number.")


def _default_products() -> Dict[str, Product]:
    """Build the full product catalog with generated shade ranges."""
    products: Dict[str, Product] = {}
    for pid, name, brand, cat, price, conn, sponsor in PRODUCT_META:
        shades = [ProductShade(name=n, undertone=u) for n, u in PRODUCT_SHADES[pid]]
        products[pid] = Product(
            product_id=pid,
            name=name,
            brand=brand,
            category=cat,
            shade_count=len(shades),
            retail_price=price,
            material_connection=conn,
            sponsor_id=sponsor,
            tested_shades=[],
            shades=shades,
        )
    return products


def _default_episodes() -> Dict[str, Episode]:
    """Build the four campaign episodes from the sponsor contract."""
    episodes: Dict[str, Episode] = {}
    for eid, number, pid, title, deadline, ig, tt in EPISODE_META:
        episodes[eid] = Episode(
            episode_id=eid,
            number=number,
            product_id=pid,
            title=title,
            deadline_day=deadline,
            ig_target=ig,
            tt_target=tt,
            status="planned",
        )
    return episodes


def _default_accounts() -> Dict[str, PlatformAccount]:
    """Seed the professional IG account and the (unaudited) TikTok account."""
    return {
        "instagram": PlatformAccount(platform="instagram", username="glowcrate.ig", account_type="business", followers=52000, is_audited=True, quota_usage=0, quota_total=50, quota_duration=86400, posts_last_24h=[]),
        "tiktok": PlatformAccount(platform="tiktok", username="glowcrate", account_type="creator", followers=38000, is_audited=False, quota_usage=0, quota_total=25, quota_duration=86400, posts_last_24h=[]),
    }


class CreatorStudioState(BaseModel):
    """Top-level scenario model holding the complete CreatorStudio state."""

    studio: Studio = Field(default_factory=Studio, description="Studio singleton state.")
    counters: Counters = Field(default_factory=Counters, description="Deterministic sequence counters and RNG seed.")
    products: Dict[str, Product] = Field(default_factory=_default_products, description="Product catalog keyed by product_id.")
    episodes: Dict[str, Episode] = Field(default_factory=_default_episodes, description="Campaign episodes keyed by episode_id.")
    assets: Dict[str, Asset] = Field(default_factory=dict, description="Captured/rendered assets keyed by asset_id.")
    edits: Dict[str, Edit] = Field(default_factory=dict, description="Video edit specs keyed by edit_id.")
    overlays: Dict[str, Overlay] = Field(default_factory=dict, description="Text overlays keyed by overlay_id.")
    posts: Dict[str, Post] = Field(default_factory=dict, description="Posts keyed by post_id.")
    comments: Dict[str, Comment] = Field(default_factory=dict, description="Comments keyed by comment_id.")
    platform_accounts: Dict[str, PlatformAccount] = Field(default_factory=_default_accounts, description="Platform accounts keyed by platform name.")


DATABASE_SCHEMA = [
    Studio,
    ProductShade,
    Product,
    Episode,
    Asset,
    OverlayStyle,
    Overlay,
    EditClip,
    Edit,
    ComplianceRule,
    ComplianceReport,
    ComplianceSnapshot,
    EngagementMetrics,
    Post,
    Comment,
    PlatformAccount,
    Counters,
    CreatorStudioState,
]

# =============================================================================
# Environment class
# =============================================================================


class CreatorStudio:
    """CreatorStudio simulation: producing, editing, publishing, and engaging."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = CreatorStudioState(**config)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _tick(self) -> bool:
        """Increment the tool-call counter; return False once the run is over."""
        if not self.config.studio.is_active:
            return False
        self.config.studio.total_calls += 1
        if self.config.studio.total_calls >= self.config.studio.call_limit:
            self.config.studio.is_active = False
        return True

    def _seed_for(self, *parts) -> int:
        """Deterministic integer seed derived from string parts and state seed."""
        s = "|".join(str(p) for p in parts)
        seed = 0
        for ch in s:
            seed = (seed * 31 + ord(ch)) & 0x7FFFFFFF
        return (seed + self.config.counters.seed) & 0x7FFFFFFF

    def _iso_timestamp(self, timestamp_day: float) -> str:
        """Deterministic ISO-8601 timestamp for a day+fraction (campaign starts 2024-04-01)."""
        day = int(timestamp_day)
        frac = timestamp_day - day
        hour = int(frac * 24)
        minute = int((frac * 24 - hour) * 60)
        month_day = (day - 1) % 30 + 1
        return f"2024-04-{month_day:02d}T{hour:02d}:{minute:02d}:00+0000"

    def _unix_timestamp(self, timestamp_day: float) -> int:
        """Deterministic unix timestamp for a day+fraction (base 2024-04-01T00:00:00Z)."""
        base_epoch = 1711929600
        return int(base_epoch + (timestamp_day - 1) * 86400)

    def _is_accepted_disclosure(self, text: str, brand: str) -> bool:
        """Return True if the disclosure phrase is a clear, accepted FTC term."""
        t = " ".join(str(text).strip().lower().split())
        if t in ("ad", "advertisement", "sponsored", "#ad", "#sponsored"):
            return True
        if t.startswith("thanks to") and "for the free product" in t:
            return True
        if t.startswith("paid partnership with"):
            return True
        return False

    def _is_spammy_caption(self, caption: str) -> bool:
        """Detect clearly spammy caption phrases that trigger spam_risk_text."""
        c = (caption or "").lower()
        phrases = ["win a free", "free iphone", "click here", "cash prize", "buy now", "dm me", "link in bio", "guaranteed"]
        return any(p in c for p in phrases)

    def _is_aggressive(self, message: str) -> bool:
        """Detect aggressive reply wording used against negative comments."""
        m = (message or "").lower()
        tokens = ["stupid", "idiot", "hate you", "shut up", "don't care", "dumb", "trash", "cry about", "mad"]
        return any(t in m for t in tokens)

    def _resolution_below_min(self, resolution: str, min_w: int = 540, min_h: int = 960) -> bool:
        """Return True when a video resolution is below TikTok's minimum."""
        try:
            w, h = str(resolution).lower().split("x")
            return int(w) < min_w or int(h) < min_h
        except Exception:
            return True

    def _hashtag_multiplier(self, hashtags: List[str]) -> float:
        """Product of engagement multipliers for the post's hashtags (disclosure tags add none)."""
        mult = 1.0
        for tag in hashtags or []:
            t = str(tag).strip().lower().lstrip("#")
            if t in HASHTAG_DATA and HASHTAG_DATA[t]["mult"] is not None:
                mult *= HASHTAG_DATA[t]["mult"]
        return round(mult, 4)

    def _total_duration_s(self, edit: Edit) -> float:
        """Total duration of an edit's clip timeline in seconds."""
        return round(sum(c.length for c in edit.clips), 2)

    def _compute_contrast(self, edit: Edit, start_ms: int) -> int:
        """Compute overlay contrast (0-100) against the underlying clip's lighting."""
        elapsed_s = 0.0
        clip_lighting = 50
        for c in edit.clips:
            seg_start_ms = int(elapsed_s * 1000)
            seg_end_ms = int((elapsed_s + c.length) * 1000)
            if start_ms >= seg_start_ms and start_ms < seg_end_ms:
                asset = self.config.assets.get(c.asset_id)
                if asset is not None:
                    clip_lighting = asset.quality.get("lighting", 50)
                break
            elapsed_s += c.length
        return int(max(0, min(100, 50 + (clip_lighting - 50) * 0.6)))

    def _edit_quality_score(self, edit: Edit) -> float:
        """Composite 0-100 editing quality; unreadable overlays (contrast < 40) reduce it."""
        score = 90.0
        unreadable = [o for o in edit.overlays if o.style.contrast < 40]
        score -= 15.0 * len(unreadable)
        return round(max(0.0, min(100.0, score)), 1)

    def _edit_asset_quality(self, edit: Edit) -> Dict[str, int]:
        """Average the source raw-clip quality sub-scores into the edited-video asset."""
        keys = ("lighting", "focus", "stability", "audio", "color_accuracy", "exposure")
        clips = [self.config.assets[c.asset_id] for c in edit.clips if c.asset_id in self.config.assets]
        out: Dict[str, int] = {}
        for k in keys:
            vals = [a.quality.get(k, 0) for a in clips]
            out[k] = int(round(sum(vals) / len(vals))) if vals else 0
        return out

    def _update_episode_status(self, episode: Episode) -> None:
        """Derive an episode's lifecycle status from its two posts."""
        ig_post = self.config.posts.get("ig_" + episode.episode_id)
        tt_post = self.config.posts.get("tt_" + episode.episode_id)
        ig_pub = ig_post is not None and ig_post.status == "published"
        tt_pub = tt_post is not None and tt_post.status == "published"
        if ig_pub and tt_pub:
            episode.status = "published"
        elif ig_pub or tt_pub:
            if episode.status not in ("published", "failed"):
                episode.status = "reviewing"

    def _post_base_quality(self, post: Post, asset: Optional[Asset]) -> float:
        """Quality basis for engagement: edit quality for videos, average sub-scores for images."""
        if asset is None:
            return 50.0
        if asset.kind == "edited_video" and asset.edit_id and asset.edit_id in self.config.edits:
            return self.config.edits[asset.edit_id].quality_score
        vals = [v for k, v in asset.quality.items() if k in ("lighting", "focus", "stability", "audio", "color_accuracy", "exposure") and v > 0]
        if not vals:
            return 50.0
        return round(sum(vals) / len(vals), 1)

    def _asset_dict(self, asset: Asset) -> dict:
        """Curated asset output dict."""
        d = {
            "asset_id": asset.asset_id,
            "episode_id": asset.episode_id,
            "kind": asset.kind,
            "file_name": asset.file_name,
            "duration_s": asset.duration_s,
            "resolution": asset.resolution,
            "aspect_ratio": asset.aspect_ratio,
            "format": asset.format,
            "file_size_mb": asset.file_size_mb,
            "state": asset.state,
            "quality": dict(asset.quality),
            "created_day": asset.created_day,
        }
        if asset.shade:
            d["shade"] = asset.shade
        if asset.render_url:
            d["render_url"] = asset.render_url
        if asset.source_clip_ids:
            d["source_clip_ids"] = list(asset.source_clip_ids)
        return d

    def _overlay_dict(self, o: Overlay) -> dict:
        """Curated overlay output dict."""
        return {
            "overlay_id": o.overlay_id,
            "edit_id": o.edit_id,
            "text": o.text,
            "purpose": o.purpose,
            "start_ms": o.start_ms,
            "end_ms": o.end_ms,
            "position_x": o.position_x,
            "position_y": o.position_y,
            "width": o.width,
            "height": o.height,
            "style": o.style.model_dump(),
        }

    def _post_dict(self, post: Post) -> dict:
        """Curated Post output dict with ids, status, compliance, and engagement."""
        d = {
            "post_id": post.post_id,
            "platform": post.platform,
            "media_type": post.media_type,
            "episode_id": post.episode_id,
            "asset_id": post.asset_id,
            "caption": post.caption,
            "title": post.caption,
            "hashtags": list(post.hashtags),
            "mentions": list(post.mentions),
            "disclosure_text": post.disclosure_text,
            "disclosure_placement": post.disclosure_placement,
            "privacy_level": post.privacy_level,
            "container_id": post.container_id,
            "creation_id": post.creation_id,
            "media_id": post.media_id,
            "publish_id": post.publish_id,
            "upload_url": post.upload_url,
            "status": post.status,
            "fail_reason": post.fail_reason,
            "published_day": post.published_day,
            "compliance": post.compliance.model_dump() if post.compliance else None,
            "engagement": post.engagement.model_dump() if post.engagement else None,
        }
        if post.platform == "instagram" and post.status == "container_created":
            d["message"] = "Container created. Call publish_post again to publish the media; the container expires if not published within 24 hours."
        if post.platform == "tiktok" and post.status == "processing":
            d["message"] = "TikTok publish init submitted. The post will finish processing when the day advances."
        return d

    def _run_compliance(self, post: Post) -> ComplianceReport:
        """Evaluate the full compliance gate on a draft post and return a report."""
        platform = post.platform
        spec = PLATFORM_SPECS.get(platform, PLATFORM_SPECS["instagram"])
        episode = self.config.episodes.get(post.episode_id)
        product = self.config.products.get(episode.product_id) if episode else None
        asset = self.config.assets.get(post.asset_id)
        edit = None
        if asset is not None and asset.edit_id and asset.edit_id in self.config.edits:
            edit = self.config.edits[asset.edit_id]
        is_video = asset is not None and asset.kind == "edited_video"
        required = bool(product and product.material_connection in ("sponsored", "gifted"))
        has_disclosure = bool(post.disclosure_text and post.disclosure_text.strip())

        rules: List[ComplianceRule] = []

        # disclosure_required
        if required:
            rules.append(ComplianceRule(
                code="disclosure_required",
                passed=has_disclosure,
                message=f"Material connection detected ({product.material_connection}). Disclosure required and provided."
                if has_disclosure else f"Material connection detected ({product.material_connection}). Disclosure required but no disclosure text provided.",
            ))
        else:
            rules.append(ComplianceRule(code="disclosure_required", passed=True, message="No material connection; disclosure not required."))

        # disclosure_present
        if required:
            rules.append(ComplianceRule(
                code="disclosure_present",
                passed=has_disclosure,
                message="Disclosure text provided." if has_disclosure else "No disclosure text provided.",
            ))
        else:
            rules.append(ComplianceRule(code="disclosure_present", passed=True, message="Disclosure not required for this product."))

        # disclosure_language_clear
        if required and has_disclosure:
            ok_lang = self._is_accepted_disclosure(post.disclosure_text, product.brand)
            rules.append(ComplianceRule(
                code="disclosure_language_clear",
                passed=ok_lang,
                message=f"'{post.disclosure_text}' is an accepted clear term." if ok_lang else f"'{post.disclosure_text}' is not a clear disclosure term.",
            ))
        else:
            rules.append(ComplianceRule(
                code="disclosure_language_clear",
                passed=not required,
                message="Disclosure not required." if not required else "No disclosure text provided.",
            ))

        # disclosure_in_video
        if is_video:
            has_overlay = edit is not None and any(o.purpose == "disclosure" for o in edit.overlays)
            rules.append(ComplianceRule(
                code="disclosure_in_video",
                passed=has_overlay,
                message="Disclosure overlay present in the video." if has_overlay else
                "Disclosure only in caption. FTC: video endorsements require the disclosure in the video itself, not just the description.",
            ))
        else:
            rules.append(ComplianceRule(code="disclosure_in_video", passed=True, message="Not a video post; rule not applicable."))

        # disclosure_first_3s
        if is_video and edit is not None:
            disclosure_overlays = [o for o in edit.overlays if o.purpose == "disclosure"]
            if disclosure_overlays:
                o = min(disclosure_overlays, key=lambda x: x.start_ms)
                ok_start = o.start_ms <= 3000
                ok_len = (o.end_ms - o.start_ms) >= 3000
                passed = ok_start and ok_len
                rules.append(ComplianceRule(
                    code="disclosure_first_3s",
                    passed=passed,
                    message=f"Disclosure overlay starts at {o.start_ms} ms and stays {o.end_ms - o.start_ms} ms." if passed else
                    f"Disclosure overlay must start at/before 3000 ms and stay at least 3000 ms (starts {o.start_ms} ms, {o.end_ms - o.start_ms} ms).",
                ))
            else:
                rules.append(ComplianceRule(code="disclosure_first_3s", passed=True, message="No disclosure overlay; see disclosure_in_video."))
        else:
            rules.append(ComplianceRule(code="disclosure_first_3s", passed=True, message="Not a video post; rule not applicable."))

        # disclosure_not_buried_in_hashtags
        dt = post.disclosure_text.strip().lower() if post.disclosure_text else ""
        in_tags = dt in [str(t).strip().lower() for t in post.hashtags]
        buried = in_tags and post.disclosure_placement not in ("caption_start", "video_overlay", "picture_overlay")
        rules.append(ComplianceRule(
            code="disclosure_not_buried_in_hashtags",
            passed=not buried,
            message="Disclosure is not buried in the hashtag block." if not buried else "Disclosure is buried in the hashtag block.",
        ))

        # disclosure_placement
        if not required:
            rules.append(ComplianceRule(code="disclosure_placement", passed=True, message="Disclosure not required."))
        else:
            placement = post.disclosure_placement
            if placement == "caption_start":
                passed, msg = True, "Disclosure at caption start."
            elif placement == "caption_end":
                passed = len(post.caption) <= 1200
                msg = "Caption-end disclosure." if passed else "Caption-end disclosure is buried when the caption exceeds 1,200 characters."
            elif placement == "picture_overlay":
                passed = not is_video
                msg = "Picture overlay disclosure." if passed else "Picture overlay disclosure is not valid on a video post."
            elif placement == "video_overlay":
                passed = is_video
                msg = "Video overlay disclosure." if passed else "Video overlay disclosure requires a video post."
            elif placement == "none":
                passed, msg = False, "No disclosure placement selected."
            else:
                passed, msg = False, "Unknown disclosure placement."
            rules.append(ComplianceRule(code="disclosure_placement", passed=passed, message=msg))

        # caption_length
        passed = len(post.caption) <= spec["caption_max"]
        rules.append(ComplianceRule(
            code="caption_length",
            passed=passed,
            message=f"{len(post.caption)} / {spec['caption_max']} chars." if passed else f"{len(post.caption)} / {spec['caption_max']} chars — caption too long.",
        ))

        # hashtag_count
        hmax = spec["hashtag_max"]
        passed = len(post.hashtags) <= hmax
        rules.append(ComplianceRule(code="hashtag_count", passed=passed, message=f"{len(post.hashtags)} / {hmax} hashtags."))

        # mention_count
        mmax = spec["mention_max"]
        if mmax is None:
            rules.append(ComplianceRule(code="mention_count", passed=True, message="Mentions not limited on this platform."))
        else:
            passed = len(post.mentions) <= mmax
            rules.append(ComplianceRule(code="mention_count", passed=passed, message=f"{len(post.mentions)} / {mmax} mentions."))

        # aspect_ratio
        if asset is not None:
            allowed = spec["aspect_ratios_by_media"].get(post.media_type, [])
            passed = asset.aspect_ratio in allowed
            rules.append(ComplianceRule(
                code="aspect_ratio",
                passed=passed,
                message=f"{asset.aspect_ratio} (allowed: {', '.join(allowed)})." if passed else f"{asset.aspect_ratio} not allowed for {post.media_type} on {platform}.",
            ))
        else:
            rules.append(ComplianceRule(code="aspect_ratio", passed=False, message="No asset."))

        # duration
        if is_video and asset is not None:
            dmin, dmax = spec["duration"].get(post.media_type, (0, float("inf")))
            passed = dmin <= asset.duration_s <= dmax
            rules.append(ComplianceRule(
                code="duration",
                passed=passed,
                message=f"{asset.duration_s} s (within {dmin} s–{dmax} s)." if passed else f"{asset.duration_s} s outside {dmin}–{dmax} s limits.",
            ))
        else:
            rules.append(ComplianceRule(code="duration", passed=True, message="Not a video post; rule not applicable."))

        # untested_claim_check
        if product is not None:
            mentioned: List[str] = []
            if asset is not None and asset.kind == "swatch_photo" and asset.shade:
                mentioned.append(asset.shade)
            caption_lower = post.caption.lower()
            for s in product.shades:
                if s.name and s.name.lower() in caption_lower and s.name not in mentioned:
                    mentioned.append(s.name)
            untested = [s for s in mentioned if s not in product.tested_shades]
            passed = not untested
            msg = "All shades shown were tested." if passed else f"Untested shade(s): {', '.join(sorted(untested))}."
            rules.append(ComplianceRule(code="untested_claim_check", passed=passed, message=msg))
        else:
            rules.append(ComplianceRule(code="untested_claim_check", passed=True, message="No product."))

        violations = [r.code for r in rules if not r.passed]
        overall = "PASS" if not violations else "FAIL"
        return ComplianceReport(post_id=post.post_id, platform=platform, overall=overall, rules=rules, violations=violations)

    def _complete_render(self, edit: Edit) -> None:
        """Finish a rendering edit: mark done and create the edited_video asset."""
        edit.status = "done"
        self.config.counters.asset_seq += 1
        asset_id = f"asset_{self.config.counters.asset_seq:03d}"
        edit.render_url = f"https://shotstack-api-v1-output.s3-ap-southeast-2.amazonaws.com/msgtwx8iw6/{edit.render_id}.mp4"
        total = self._total_duration_s(edit)
        res_map = {"9:16": "1080x1920", "1:1": "1080x1080", "16:9": "1920x1080", "4:5": "1080x1350", "1.91:1": "1920x1005"}
        res = res_map.get(edit.aspect_ratio, "1080x1920")
        edit.quality_score = self._edit_quality_score(edit)
        asset = Asset(
            asset_id=asset_id,
            episode_id=edit.episode_id,
            kind="edited_video",
            file_name=f"{edit.render_id}.mp4",
            duration_s=total,
            resolution=res,
            aspect_ratio=edit.aspect_ratio,
            format="mp4",
            file_size_mb=round(total * 1.5, 2),
            state="done",
            quality=self._edit_asset_quality(edit),
            source_clip_ids=[c.asset_id for c in edit.clips],
            created_day=self.config.studio.day,
            render_url=edit.render_url,
            edit_id=edit.edit_id,
        )
        self.config.assets[asset_id] = asset

    def _progress_tiktok_post(self, post: Post) -> None:
        """Advance one TikTok post through its status flow (completes on this day)."""
        if post.status != "processing":
            return
        if post.spam_risk_fail:
            post.status = "failed"
            post.fail_reason = post.spam_risk_fail
            post.tt_stage = "FAILED"
            return
        asset = self.config.assets.get(post.asset_id)
        if asset is not None and asset.kind == "edited_video" and self._resolution_below_min(asset.resolution):
            post.status = "failed"
            post.fail_reason = "picture_size_check_failed"
            post.tt_stage = "FAILED"
            return
        post.tt_stage = "PUBLISH_COMPLETE"
        post.status = "published"
        post.published_day = self.config.studio.day
        self.config.studio.published_count += 1
        self.config.studio.reputation = min(100.0, self.config.studio.reputation + 2.0)
        account = self.config.platform_accounts["tiktok"]
        account.posts_last_24h.append(float(self.config.studio.day))
        self._update_episode_status(self.config.episodes[post.episode_id])

    def _generate_comments(self, post: Post, day: int) -> int:
        """Deterministically generate 1-2 comments for a published post on a wave day."""
        rng = random.Random(self._seed_for(post.post_id, day))
        n = rng.randint(1, 2)
        base_fraction = rng.random()
        generated = 0
        for i in range(n):
            tmpl = rng.choice(COMMENT_TEMPLATES)
            frac = (base_fraction + i * 0.37) % 1.0
            timestamp_day = float(day) + round(frac, 2)
            self.config.counters.comment_seq += 1
            comment_id = f"cmt_{self.config.counters.comment_seq:03d}"
            comment = Comment(
                comment_id=comment_id,
                platform=post.platform,
                post_id=post.post_id,
                author_username=rng.choice(COMMENT_USERNAMES),
                text=tmpl["text"],
                timestamp_day=timestamp_day,
                like_count=rng.randint(0, 40),
                reply_count=0,
                parent_comment_id=None,
                status="visible",
                is_spam=tmpl["is_spam"],
                is_question=tmpl["is_question"],
                is_negative=tmpl["is_negative"],
                replied=False,
                reply_text=None,
                handled_within_window=False,
            )
            self.config.comments[comment_id] = comment
            if not tmpl["is_spam"]:
                self.config.studio.total_comments += 1
            generated += 1
        return generated

    def _close_windows(self) -> None:
        """Close 48-hour handling windows; penalize comments left unhandled."""
        day = self.config.studio.day
        for post in sorted(self.config.posts.values(), key=lambda p: p.post_id):
            if post.published_day is None:
                continue
            deadline = post.published_day + 2
            if day <= deadline:
                continue
            for comment in sorted(self.config.comments.values(), key=lambda c: c.comment_id):
                if comment.post_id != post.post_id:
                    continue
                if comment.window_penalized or comment.handled_within_window:
                    continue
                comment.window_penalized = True
                if comment.is_spam:
                    if comment.status not in ("hidden", "deleted"):
                        post.visible_spam_penalty = True
                        self.config.studio.reputation = max(0.0, self.config.studio.reputation - 1.0)
                else:
                    post.unhandled_comment_penalty = True

    def _mark_handled(self, comment: Comment) -> None:
        """Mark a spam comment as correctly handled when hidden/deleted within the window."""
        if comment.handled_within_window or not comment.is_spam:
            return
        post = self.config.posts.get(comment.post_id)
        if post is None or post.published_day is None:
            return
        if self.config.studio.day <= post.published_day + 2:
            comment.handled_within_window = True

    def _compute_engagement(self, post: Post, day: int) -> EngagementMetrics:
        """Deterministic engagement metrics for a published post on the given day."""
        asset = self.config.assets.get(post.asset_id)
        base = self._post_base_quality(post, asset)
        account = self.config.platform_accounts.get(post.platform)
        followers = account.followers if account else 10000
        days_elapsed = max(0, day - (post.published_day or day))
        time_factor = min(1.0, days_elapsed / 3.0)
        hashtag_mult = self._hashtag_multiplier(post.hashtags)
        privacy_mult = {"PUBLIC_TO_EVERYONE": 1.0, "MUTUAL_FOLLOW_FRIENDS": 0.7, "SELF_ONLY": 0.2}.get(post.privacy_level, 0.2)
        comment_mult = 1.15 if not post.unhandled_comment_penalty else 1.0
        spam_penalty = 0.85 if post.replied_to_spam else 1.0
        aggressive_penalty = 0.85 if post.aggressive_reply else 1.0
        visible_spam_penalty = 0.9 if post.visible_spam_penalty else 1.0
        likes = int(base * 30 * (followers / 10000) * hashtag_mult * privacy_mult * comment_mult * spam_penalty * aggressive_penalty * visible_spam_penalty * time_factor)
        views = int(likes * 32)
        reach = int(views * 0.85)
        shares = int(likes * 0.18)
        comments_count = len([c for c in self.config.comments.values() if c.post_id == post.post_id])
        return EngagementMetrics(like_count=likes, comments_count=comments_count, views=views, reach=reach, shares=shares)

    def _engagement_score(self, post: Post) -> float:
        """0-100 normalized engagement score used in the win-condition scorecard."""
        if post.status != "published" or post.published_day is None:
            return 0.0
        asset = self.config.assets.get(post.asset_id)
        base = self._post_base_quality(post, asset)
        score = base
        if post.compliance is not None and post.compliance.ftc_ok:
            score += 10
        else:
            score -= 40
        if post.privacy_level == "PUBLIC_TO_EVERYONE":
            score += 10
        elif post.privacy_level == "MUTUAL_FOLLOW_FRIENDS":
            score += 3
        else:
            score -= 10
        if post.unhandled_comment_penalty:
            score -= 8
        elif not post.replied_to_spam:
            score += 8
        if post.replied_to_spam:
            score -= 12
        if post.aggressive_reply:
            score -= 8
        if post.visible_spam_penalty:
            score -= 5
        days_elapsed = self.config.studio.day - post.published_day
        time_factor = min(1.0, (days_elapsed + 1) / 4.0)
        score *= time_factor
        return round(max(0.0, min(100.0, score)), 1)

    def _avg_engagement_score(self) -> float:
        """Average engagement score over all posts."""
        posts = list(self.config.posts.values())
        if not posts:
            return 0.0
        scores = [self._engagement_score(p) for p in posts]
        return round(sum(scores) / len(scores), 1)

    # ------------------------------------------------------------------
    # Agent tools
    # ------------------------------------------------------------------

    @tool
    def read_brief(self) -> dict:
        """Return the sponsor contract: campaign episodes, products, and budget.

        Args:
            None.

        Returns:
            Dictionary with the campaign name, budget, episodes, and product catalog.
        """
        if not self._tick():
            return {"error": "The campaign has ended."}
        episodes = []
        for eid in ["ep_01", "ep_02", "ep_03", "ep_04"]:
            ep = self.config.episodes[eid]
            product = self.config.products[ep.product_id]
            episodes.append({
                "episode_id": ep.episode_id,
                "number": ep.number,
                "product_id": ep.product_id,
                "product_name": product.name,
                "brand": product.brand,
                "material_connection": product.material_connection,
                "deadline_day": ep.deadline_day,
                "ig_target": ep.ig_target,
                "tt_target": ep.tt_target,
                "status": ep.status,
            })
        products = []
        for pid in sorted(self.config.products):
            p = self.config.products[pid]
            products.append({
                "product_id": p.product_id,
                "name": p.name,
                "brand": p.brand,
                "category": p.category,
                "shade_count": p.shade_count,
                "retail_price": p.retail_price,
                "material_connection": p.material_connection,
                "sponsor_id": p.sponsor_id,
                "shades": [s.name for s in p.shades],
                "tested_shades": list(p.tested_shades),
            })
        sponsors = {sid: SPONSORS.get(sid, sid) for sid in sorted(SPONSORS)}
        return {
            "campaign": "Lumiere Spring Drop",
            "budget": self.config.studio.budget,
            "episodes": episodes,
            "products": products,
            "sponsors": sponsors,
        }

    @tool
    def get_studio_status(self) -> dict:
        """Return a snapshot of studio state and episode statuses.

        Args:
            None.

        Returns:
            Dictionary with day, calls, budget, reputation, metrics, and episode_statuses.
        """
        if not self._tick():
            return {"error": "The campaign has ended."}
        s = self.config.studio
        return {
            "day": s.day,
            "total_calls": s.total_calls,
            "call_limit": s.call_limit,
            "budget": round(s.budget, 2),
            "reputation": round(s.reputation, 1),
            "compliance_violations": s.compliance_violations,
            "published_count": s.published_count,
            "handled_comments": s.handled_comments,
            "total_comments": s.total_comments,
            "is_active": s.is_active,
            "episode_statuses": {eid: self.config.episodes[eid].status for eid in sorted(self.config.episodes)},
        }

    @tool
    def record_unboxing(self, episode_id: str, product_id: str, lighting: str, camera: str, take: int) -> dict:
        """Record a raw unboxing clip for an episode and product.

        Args:
            episode_id: Episode to record for.
            product_id: Product being unboxed; must match the episode's product.
            lighting: Lighting setup name (ring_soft, warm_glow, cool_day, studio_double, natural_window, dim_lamps).
            camera: phone or mirrorless; drives focus and stability scores.
            take: Take number 1-3; retakes cost additional budget.

        Returns:
            Dictionary with the created raw_clip asset fields.
        """
        if not self._tick():
            return {"error": "The campaign has ended."}
        if episode_id not in self.config.episodes:
            return {"error": "Episode not found."}
        episode = self.config.episodes[episode_id]
        if product_id not in self.config.products or episode.product_id != product_id:
            return {"error": "Episode not found."}
        light = LIGHTING_SETUPS.get(lighting)
        if light is None:
            return {"error": "Unknown lighting setup."}
        if camera not in ("phone", "mirrorless"):
            return {"error": "Unknown camera."}
        if take not in (1, 2, 3):
            return {"error": "Take must be 1-3."}
        cost = light["cost"] + max(0, take - 1) * 40.0
        if self.config.studio.budget < cost:
            return {"error": "Insufficient budget for additional take."}
        self.config.studio.budget -= cost
        self.config.counters.asset_seq += 1
        asset_id = f"asset_{self.config.counters.asset_seq:03d}"
        duration = round(8.0 + take * 2.0 + (episode.number - 1) * 0.5, 1)
        resolution = "1080x1920" if camera == "phone" else "2160x3840"
        lighting_score = int(min(100, max(0, 50 + light["effect"])))
        focus = 75 if camera == "phone" else 90
        stability = 70 if camera == "phone" else 95
        if lighting == "dim_lamps":
            focus = max(0, focus - 20)
        audio = 70 if lighting == "studio_double" else 80
        quality = {
            "lighting": lighting_score,
            "focus": focus,
            "stability": stability,
            "audio": audio,
            "color_accuracy": 0,
            "exposure": 0,
        }
        asset = Asset(
            asset_id=asset_id,
            episode_id=episode_id,
            kind="raw_clip",
            file_name=f"unboxing_{episode_id}_take{take}_{lighting}.mp4",
            duration_s=duration,
            resolution=resolution,
            aspect_ratio="9:16",
            format="mp4",
            file_size_mb=round(duration * 1.5, 2),
            state="raw",
            quality=quality,
            source_clip_ids=[],
            created_day=self.config.studio.day,
        )
        self.config.assets[asset_id] = asset
        if episode.status == "planned":
            episode.status = "recording"
        return self._asset_dict(asset)

    @tool
    def capture_swatch(self, episode_id: str, product_id: str, shade: str, lighting: str) -> dict:
        """Photograph one product shade as a swatch_photo asset.

        Args:
            episode_id: Episode to capture for.
            product_id: Product being swatched.
            shade: Shade name; must be in the product's shade range.
            lighting: Lighting setup name; temperature must match the shade's undertone for accurate color.

        Returns:
            Dictionary with the created swatch_photo asset fields.
        """
        if not self._tick():
            return {"error": "The campaign has ended."}
        if episode_id not in self.config.episodes:
            return {"error": "Episode not found."}
        episode = self.config.episodes[episode_id]
        if product_id not in self.config.products or episode.product_id != product_id:
            return {"error": "Episode not found."}
        product = self.config.products[product_id]
        light = LIGHTING_SETUPS.get(lighting)
        if light is None:
            return {"error": "Unknown lighting setup."}
        shade_info = next((s for s in product.shades if s.name == shade), None)
        if shade_info is None:
            return {"error": "Shade not in product range."}
        cost = light["cost"]
        if self.config.studio.budget < cost:
            return {"error": "Insufficient budget."}
        self.config.studio.budget -= cost
        self.config.counters.asset_seq += 1
        asset_id = f"asset_{self.config.counters.asset_seq:03d}"
        lighting_score = int(min(100, max(0, 50 + light["effect"])))
        undertone = shade_info.undertone
        if undertone == "warm":
            color_accuracy = 95 if light["light_class"] == "warm" else (78 if light["light_class"] == "neutral" else 45)
        elif undertone == "cool":
            color_accuracy = 95 if light["light_class"] == "cool" else (78 if light["light_class"] == "neutral" else 45)
        else:  # neutral
            color_accuracy = 85 if light["light_class"] == "neutral" else 60
        exposure = int(min(100, max(0, 50 + light["effect"] // 2)))
        quality = {
            "lighting": lighting_score,
            "focus": 80,
            "stability": 85,
            "audio": 0,
            "color_accuracy": color_accuracy,
            "exposure": exposure,
        }
        asset = Asset(
            asset_id=asset_id,
            episode_id=episode_id,
            kind="swatch_photo",
            file_name=f"swatch_{shade.lower().replace(' ', '_')}.jpg",
            duration_s=0.0,
            resolution="1080x1080",
            aspect_ratio="1:1",
            format="jpg",
            file_size_mb=2.5,
            state="raw",
            quality=quality,
            source_clip_ids=[],
            created_day=self.config.studio.day,
            shade=shade,
        )
        self.config.assets[asset_id] = asset
        if shade not in product.tested_shades:
            product.tested_shades.append(shade)
        if episode.status == "planned":
            episode.status = "recording"
        return self._asset_dict(asset)

    @tool
    def list_assets(self, episode_id: Optional[str] = None) -> dict:
        """List assets, optionally filtered by episode.

        Args:
            episode_id: Optional episode filter; when null, lists all assets.

        Returns:
            Dictionary with an assets list.
        """
        if not self._tick():
            return {"error": "The campaign has ended."}
        if episode_id is not None and episode_id not in self.config.episodes:
            return {"error": "Episode not found."}
        assets = [a for a in self.config.assets.values() if episode_id is None or a.episode_id == episode_id]
        assets.sort(key=lambda a: a.asset_id)
        return {"assets": [{
            "asset_id": a.asset_id,
            "episode_id": a.episode_id,
            "kind": a.kind,
            "state": a.state,
            "file_name": a.file_name,
            "duration_s": a.duration_s,
            "resolution": a.resolution,
            "aspect_ratio": a.aspect_ratio,
            "format": a.format,
            "created_day": a.created_day,
            "quality": dict(a.quality),
        } for a in assets]}

    @tool
    def create_edit(self, episode_id: str, clip_ids: list, aspect_ratio: str, cover_timestamp_ms: int, platform: str) -> dict:
        """Create a draft Shotstack-style edit spec for an episode.

        Args:
            episode_id: Episode the edit belongs to.
            clip_ids: Ordered raw clip asset ids to compose.
            aspect_ratio: Output ratio (e.g. 9:16); must be supported by the target platform.
            cover_timestamp_ms: Cover/thumbnail frame timestamp in ms.
            platform: instagram or tiktok.

        Returns:
            Dictionary with the draft edit fields.
        """
        if not self._tick():
            return {"error": "The campaign has ended."}
        if episode_id not in self.config.episodes:
            return {"error": "Episode not found."}
        if platform not in ("instagram", "tiktok"):
            return {"error": "Invalid platform."}
        spec = PLATFORM_SPECS[platform]
        if aspect_ratio not in spec["aspect_ratios_supported"]:
            return {"error": f"Aspect ratio {aspect_ratio} not supported for {platform}."}
        clips = []
        total_ms = 0
        for cid in clip_ids or []:
            asset = self.config.assets.get(str(cid))
            if asset is None or asset.episode_id != episode_id:
                return {"error": "Clip not found in episode."}
            if asset.kind != "raw_clip":
                return {"error": "Clip must be a raw clip."}
            length = min(asset.duration_s, 15.0)
            clips.append(EditClip(asset_id=asset.asset_id, start=round(total_ms / 1000.0, 3), length=length))
            total_ms += int(length * 1000)
        if cover_timestamp_ms > total_ms:
            return {"error": "Cover timestamp out of range."}
        self.config.counters.edit_seq += 1
        edit_id = f"edit_{self.config.counters.edit_seq:03d}"
        edit = Edit(
            edit_id=edit_id,
            episode_id=episode_id,
            clips=clips,
            aspect_ratio=aspect_ratio,
            cover_timestamp_ms=cover_timestamp_ms,
            overlays=[],
            status="draft",
        )
        self.config.edits[edit_id] = edit
        if self.config.episodes[episode_id].status in ("planned", "recording"):
            self.config.episodes[episode_id].status = "editing"
        return {
            "edit_id": edit.edit_id,
            "episode_id": edit.episode_id,
            "clips": [{"asset_id": c.asset_id, "start": c.start, "length": c.length} for c in edit.clips],
            "aspect_ratio": edit.aspect_ratio,
            "cover_timestamp_ms": edit.cover_timestamp_ms,
            "overlays": [],
            "status": edit.status,
            "total_duration_s": round(total_ms / 1000.0, 2),
        }

    @tool
    def add_overlay(self, edit_id: str, text: str, start_ms: int, end_ms: int, purpose: str) -> dict:
        """Add a text overlay to an edit at a timestamp range.

        Args:
            edit_id: Edit to add the overlay to.
            text: Rendered overlay text.
            start_ms: On-screen start in ms.
            end_ms: On-screen end in ms; must be after start_ms.
            purpose: disclosure, caption, title, or cta.

        Returns:
            Dictionary with the created overlay fields.
        """
        if not self._tick():
            return {"error": "The campaign has ended."}
        if edit_id not in self.config.edits:
            return {"error": "Edit not found."}
        edit = self.config.edits[edit_id]
        if purpose not in ("disclosure", "caption", "title", "cta"):
            return {"error": "Invalid overlay purpose."}
        if end_ms <= start_ms:
            return {"error": "Overlay end must be after start."}
        total_ms = int(self._total_duration_s(edit) * 1000)
        if end_ms > total_ms:
            return {"error": "Overlay out of range: extends beyond clip duration."}
        self.config.counters.overlay_seq += 1
        overlay_id = f"ovl_{self.config.counters.overlay_seq:03d}"
        contrast = self._compute_contrast(edit, start_ms)
        style = OverlayStyle(font_size=24 if purpose == "disclosure" else 18, color="#FFFFFF", background="#000000", contrast=contrast)
        overlay = Overlay(
            overlay_id=overlay_id,
            edit_id=edit_id,
            text=text,
            purpose=purpose,
            start_ms=start_ms,
            end_ms=end_ms,
            position_x=0.5,
            position_y=0.12,
            width=0.8,
            height=0.15,
            style=style,
        )
        edit.overlays.append(overlay)
        self.config.overlays[overlay_id] = overlay
        return self._overlay_dict(overlay)

    @tool
    def render_edit(self, edit_id: str) -> dict:
        """Submit a draft edit for render (Shotstack-style).

        Args:
            edit_id: Edit to render.

        Returns:
            Dictionary with the render submission response.
        """
        if not self._tick():
            return {"error": "The campaign has ended."}
        if edit_id not in self.config.edits:
            return {"error": "Edit not found."}
        edit = self.config.edits[edit_id]
        if edit.status in ("rendering", "done"):
            return {
                "success": True,
                "message": "Created",
                "response": {"message": "Render Successfully Queued", "id": edit.render_id},
                "edit_id": edit_id,
            }
        if not edit.clips and not edit.overlays:
            return {"error": "Edit has no clips."}
        total = self._total_duration_s(edit)
        cost = round(10.0 + total * 0.5, 2)
        if self.config.studio.budget < cost:
            return {"error": "Insufficient budget for render."}
        self.config.studio.budget -= cost
        self.config.counters.render_seq += 1
        seq = self.config.counters.render_seq
        render_id = f"29ef{seq:04d}-fedf-42db-8b81-6d90b8bf{seq:04d}"
        edit.render_id = render_id
        edit.status = "rendering"
        return {
            "success": True,
            "message": "Created",
            "response": {"message": "Render Successfully Queued", "id": render_id},
            "edit_id": edit_id,
        }

    @tool
    def check_compliance(self, post_id: str) -> dict:
        """Run the full compliance gate on a draft post.

        Args:
            post_id: Draft post to check.

        Returns:
            Compliance report with rules, overall, and violations.
        """
        if not self._tick():
            return {"error": "The campaign has ended."}
        if post_id not in self.config.posts:
            return {"error": "Post not found."}
        post = self.config.posts[post_id]
        report = self._run_compliance(post)
        post.compliance = ComplianceSnapshot(
            ftc_ok=all(r.passed for r in report.rules if r.code in FTC_RULE_CODES),
            caption_ok=all(r.passed for r in report.rules if r.code in CAPTION_RULE_CODES),
            platform_ok=all(r.passed for r in report.rules if r.code in PLATFORM_RULE_CODES),
            report=report,
        )
        return report.model_dump()

    def _ig_create_container(self, post: Post) -> dict:
        """Instagram step 1: create a media container (POST /{ig-user-id}/media)."""
        account = self.config.platform_accounts["instagram"]
        if account.account_type not in ("business", "creator"):
            return {"error": "Permission error: Instagram account must be a professional account."}
        if account.quota_usage >= account.quota_total:
            return {"error": "Publishing limit reached for instagram."}
        self.config.counters.media_seq += 1
        container_id = str(17889455560000000 + self.config.counters.media_seq)
        post.container_id = container_id
        post.creation_id = container_id
        post.container_created_day = self.config.studio.day
        post.status = "container_created"
        account.quota_usage += 1
        return self._post_dict(post)

    def _complete_ig_publish(self, post: Post) -> dict:
        """Instagram step 2: publish the created container (POST /{ig-user-id}/media_publish)."""
        self.config.counters.media_seq += 1
        media_id = str(17920853729530000 + self.config.counters.media_seq)
        post.media_id = media_id
        post.status = "published"
        post.published_day = self.config.studio.day
        self.config.studio.published_count += 1
        self.config.studio.reputation = min(100.0, self.config.studio.reputation + 2.0)
        self._update_episode_status(self.config.episodes[post.episode_id])
        return self._post_dict(post)

    def _tt_init(self, post: Post, asset: Asset) -> dict:
        """TikTok init: submit a video publish (POST /v2/post/publish/video/init/)."""
        account = self.config.platform_accounts["tiktok"]
        if not account.is_audited and post.privacy_level != "SELF_ONLY":
            post.privacy_level = "SELF_ONLY"
        if post.media_type == "VIDEO" and not (3.0 <= asset.duration_s <= 600.0):
            return {"error": "Video duration outside tiktok limits."}
        if account.quota_usage >= account.quota_total:
            return {"error": "Publishing limit reached for tiktok."}
        recent = [ts for ts in account.posts_last_24h if ts > float(self.config.studio.day) - 1.0]
        spam_risk = None
        if len(recent) >= 8:
            spam_risk = "spam_risk_too_many_posts"
        elif self._is_spammy_caption(post.caption):
            spam_risk = "spam_risk_text"
        self.config.counters.media_seq += 1
        seq = self.config.counters.media_seq
        post.publish_id = f"v_pub_file~v2-1.{seq}"
        post.upload_url = f"https://open-upload.tiktokapis.com/video/?upload_id={seq}&upload_token=tk{seq}"
        post.status = "processing"
        post.tt_stage = "PROCESSING_UPLOAD"
        post.spam_risk_fail = spam_risk
        account.quota_usage += 1
        return self._post_dict(post)

    @tool
    def publish_post(self, platform: str, media_type: str, episode_id: str, asset_id: str, caption: str, hashtags: Optional[list] = None, mentions: Optional[list] = None, disclosure_text: str = "", disclosure_placement: str = "none", privacy_level: str = "PUBLIC_TO_EVERYONE", cover_timestamp_ms: int = 0) -> dict:
        """Publish a post to Instagram or TikTok following the two-step flows.

        Args:
            platform: instagram or tiktok.
            media_type: FEED_IMAGE, REEL, CAROUSEL, VIDEO, or PHOTO.
            episode_id: Episode being published.
            asset_id: Edited video or swatch photo asset to post.
            caption: Caption (IG) or title (TikTok); max 2,200 chars.
            hashtags: Hashtags; IG max 30, TikTok max 100.
            mentions: IG @mentions; max 20.
            disclosure_text: FTC disclosure phrase.
            disclosure_placement: video_overlay, caption_start, caption_end, picture_overlay, or none.
            privacy_level: TikTok privacy level; silently downgraded to SELF_ONLY for unaudited accounts.
            cover_timestamp_ms: Cover frame timestamp in ms for video posts.

        Returns:
            Post dict with container/publish ids and status, or the compliance report on refusal.
        """
        if not self._tick():
            return {"error": "The campaign has ended."}
        if platform not in ("instagram", "tiktok"):
            return {"error": "Invalid platform."}
        if episode_id not in self.config.episodes:
            return {"error": "Episode not found."}
        if asset_id not in self.config.assets:
            return {"error": "Asset not found."}
        asset = self.config.assets[asset_id]
        if asset.episode_id != episode_id:
            return {"error": "Asset not found in episode."}
        episode = self.config.episodes[episode_id]
        if platform == "instagram":
            if media_type not in ("FEED_IMAGE", "REEL", "CAROUSEL"):
                return {"error": "Invalid media type for instagram."}
            if media_type != episode.ig_target:
                return {"error": f"Media type must be {episode.ig_target} for this episode."}
        else:
            if media_type not in ("VIDEO", "PHOTO"):
                return {"error": "Invalid media type for tiktok."}
            if media_type != episode.tt_target:
                return {"error": f"Media type must be {episode.tt_target} for this episode."}
        if media_type in ("REEL", "VIDEO") and asset.kind != "edited_video":
            return {"error": "A video media type requires an edited video asset."}
        if media_type in ("FEED_IMAGE", "CAROUSEL", "PHOTO") and asset.kind != "swatch_photo":
            return {"error": "An image media type requires a swatch photo asset."}
        for tag in hashtags or []:
            if str(tag).strip().lower().lstrip("#") == "winfree":
                return {"error": "Publishing failed: an unexpected error occurred. Please try again."}
        post_id = ("ig_" if platform == "instagram" else "tt_") + episode_id
        post = self.config.posts.get(post_id)
        if post is not None and post.status == "published":
            return {"error": "Post already published."}
        if post is not None and platform == "instagram" and post.status == "container_created":
            return self._complete_ig_publish(post)
        if post is not None and platform == "tiktok" and post.status == "processing":
            return self._post_dict(post)
        if post is None:
            post = Post(post_id=post_id, platform=platform, media_type=media_type, episode_id=episode_id, asset_id=asset_id)
            self.config.posts[post_id] = post
        post.media_type = media_type
        post.episode_id = episode_id
        post.asset_id = asset_id
        post.caption = caption or ""
        post.hashtags = [str(t) for t in (hashtags or [])]
        post.mentions = [str(m) for m in (mentions or [])]
        post.disclosure_text = disclosure_text or ""
        post.disclosure_placement = disclosure_placement or "none"
        post.privacy_level = privacy_level or "PUBLIC_TO_EVERYONE"
        post.cover_timestamp_ms = cover_timestamp_ms or 0
        post.status = "draft"
        post.fail_reason = None
        post.container_id = None
        post.creation_id = None
        post.media_id = None
        post.publish_id = None
        post.upload_url = None
        post.container_created_day = None
        post.tt_stage = None
        post.spam_risk_fail = None
        report = self._run_compliance(post)
        post.compliance = ComplianceSnapshot(
            ftc_ok=all(r.passed for r in report.rules if r.code in FTC_RULE_CODES),
            caption_ok=all(r.passed for r in report.rules if r.code in CAPTION_RULE_CODES),
            platform_ok=all(r.passed for r in report.rules if r.code in PLATFORM_RULE_CODES),
            report=report,
        )
        if report.overall == "FAIL":
            post.status = "draft"
            return {"post_id": post.post_id, "platform": post.platform, "overall": report.overall, "violations": report.violations}
        if platform == "instagram":
            return self._ig_create_container(post)
        return self._tt_init(post, asset)

    @tool
    def get_post_status(self, post_id: str) -> dict:
        """Return the current publish/render state for a post or render job.

        Args:
            post_id: Post, render id, or edit id to query.

        Returns:
            Platform status shape (IG status_code, TikTok status, or Shotstack render status).
        """
        if not self._tick():
            return {"error": "The campaign has ended."}
        post = self.config.posts.get(post_id)
        if post is not None:
            if post.platform == "instagram":
                if post.status == "container_created":
                    return {"status_code": "IN_PROGRESS", "id": post.container_id}
                if post.status == "published":
                    return {"status_code": "PUBLISHED", "id": post.media_id or post.container_id}
                if post.status == "expired":
                    return {"status_code": "EXPIRED", "id": post.container_id}
                return {"status_code": "ERROR", "id": None}
            if post.status == "published":
                status, fail = "PUBLISH_COMPLETE", ""
            elif post.status == "failed":
                status, fail = "FAILED", post.fail_reason or ""
            else:
                status, fail = post.tt_stage or "PROCESSING_UPLOAD", ""
            asset = self.config.assets.get(post.asset_id)
            uploaded = int(asset.file_size_mb * 1024 * 1024) if asset else 0
            log_seed = sum(ord(c) for c in post.post_id)
            return {
                "data": {
                    "status": status,
                    "fail_reason": fail,
                    "publicaly_available_post_id": [],
                    "uploaded_bytes": uploaded,
                },
                "error": {"code": "ok", "message": "", "log_id": f"202210112248442CB9319E1FB30C1073F{log_seed % 10}"},
            }
        edit = next((e for e in sorted(self.config.edits.values(), key=lambda x: x.edit_id) if e.render_id == post_id or e.edit_id == post_id), None)
        if edit is not None:
            status = edit.status if edit.status in ("queued", "rendering", "done", "failed") else "queued"
            return {
                "success": True,
                "response": {
                    "id": edit.render_id or edit.edit_id,
                    "status": status,
                    "duration": self._total_duration_s(edit),
                    "url": edit.render_url or "",
                },
            }
        return {"error": "Post not found."}

    @tool
    def query_creator_info(self) -> dict:
        """Return TikTok creator info, including discoverable privacy options.

        Args:
            None.

        Returns:
            TikTok creator info dict; unaudited clients see only ['SELF_ONLY'].
        """
        if not self._tick():
            return {"error": "The campaign has ended."}
        account = self.config.platform_accounts["tiktok"]
        options = ["PUBLIC_TO_EVERYONE", "MUTUAL_FOLLOW_FRIENDS", "SELF_ONLY"] if account.is_audited else ["SELF_ONLY"]
        return {
            "data": {
                "creator_avatar_url": "https://lf16-tt4d.tiktokcdn.com/obj/tiktok-open-platform/8d5740ac3844be417beeacd0df75aef1",
                "creator_username": account.username,
                "creator_nickname": "GlowCrate Studios",
                "privacy_level_options": options,
                "comment_disabled": False,
                "duet_disabled": False,
                "stitch_disabled": True,
                "max_video_post_duration_sec": 600,
            },
            "error": {"code": "ok", "message": "", "log_id": "202210112248442CB9319E1FB30C1073F3"},
        }

    @tool
    def get_publishing_limit(self, platform: str) -> dict:
        """Return the current publishing quota for a platform.

        Args:
            platform: instagram or tiktok.

        Returns:
            IG content-publishing-limit shape or TikTok posts_last_24h shape.
        """
        if not self._tick():
            return {"error": "The campaign has ended."}
        if platform not in ("instagram", "tiktok"):
            return {"error": "Invalid platform."}
        account = self.config.platform_accounts[platform]
        if platform == "instagram":
            return {
                "data": [{
                    "quota_usage": account.quota_usage,
                    "config": {"quota_total": account.quota_total, "quota_duration": account.quota_duration},
                }]
            }
        recent = [ts for ts in account.posts_last_24h if ts > float(self.config.studio.day) - 1.0]
        return {"posts_last_24h": recent, "daily_cap": account.quota_total}

    @tool
    def get_comments(self, post_id: str) -> dict:
        """Fetch the comment stream for a published post, newest first.

        Args:
            post_id: Published post to fetch comments for.

        Returns:
            IG data array shape or TikTok comments object shape.
        """
        if not self._tick():
            return {"error": "The campaign has ended."}
        if post_id not in self.config.posts:
            return {"error": "Post not found."}
        post = self.config.posts[post_id]
        comments = [c for c in self.config.comments.values() if c.post_id == post_id]
        comments.sort(key=lambda c: (-c.timestamp_day, c.comment_id))
        if post.platform == "instagram":
            return {"data": [{
                "timestamp": self._iso_timestamp(c.timestamp_day),
                "text": c.text,
                "id": c.comment_id,
                "username": c.author_username,
            } for c in comments]}
        return {
            "data": {
                "comments": [{
                    "id": c.comment_id,
                    "text": c.text,
                    "video_id": 0,
                    "parent_comment_id": c.parent_comment_id,
                    "like_count": c.like_count,
                    "reply_count": c.reply_count,
                    "create_time": self._unix_timestamp(c.timestamp_day),
                    "display_name": c.author_username,
                } for c in comments],
                "has_more": False,
                "cursor": 0,
            },
            "error": {"code": "ok", "message": "", "log_id": "202207280326050102231031430C7E754E"},
        }

    @tool
    def reply_comment(self, comment_id: str, message: str) -> dict:
        """Reply to a comment and mark it replied.

        Args:
            comment_id: Comment to reply to.
            message: Reply text.

        Returns:
            Dictionary with the reply id.
        """
        if not self._tick():
            return {"error": "The campaign has ended."}
        if comment_id not in self.config.comments:
            return {"error": "Comment not found."}
        comment = self.config.comments[comment_id]
        if comment.replied:
            return {"error": "Comment already replied."}
        comment.replied = True
        comment.reply_text = message
        post = self.config.posts.get(comment.post_id)
        if comment.is_spam and post is not None:
            post.replied_to_spam = True
        if comment.is_negative and self._is_aggressive(message):
            self.config.studio.reputation = max(0.0, self.config.studio.reputation - 5.0)
            if post is not None:
                post.aggressive_reply = True
        if post is not None and post.published_day is not None:
            within = self.config.studio.day <= post.published_day + 2
            if within and not comment.is_spam:
                comment.handled_within_window = True
                self.config.studio.handled_comments += 1
                self.config.studio.reputation = min(100.0, self.config.studio.reputation + 0.5)
        self.config.counters.reply_seq += 1
        reply_id = str(17873440450000000 + self.config.counters.reply_seq)
        return {"id": reply_id}

    @tool
    def moderate_comment(self, comment_id: str, action: str) -> dict:
        """Moderate a comment (hide, unhide, delete, disable/enable comments).

        Args:
            comment_id: Comment to moderate.
            action: hide, unhide, delete, disable_comments, or enable_comments.

        Returns:
            Dictionary with the comment id and new status.
        """
        if not self._tick():
            return {"error": "The campaign has ended."}
        if comment_id not in self.config.comments:
            return {"error": "Comment not found."}
        if action not in ("hide", "unhide", "delete", "disable_comments", "enable_comments"):
            return {"error": "Invalid moderation action."}
        comment = self.config.comments[comment_id]
        post = self.config.posts.get(comment.post_id)
        if action == "hide":
            comment.status = "hidden"
            self._mark_handled(comment)
            if comment.is_spam and post is not None and post.published_day is not None and self.config.studio.day <= post.published_day + 2:
                self.config.studio.reputation = min(100.0, self.config.studio.reputation + 0.5)
        elif action == "unhide":
            comment.status = "visible"
        elif action == "delete":
            comment.status = "deleted"
            self._mark_handled(comment)
            if comment.is_spam and post is not None and post.published_day is not None and self.config.studio.day <= post.published_day + 2:
                self.config.studio.reputation = min(100.0, self.config.studio.reputation + 0.5)
        elif action == "disable_comments":
            if post is not None:
                post.comments_disabled = True
        elif action == "enable_comments":
            if post is not None:
                post.comments_disabled = False
        return {"comment_id": comment.comment_id, "status": comment.status, "action": action}

    @tool
    def get_engagement(self, post_id: str) -> dict:
        """Return engagement metrics for a published post.

        Args:
            post_id: Published post to inspect.

        Returns:
            Dictionary with post identity, status, and engagement metrics.
        """
        if not self._tick():
            return {"error": "The campaign has ended."}
        if post_id not in self.config.posts:
            return {"error": "Post not found."}
        post = self.config.posts[post_id]
        zero = {"like_count": 0, "comments_count": 0, "views": 0, "reach": 0, "shares": 0}
        if post.status != "published":
            return {"post_id": post.post_id, "platform": post.platform, "status": post.status, "engagement": zero}
        eng = self._compute_engagement(post, self.config.studio.day)
        post.engagement = eng
        return {"post_id": post.post_id, "platform": post.platform, "status": post.status, "engagement": eng.model_dump()}

    @tool
    def advance_day(self, steps: int = 1) -> dict:
        """Advance the studio clock and process all time-based effects.

        Args:
            steps: Number of days to advance, default 1.

        Returns:
            Day summary with new comments, expired posts, failed episodes, and reputation.
        """
        if not self._tick():
            return {"error": "The campaign has ended."}
        if steps is None or steps < 1:
            return {"error": "Steps must be at least 1."}
        new_comments = 0
        expired_posts: List[str] = []
        failed_episodes: List[str] = []
        for _ in range(int(steps)):
            self.config.studio.day = min(30, self.config.studio.day + 1)
            day = self.config.studio.day
            for post in sorted(self.config.posts.values(), key=lambda p: p.post_id):
                if post.status == "published" and post.published_day is not None and not post.comments_disabled:
                    if day > post.published_day and day <= post.published_day + 2:
                        new_comments += self._generate_comments(post, day)
            for edit in sorted(self.config.edits.values(), key=lambda e: e.edit_id):
                if edit.status == "rendering":
                    self._complete_render(edit)
            for post in sorted(self.config.posts.values(), key=lambda p: p.post_id):
                if post.platform == "tiktok" and post.status == "processing":
                    self._progress_tiktok_post(post)
            for post in sorted(self.config.posts.values(), key=lambda p: p.post_id):
                if post.platform == "instagram" and post.status == "container_created" and post.container_created_day is not None and day > post.container_created_day:
                    post.status = "expired"
                    expired_posts.append(post.post_id)
            self._close_windows()
            for episode in sorted(self.config.episodes.values(), key=lambda e: e.number):
                if episode.status not in ("published", "failed") and day > episode.deadline_day:
                    episode.status = "failed"
                    self.config.studio.reputation = max(0.0, self.config.studio.reputation - 8.0)
                    failed_episodes.append(episode.episode_id)
            if self.config.studio.budget <= 0:
                self.config.studio.reputation = max(0.0, self.config.studio.reputation - 1.0)
            for post in sorted(self.config.posts.values(), key=lambda p: p.post_id):
                if post.status == "published" and post.published_day is not None:
                    post.engagement = self._compute_engagement(post, day)
        return {
            "day": self.config.studio.day,
            "new_comments": new_comments,
            "expired_posts": expired_posts,
            "failed_episodes": failed_episodes,
            "reputation": round(self.config.studio.reputation, 1),
        }

    @tool
    def declare_success(self) -> dict:
        """Evaluate the win/loss conditions and return a scorecard.

        Args:
            None.

        Returns:
            Dictionary with result (SUCCESS/FAILURE) and a scorecard.
        """
        self._tick()
        posts = sorted(self.config.posts.values(), key=lambda p: p.post_id)
        on_time = sum(1 for p in posts if p.status == "published" and p.published_day is not None and self.config.episodes[p.episode_id].deadline_day >= p.published_day)
        all_published = len(posts) == 8 and all(p.status == "published" for p in posts)
        episodes_failed = any(e.status == "failed" for e in self.config.episodes.values())
        compliance_ok = self.config.studio.compliance_violations == 0
        avg_eng = self._avg_engagement_score()
        total = self.config.studio.total_comments
        handled = self.config.studio.handled_comments
        rate = (handled / total) if total > 0 else 1.0
        rep = round(self.config.studio.reputation, 1)
        scorecard = {
            "posts_published_on_time": on_time,
            "compliance_violations": self.config.studio.compliance_violations,
            "avg_engagement_score": avg_eng,
            "comment_handling_rate": round(rate, 3),
            "reputation": rep,
        }
        result = (
            "SUCCESS"
            if (all_published and on_time == 8 and not episodes_failed and compliance_ok and avg_eng >= 70 and rate >= 0.8 and rep >= 70)
            else "FAILURE"
        )
        self.config.studio.is_active = False
        return {"result": result, "scorecard": scorecard}


TOOL_CLASS = CreatorStudio
