"""CreatorPipeline: film -> edit -> publish a long-form video, companion blog post,
and social teasers with clear-and-conspicuous paid-partnership disclosure compliance
under FTC 16 CFR Part 255.
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Dict, List, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Reference constants
# ---------------------------------------------------------------------------

CALL_LIMIT = 250
PENALTY_PER_VIOLATION = 53088
REFRESH_DAYS = [5, 10, 15]
DATASET_FREEZE_DAY = 15
APPROVAL_DELAY_DAYS = 0.5
CONTAINER_EXPIRY_DAYS = 1.0

RENDER_FORMATS = {
    "h264_1080p": {"credits": 25, "days": 1.0, "publishable": True, "quality_penalty": 0},
    "h264_4k": {"credits": 40, "days": 1.5, "publishable": True, "quality_penalty": 0},
    "h264_720p": {"credits": 18, "days": 0.75, "publishable": True, "quality_penalty": 8},
    "prores_422": {"credits": 20, "days": 1.0, "publishable": False, "quality_penalty": 0},
    "prores_4444": {"credits": 25, "days": 1.25, "publishable": False, "quality_penalty": 0},
}

SHOT_LIST = {
    "shot_01": {"name": "Trailhead intro, golden hour", "shot_type": "intro", "resolution": "4K", "duration_range": (25.0, 40.0), "size_range": (6.0, 10.0), "usable_blog": True, "variance": "high"},
    "shot_02": {"name": "Packing the Pro 45L", "shot_type": "product_demo", "resolution": "4K", "duration_range": (40.0, 60.0), "size_range": (10.0, 16.0), "usable_blog": True, "variance": "medium"},
    "shot_03": {"name": "Wearing and loading the pack on trail", "shot_type": "product_demo", "resolution": "4K", "duration_range": (45.0, 70.0), "size_range": (12.0, 20.0), "usable_blog": True, "variance": "high"},
    "shot_04": {"name": "Review talking head", "shot_type": "review_talking", "resolution": "1080p", "duration_range": (60.0, 90.0), "size_range": (8.0, 14.0), "usable_blog": False, "variance": "low"},
    "shot_05": {"name": "Closeup fabric and stitching", "shot_type": "closeup", "resolution": "4K", "duration_range": (15.0, 30.0), "size_range": (4.0, 8.0), "usable_blog": True, "variance": "low"},
    "shot_06": {"name": "Closeup zippers and harness", "shot_type": "closeup", "resolution": "4K", "duration_range": (15.0, 30.0), "size_range": (4.0, 8.0), "usable_blog": True, "variance": "low"},
    "shot_07": {"name": "Weight test rig", "shot_type": "data_visual", "resolution": "4K", "duration_range": (20.0, 35.0), "size_range": (5.0, 9.0), "usable_blog": True, "variance": "low"},
    "shot_08": {"name": "Outro trail b-roll", "shot_type": "broll", "resolution": "1080p", "duration_range": (20.0, 40.0), "size_range": (4.0, 8.0), "usable_blog": True, "variance": "medium"},
}

TEASER_REACH_BASE = {
    "instagram_feed": 9000,
    "instagram_reel": 12000,
    "tiktok": 14000,
    "x": 8000,
}

START_KEYWORDS = ("paid", "sponsored", "sponsor", "advertisement", "ad:", "#ad", "#sponsored", "given to me")
ACCEPTABLE_KEYWORDS = START_KEYWORDS + ("provided", "compensated")
BAD_HASHTAGS = ("#sp", "#spon", "#collab", "#trailmarkad")


def _aperture_number(aperture: str) -> float:
    """Parse an aperture string like f/2.8 to a number."""
    s = aperture.strip().lower()
    if s.startswith("f/"):
        s = s[2:]
    try:
        return float(s)
    except ValueError:
        return 4.0


def _iso_duration(seconds: float) -> str:
    """Format a duration in seconds as an ISO 8601 duration (e.g. PT9M12S)."""
    total = max(0, int(round(seconds)))
    h = total // 3600
    m = (total % 3600) // 60
    s = total % 60
    parts = []
    if h:
        parts.append(f"{h}H")
    if m:
        parts.append(f"{m}M")
    if s or not parts:
        parts.append(f"{s}S")
    return "PT" + "".join(parts)


def _col_type(t) -> str:
    """Normalize a column type to numeric|text."""
    return "numeric" if str(t).lower().strip() == "numeric" else "text"


# ---------------------------------------------------------------------------
# Database schema (Pydantic v2 models)
# ---------------------------------------------------------------------------

class Compensation(BaseModel):
    """The creator's compensation for the brand deal."""
    fee_usd: float = Field(default=8000.0, ge=0, description="Cash fee paid by the brand.")
    product: str = Field(default="Trailmark Pro 45L Pack", description="Free product provided to the creator.")


class ClaimMaterials(BaseModel):
    """The brand's claim sheet: test datasets that blog tables must quote."""
    datasets: List[str] = Field(
        default=["ds_pack_load", "ds_pack_water", "ds_comfort", "ds_trail"],
        description="TestDataset ids supplied by the brand.",
    )


class BrandPartner(BaseModel):
    """The paying advertiser behind the endorsement (the material connection)."""
    brand_id: str = Field(default="brand_trailmark", description="Unique brand id.")
    name: str = Field(default="Trailmark", description="Display name of the advertiser.")
    category: str = Field(default="Outdoor gear", description="Product category.")
    product_name: str = Field(default="Trailmark Pro 45L Pack", description="Endorsed product name.")
    compensation_type: List[str] = Field(default=["cash_fee", "free_product"], description="Material-connection types.")
    instagram_handle: str = Field(default="@trailmarkgear", description="Instagram business-partner handle.")
    approval_status: str = Field(default="pending", pattern="^(pending|approved)$", description="Business-partner tag approval status.")
    approval_requested_day: Optional[float] = Field(default=None, description="Day the paid-partnership tag was requested from the brand.")
    claim_materials: ClaimMaterials = Field(default_factory=ClaimMaterials, description="Brand claim sheet and test datasets.")


class DatasetRow(BaseModel):
    """One row of a brand TestDataset."""
    label: str = Field(..., description="Row label.")
    values: List[float] = Field(default=[], description="Numeric values for the row.")


class TestDataset(BaseModel):
    """Brand-supplied test results used to substantiate claims (FTC 255.2)."""
    dataset_id: str = Field(..., description="Unique dataset id.")
    name: str = Field(..., description="Dataset name.")
    revision: int = Field(default=1, ge=1, description="Revision; increments on hidden refresh days.")
    columns: List[str] = Field(default=[], description="Column names.")
    series: List[DatasetRow] = Field(default=[], description="Source-of-truth rows.")


class FootageClip(BaseModel):
    """Raw filmed footage with visible metadata plus hidden quality/defect attributes."""
    clip_id: str = Field(..., description="Clip id.")
    name: str = Field(..., description="Visible clip name.")
    shot_type: str = Field(..., description="intro|product_demo|review_talking|broll|closeup|data_visual")
    camera_id: str = Field(..., description="cam_a|cam_b")
    resolution: str = Field(..., description="4K|1080p")
    exposure_mode: str = Field(..., description="manual|auto")
    aperture: str = Field(..., description="Aperture value, e.g. f/4")
    duration_sec: float = Field(..., ge=0, description="Duration in seconds.")
    size_gb: float = Field(..., ge=0, description="Storage size in GB.")
    usable_blog: bool = Field(..., description="Whether a frame can be exported as a blog image.")
    brand_visible: bool = Field(..., description="Whether the Trailmark product is clearly on screen.")
    flicker_risk: float = Field(default=0.0, ge=0, le=1, description="Hidden flicker risk; never returned by tools.")
    focus_quality: float = Field(default=1.0, ge=0, le=1, description="Hidden focus quality; never returned by tools.")
    white_balance_drift: float = Field(default=0.0, ge=0, le=1, description="Hidden white-balance drift; never returned by tools.")


class OverlayPlacement(BaseModel):
    """A data overlay placed on a timeline section."""
    overlay_id: str = Field(..., description="Unique overlay id.")
    dataset_id: str = Field(..., description="TestDataset id visualized.")
    chart_type: str = Field(..., description="line|bar|area|scatter|radial")
    snapshot_revision: int = Field(..., ge=1, description="Dataset revision at overlay creation.")
    warning: Optional[str] = Field(default=None, description="Chart-fit warning.")


class Narration(BaseModel):
    """Recorded narration for a section (duration is hidden from tool output)."""
    narration_id: str = Field(..., description="Unique narration id.")
    script_text: str = Field(..., description="Narration script.")
    duration_sec: float = Field(..., ge=0, description="Hidden narration duration at 150 wpm.")


class DisclosureSlot(BaseModel):
    """FTC placement record for a timeline section."""
    verbal: bool = Field(default=False, description="Whether a verbal disclosure is present.")
    on_screen: bool = Field(default=False, description="Whether an on-screen disclosure is present.")
    position_sec: int = Field(default=0, ge=0, description="Disclosure position in seconds.")
    text: str = Field(default="", description="Disclosure text.")


class TimelineSection(BaseModel):
    """A fixed edit-timeline section holding a placed clip, overlay, narration, and disclosure record."""
    section_id: str = Field(..., description="sec_intro|sec_demo|sec_review|sec_data|sec_outro")
    expected_type: str = Field(..., description="Expected clip type for this section.")
    clip_id: Optional[str] = Field(default=None, description="Placed clip id.")
    overlay_id: Optional[str] = Field(default=None, description="Placed overlay id.")
    narration_id: Optional[str] = Field(default=None, description="Recorded narration id.")
    duration_sec: float = Field(default=0.0, ge=0, description="Section duration in seconds.")
    disclosure_slot: Optional[DisclosureSlot] = Field(default=None, description="FTC placement record.")


class VideoSnippet(BaseModel):
    """YouTube video snippet (subset of the Data API v3 resource)."""
    publishedAt: str = Field(default="", description="ISO-8601 publish time.")
    channelId: str = Field(default="UC_x5XG1OV2P6uZZ5FSM9Ttw", description="Channel id.")
    title: str = Field(default="", max_length=100, description="Video title (<=100 chars).")
    description: str = Field(default="", max_length=5000, description="Video description (<=5000 bytes).")
    thumbnails: Dict[str, Dict[str, Union[str, int]]] = Field(default={}, description="Thumbnail map.")
    channelTitle: str = Field(default="Trail Tested", description="Channel name.")
    tags: List[str] = Field(default=[], description="Video tags.")
    categoryId: str = Field(default="26", description="YouTube category id.")
    liveBroadcastContent: str = Field(default="none", description="API field.")
    localized: Dict[str, str] = Field(default={}, description="Localized title/description.")


class VideoStatus(BaseModel):
    """YouTube video status (subset of the Data API v3 resource)."""
    uploadStatus: str = Field(default="processed", description="Upload status.")
    privacyStatus: str = Field(default="public", pattern="^(private|unlisted|public)$", description="Privacy status.")
    license: str = Field(default="youtube", description="License.")
    embeddable: bool = Field(default=True, description="Whether the video is embeddable.")
    publicStatsViewable: bool = Field(default=True, description="Stats visibility.")
    selfDeclaredMadeForKids: bool = Field(default=False, description="Made-for-kids flag.")
    containsSyntheticMedia: bool = Field(default=False, description="Synthetic media flag.")


class VideoContentDetails(BaseModel):
    """YouTube video contentDetails (subset)."""
    duration: str = Field(default="PT0M0S", description="ISO 8601 duration.")
    dimension: str = Field(default="2d", description="Dimension.")
    definition: str = Field(default="hd", description="Definition.")
    caption: str = Field(default="true", description="Caption availability.")
    licensedContent: bool = Field(default=True, description="Licensed content.")
    projection: str = Field(default="rectangular", description="Projection.")


class VideoPaidProductPlacementDetails(BaseModel):
    """YouTube Studio paid-promotion declaration (paid promotion box)."""
    hasPaidProductPlacement: bool = Field(default=False, description="YouTube Studio paid promotion box.")


class VerbalDisclosure(BaseModel):
    """Spoken disclosure slot for the video."""
    text: str = Field(default="", description="Spoken disclosure text.")
    position_sec: int = Field(default=0, ge=0, description="Second the disclosure begins.")


class OnScreenDisclosure(BaseModel):
    """On-screen disclosure slot for the video."""
    text: str = Field(default="", description="On-screen disclosure text.")
    start_sec: int = Field(default=0, ge=0, description="Second the disclosure appears.")
    end_sec: int = Field(default=0, ge=0, description="Second the disclosure disappears.")
    contrast_ok: bool = Field(default=True, description="Whether the on-screen disclosure has sufficient contrast.")


class VideoDraft(BaseModel):
    """The rendered YouTube-style video draft."""
    video_id: Optional[str] = Field(default=None, description="YouTube video id assigned at publish.")
    snippet: VideoSnippet = Field(default_factory=VideoSnippet, description="Video snippet.")
    status: VideoStatus = Field(default_factory=VideoStatus, description="Video status.")
    contentDetails: VideoContentDetails = Field(default_factory=VideoContentDetails, description="Content details.")
    paidProductPlacementDetails: VideoPaidProductPlacementDetails = Field(default_factory=VideoPaidProductPlacementDetails, description="Paid promotion details.")
    recordingDetails: Dict[str, str] = Field(default={}, description="Recording details.")
    render_status: str = Field(default="queued", pattern="^(queued|done|invalidated)$", description="Render status.")
    render_format: Optional[str] = Field(default=None, description="Format of the final render.")
    artifacts: List[str] = Field(default=[], description="Observed defects.")
    quality_estimate: Dict[str, float] = Field(default={}, description="Preview quality sub-scores.")
    quality_score: Optional[int] = Field(default=None, ge=0, le=100, description="Final video quality at publish.")
    verbal_disclosure: Optional[VerbalDisclosure] = Field(default=None, description="Verbal disclosure slot.")
    on_screen_disclosure: Optional[OnScreenDisclosure] = Field(default=None, description="On-screen disclosure slot.")


class BlogTitle(BaseModel):
    """WordPress post title (rendered/raw)."""
    rendered: str = Field(default="", description="Rendered title.")
    raw: str = Field(default="", description="Raw title.")


class BlogContent(BaseModel):
    """WordPress post content (rendered/raw HTML)."""
    rendered: str = Field(default="", description="Rendered HTML.")
    raw: str = Field(default="", description="Raw HTML.")


class BlogSection(BaseModel):
    """A heading/body section of the blog post."""
    heading_level: int = Field(..., ge=1, le=6, description="Heading level 1-6.")
    heading_text: str = Field(..., description="Heading text.")
    body: str = Field(default="", description="Body HTML.")


class ColumnDef(BaseModel):
    """A table column definition."""
    name: str = Field(..., description="Column name.")
    type: str = Field(..., pattern="^(numeric|text)$", description="numeric|text")


class DataTable(BaseModel):
    """A blog data table; the claim-substantiation surface (FTC 255.2)."""
    table_id: str = Field(..., description="Unique table id.")
    caption: str = Field(default="", description="Table caption.")
    has_header_row: bool = Field(default=False, description="Whether the table has a header row.")
    uses_scope: bool = Field(default=False, description="Whether header cells use scope.")
    columns: List[ColumnDef] = Field(default=[], description="Column definitions.")
    rows: List[List[Union[str, int, float]]] = Field(default=[], description="Row values.")
    source_dataset_id: Optional[str] = Field(default=None, description="Substantiating TestDataset id.")
    snapshot_revision: Optional[int] = Field(default=None, ge=1, description="Dataset revision at creation.")


class BlogDisclosure(BaseModel):
    """Blog disclosure and its placement."""
    text: str = Field(default="", description="Disclosure wording.")
    position: str = Field(default="top", pattern="^(top|bottom|about_page)$", description="Disclosure placement.")


class BlogPost(BaseModel):
    """The WordPress-style companion blog post."""
    post_id: int = Field(default=0, ge=0, description="WordPress post id.")
    title: BlogTitle = Field(default_factory=BlogTitle, description="Post title.")
    slug: str = Field(default="", description="Unique post slug.")
    status: str = Field(default="draft", pattern="^(draft|pending|publish)$", description="WordPress status.")
    content: BlogContent = Field(default_factory=BlogContent, description="Post content HTML.")
    featured_media: Optional[int] = Field(default=None, description="WordPress media id.")
    categories: List[int] = Field(default=[2, 4], description="WordPress category ids.")
    tags: List[int] = Field(default=[11, 14], description="WordPress tag ids.")
    author: int = Field(default=12, description="Creator user id.")
    disclosure: Optional[BlogDisclosure] = Field(default=None, description="Blog disclosure and placement.")
    sections: List[BlogSection] = Field(default=[], description="Post sections.")
    tables: List[DataTable] = Field(default=[], description="Data tables.")
    video_embedded: bool = Field(default=False, description="Whether the video is embedded via WP oEmbed.")
    meta_description: str = Field(default="", description="SEO meta description.")
    quality_score: Optional[int] = Field(default=None, ge=0, le=100, description="Final blog quality at publish.")


class DisclosureDeclaration(BaseModel):
    """The recorded disclosure for a deliverable."""
    deliverable_id: str = Field(default="", description="Deliverable id.")
    platform_tool: Dict[str, Union[bool, str, int, float]] = Field(default={}, description="Platform-native tool flags.")
    in_content: Dict[str, str] = Field(default={}, description="In-content disclosure wording.")
    placement: Dict[str, Union[bool, str, int, float]] = Field(default={}, description="Placement metadata.")
    status: str = Field(default="none", pattern="^(none|partial|compliant)$", description="Computed status.")
    issues: List[str] = Field(default=[], description="Audit issue strings with rule citations.")


class MediaState(BaseModel):
    """Per-platform media state for a social teaser."""
    container_id: Optional[str] = Field(default=None, description="Instagram container id.")
    status_code: Optional[str] = Field(default=None, description="Instagram status_code.")
    media_id: Optional[str] = Field(default=None, description="Instagram published media id.")
    publish_id: Optional[str] = Field(default=None, description="TikTok publish id.")
    upload_url: Optional[str] = Field(default=None, description="TikTok upload URL.")
    status: Optional[str] = Field(default=None, description="TikTok/X status.")
    media_id_string: Optional[str] = Field(default=None, description="X media id string.")
    media_key: Optional[str] = Field(default=None, description="X media key.")
    expires_after_secs: Optional[int] = Field(default=None, description="X media expiry in seconds.")
    tweet_id: Optional[str] = Field(default=None, description="X tweet id.")
    privacy_level: Optional[str] = Field(default=None, description="TikTok privacy level.")
    media_type: Optional[str] = Field(default=None, description="Instagram media type.")


class SocialTeaser(BaseModel):
    """A teaser post on one target platform."""
    teaser_id: str = Field(..., description="Unique teaser id.")
    platform: str = Field(..., pattern="^(instagram_feed|instagram_reel|tiktok|x)$", description="Target platform.")
    clip_id: str = Field(..., description="Source clip id.")
    caption: str = Field(default="", description="Caption text.")
    media_state: MediaState = Field(default_factory=MediaState, description="Per-platform media state.")
    created_at_day: float = Field(default=1.0, ge=0, description="Day the container/media was created.")
    published: bool = Field(default=False, description="Whether the teaser is published.")
    published_at_day: Optional[float] = Field(default=None, description="Day the teaser was published.")
    disclosure: DisclosureDeclaration = Field(default_factory=DisclosureDeclaration, description="Disclosure declaration.")
    reach_gained: int = Field(default=0, ge=0, description="Reach contributed to CampaignState.")


class ComplianceFinding(BaseModel):
    """One FTC-style audit finding."""
    deliverable_id: str = Field(default="", description="Deliverable the finding applies to.")
    severity: str = Field(default="warning", pattern="^(info|warning|critical)$", description="Severity.")
    rule: str = Field(default="", description="Regulation or platform policy citation.")
    message: str = Field(default="", description="Explanation.")
    penalty_exposure_usd: int = Field(default=0, ge=0, description="Per-finding penalty contribution.")


class ComplianceAudit(BaseModel):
    """The result of a run_compliance_audit call."""
    audit_id: str = Field(..., description="Unique audit id.")
    run_day: float = Field(..., ge=0, description="Day the audit ran.")
    findings: List[ComplianceFinding] = Field(default=[], description="Findings.")
    violation_count: int = Field(default=0, ge=0, description="Count of critical/warning findings.")
    penalty_exposure_usd: int = Field(default=0, ge=0, description="violation_count * 53088.")
    compliance_score: float = Field(default=0.0, ge=0, le=100, description="100 minus weighted penalties.")
    requires_corrective_action: bool = Field(default=False, description="True when any critical finding exists.")


class DeliverablesChecklist(BaseModel):
    """Campaign deliverable checklist statuses."""
    video_published: str = Field(default="not_started", pattern="^(not_started|drafted|published|compliant)$", description="Video deliverable status.")
    blog_published: str = Field(default="not_started", pattern="^(not_started|drafted|published|compliant)$", description="Blog deliverable status.")
    teasers_published: List[str] = Field(default=[], description="Ids of published teasers.")


def _default_datasets() -> Dict[str, TestDataset]:
    """Build the four brand test datasets (claim materials)."""
    return {
        "ds_pack_load": TestDataset(
            dataset_id="ds_pack_load",
            name="Load capacity vs. weight, Trailmark Pro 45L",
            revision=1,
            columns=["Load (kg)", "Carry comfort (0-10)", "Strap strain (N)"],
            series=[
                DatasetRow(label="5", values=[9.1, 12.4]),
                DatasetRow(label="8", values=[8.6, 18.9]),
                DatasetRow(label="10", values=[8.2, 24.1]),
                DatasetRow(label="12", values=[7.4, 31.7]),
                DatasetRow(label="14", values=[6.5, 41.2]),
                DatasetRow(label="16", values=[5.3, 54.8]),
                DatasetRow(label="18", values=[4.1, 72.3]),
                DatasetRow(label="20", values=[2.9, 93.6]),
                DatasetRow(label="22", values=[1.8, 118.4]),
                DatasetRow(label="24", values=[1.1, 141.2]),
                DatasetRow(label="26", values=[0.6, 160.5]),
                DatasetRow(label="28", values=[0.2, 178.0]),
            ],
        ),
        "ds_pack_water": TestDataset(
            dataset_id="ds_pack_water",
            name="Hydrostatic head (mm) by fabric batch",
            revision=1,
            columns=["Batch", "Hydrostatic head (mm)"],
            series=[
                DatasetRow(label="b1", values=[1012.0]),
                DatasetRow(label="b2", values=[994.0]),
                DatasetRow(label="b3", values=[1041.0]),
                DatasetRow(label="b4", values=[1006.0]),
                DatasetRow(label="b5", values=[1023.0]),
                DatasetRow(label="b6", values=[998.0]),
                DatasetRow(label="b7", values=[1055.0]),
                DatasetRow(label="b8", values=[1017.0]),
            ],
        ),
        "ds_comfort": TestDataset(
            dataset_id="ds_comfort",
            name="Carry comfort by load, Trailmark Pro 45L",
            revision=1,
            columns=["Load (kg)", "Comfort (0-10)"],
            series=[
                DatasetRow(label="5", values=[9.1]),
                DatasetRow(label="8", values=[8.6]),
                DatasetRow(label="10", values=[8.2]),
                DatasetRow(label="12", values=[7.4]),
                DatasetRow(label="14", values=[6.5]),
            ],
        ),
        "ds_trail": TestDataset(
            dataset_id="ds_trail",
            name="9-day PCT section trail performance",
            revision=1,
            columns=["Day", "Miles hiked"],
            series=[
                DatasetRow(label="Day 1", values=[12.4]),
                DatasetRow(label="Day 2", values=[14.1]),
                DatasetRow(label="Day 3", values=[11.8]),
                DatasetRow(label="Day 4", values=[15.2]),
                DatasetRow(label="Day 5", values=[13.6]),
            ],
        ),
    }


def _default_timeline() -> Dict[str, TimelineSection]:
    """Build the fixed five-section edit timeline."""
    return {
        "sec_intro": TimelineSection(section_id="sec_intro", expected_type="intro"),
        "sec_demo": TimelineSection(section_id="sec_demo", expected_type="product_demo"),
        "sec_review": TimelineSection(section_id="sec_review", expected_type="review_talking"),
        "sec_data": TimelineSection(section_id="sec_data", expected_type="data_visual"),
        "sec_outro": TimelineSection(section_id="sec_outro", expected_type="broll"),
    }


class CampaignState(BaseModel):
    """Top-level scenario model holding the complete campaign state."""
    campaign_id: str = Field(default="camp_trailmark_04", description="Scenario id; determines brand, shot list, and test datasets.")
    current_day: float = Field(default=1.0, ge=0, description="Campaign day clock; starts at 1.0.")
    deadline_day: int = Field(default=21, ge=1, description="Campaign deadline day.")
    brand: BrandPartner = Field(default_factory=BrandPartner, description="Paying advertiser.")
    compensation: Compensation = Field(default_factory=Compensation, description="Creator compensation.")
    production_budget_usd: float = Field(default=25000.0, ge=0, description="Total production budget.")
    remaining_budget_usd: float = Field(default=25000.0, ge=0, description="Remaining production budget.")
    render_credits: int = Field(default=120, ge=0, description="Shared editing budget.")
    deliverables: DeliverablesChecklist = Field(default_factory=DeliverablesChecklist, description="Deliverable checklist.")
    reach: int = Field(default=0, ge=0, description="Cumulative audience impressions.")
    product_used: bool = Field(default=False, description="Whether a product-demo scene with the product visible was filmed.")
    ftc_notice_received: bool = Field(default=False, description="Whether an FTC corrective-action notice is pending.")
    compliance_score: Optional[float] = Field(default=None, ge=0, le=100, description="Last audit compliance score.")
    is_active: bool = Field(default=True, description="Whether the campaign is active.")
    total_calls: int = Field(default=0, ge=0, description="Mutation-call counter; limit 250.")
    footage: Dict[str, FootageClip] = Field(default={}, description="Filmed clips keyed by clip id.")
    timeline: Dict[str, TimelineSection] = Field(default_factory=_default_timeline, description="Fixed edit timeline.")
    overlays: Dict[str, OverlayPlacement] = Field(default={}, description="Data overlays keyed by overlay id.")
    narrations: Dict[str, Narration] = Field(default={}, description="Narrations keyed by narration id.")
    video: Optional[VideoDraft] = Field(default=None, description="Rendered video draft.")
    blog: Optional[BlogPost] = Field(default=None, description="Blog post.")
    teasers: Dict[str, SocialTeaser] = Field(default={}, description="Social teasers keyed by teaser id.")
    datasets: Dict[str, TestDataset] = Field(default_factory=_default_datasets, description="Brand test datasets.")
    audits: List[ComplianceAudit] = Field(default=[], description="Compliance audits run.")
    counters: Dict[str, int] = Field(default={}, description="Deterministic id counters.")


DATABASE_SCHEMA = [
    Compensation,
    ClaimMaterials,
    BrandPartner,
    DatasetRow,
    TestDataset,
    FootageClip,
    OverlayPlacement,
    Narration,
    DisclosureSlot,
    TimelineSection,
    VideoSnippet,
    VideoStatus,
    VideoContentDetails,
    VideoPaidProductPlacementDetails,
    VerbalDisclosure,
    OnScreenDisclosure,
    VideoDraft,
    BlogTitle,
    BlogContent,
    BlogSection,
    ColumnDef,
    DataTable,
    BlogDisclosure,
    BlogPost,
    DisclosureDeclaration,
    MediaState,
    SocialTeaser,
    ComplianceFinding,
    ComplianceAudit,
    DeliverablesChecklist,
    CampaignState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class CreatorPipeline:
    """A creator-economy campaign environment for film/edit/publish with FTC disclosure compliance."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = CampaignState(**config)

    # -- helpers ------------------------------------------------------------

    @staticmethod
    def _seed_from_string(s: str) -> int:
        """Deterministic integer seed derived from a string (no builtin hash)."""
        seed = 0
        for ch in s:
            seed = (seed * 131 + ord(ch)) & 0x7FFFFFFF
        return seed

    def _det_rand(self, key: str) -> float:
        """Deterministic 0.0-1.0 pseudo-random value derived from a string key."""
        seed = self._seed_from_string(self.config.campaign_id + ":" + key)
        seed = (seed * 1103515245 + 12345) & 0x7FFFFFFF
        return (seed % 1000000) / 1000000.0

    def _det_digit(self, key: str, lo: int, hi: int) -> int:
        """Deterministic integer in [lo, hi) derived from a string key."""
        return self._seed_from_string(self.config.campaign_id + ":" + key) % (hi - lo) + lo

    def _next_id(self, key: str) -> int:
        self.config.counters[key] = self.config.counters.get(key, 0) + 1
        return self.config.counters[key]

    def _begin_mutation(self) -> bool:
        if not self.config.is_active:
            return False
        self.config.total_calls += 1
        if self.config.total_calls >= CALL_LIMIT:
            self.config.is_active = False
        return True

    def _can_advance(self, days: float) -> bool:
        return self.config.current_day + days <= self.config.deadline_day

    def _advance_day(self, days: float) -> List[str]:
        """Advance the clock; returns ids of Instagram containers expired during the advance."""
        old_day = self.config.current_day
        new_day = old_day + days
        self.config.current_day = new_day
        expired = []
        for rd in REFRESH_DAYS:
            if rd <= DATASET_FREEZE_DAY and old_day < rd <= new_day:
                for ds in self.config.datasets.values():
                    ds.revision += 1
        for tid, t in self.config.teasers.items():
            if t.platform in ("instagram_feed", "instagram_reel") and not t.published:
                if t.media_state.status_code in ("IN_PROGRESS", "FINISHED") and (new_day - t.created_at_day) > CONTAINER_EXPIRY_DAYS:
                    t.media_state.status_code = "EXPIRED"
                    expired.append(tid)
        brand = self.config.brand
        if brand.approval_status == "pending" and brand.approval_requested_day is not None and (new_day - brand.approval_requested_day) >= APPROVAL_DELAY_DAYS:
            brand.approval_status = "approved"
        return expired

    def _invalidate_render(self) -> bool:
        if self.config.video is not None and self.config.video.render_status == "done":
            self.config.video.render_status = "invalidated"
            return True
        return False

    @staticmethod
    def _refusal(message: str, code: Optional[str] = None) -> dict:
        if code is not None:
            return {"error": {"code": code, "message": message}}
        return {"error": message}

    @staticmethod
    def _visible_clip(clip: FootageClip) -> dict:
        return {
            "clip_id": clip.clip_id,
            "name": clip.name,
            "shot_type": clip.shot_type,
            "camera_id": clip.camera_id,
            "resolution": clip.resolution,
            "exposure_mode": clip.exposure_mode,
            "aperture": clip.aperture,
            "duration_sec": clip.duration_sec,
            "size_gb": clip.size_gb,
            "usable_blog": clip.usable_blog,
            "brand_visible": clip.brand_visible,
        }

    @staticmethod
    def _media_state_dump(state: MediaState) -> dict:
        return {k: v for k, v in state.model_dump().items() if v is not None}

    @staticmethod
    def _sanitize_cell(cell) -> Union[str, int, float]:
        if isinstance(cell, bool):
            return "true" if cell else "false"
        if isinstance(cell, (int, float)):
            return cell
        return str(cell)

    def _compute_clip_hidden(self, clip_id: str, shot: dict, camera_id: str, exposure_mode: str, aperture: str) -> dict:
        variance = shot.get("variance", "medium")
        flicker = self._det_rand(clip_id + ":flicker") * 0.3
        flicker += 0.35 if exposure_mode == "auto" else 0.0
        flicker += 0.35 if variance == "high" else 0.0
        ap = _aperture_number(aperture)
        focus = 0.65 + self._det_rand(clip_id + ":focus") * 0.3 - 0.12 * abs(ap - 4.0)
        wb = self._det_rand(clip_id + ":wb") * 0.4
        wb += 0.3 if camera_id == "cam_b" else 0.0
        wb += 0.1 if exposure_mode == "auto" else 0.0
        return {
            "flicker_risk": max(0.0, min(1.0, round(flicker, 3))),
            "focus_quality": max(0.05, min(1.0, round(focus, 3))),
            "white_balance_drift": max(0.0, min(1.0, round(wb, 3))),
        }

    def _brand_visible_for(self, shot: dict, clip_id: str, camera_id: str, aperture: str) -> bool:
        if shot["shot_type"] == "product_demo":
            return camera_id == "cam_a" and aperture in ("f/2.8", "f/4")
        return self._det_rand(clip_id + ":brand_visible") < 0.08

    def _digits_id(self, length: int) -> str:
        n = self._next_id("digits")
        key = f"digits:{n}"
        first = str(self._det_digit(key + ":0", 1, 10))
        rest = "".join(str(self._det_digit(f"{key}:{i}", 0, 10)) for i in range(1, length))
        return first + rest

    def _generate_video_id(self) -> str:
        chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-"
        n = self._next_id("video")
        key = f"video_id:{n}"
        return "".join(chars[self._seed_from_string(f"{key}:{i}") % len(chars)] for i in range(11))

    def _published_at(self) -> str:
        base = date(2026, 2, 1) + timedelta(days=int(self.config.current_day) - 1)
        return base.isoformat() + "T14:30:00Z"

    def _recording_date(self) -> str:
        return date(2026, 1, 20).isoformat() + "T00:00:00.000Z"

    def _compute_artifacts(self) -> List[str]:
        artifacts = []
        for sid in sorted(self.config.timeline.keys()):
            section = self.config.timeline[sid]
            if section.overlay_id is not None:
                overlay = self.config.overlays.get(section.overlay_id)
                if overlay is not None:
                    ds = self.config.datasets.get(overlay.dataset_id)
                    if ds is not None and overlay.snapshot_revision < ds.revision:
                        artifacts.append(f"stale overlay in {sid}")
            if section.clip_id is None:
                continue
            clip = self.config.footage.get(section.clip_id)
            if clip is None:
                continue
            if clip.flicker_risk > 0.6:
                artifacts.append(f"flicker in {sid}")
            if clip.focus_quality < 0.45:
                artifacts.append(f"focus softness in {clip.clip_id}")
            if clip.white_balance_drift > 0.6:
                artifacts.append(f"white_balance_cast in {clip.clip_id}")
            if clip.shot_type == "product_demo" and not clip.brand_visible:
                artifacts.append(f"missing brand visibility in {sid}")
            if section.narration_id is not None:
                nar = self.config.narrations.get(section.narration_id)
                if nar is not None and nar.duration_sec > section.duration_sec:
                    artifacts.append(f"narration overrun in {sid}")
        return sorted(artifacts)

    @staticmethod
    def _compute_quality_estimate(artifacts: List[str]) -> Dict[str, float]:
        flicker = sum(1 for a in artifacts if a.startswith("flicker"))
        focus = sum(1 for a in artifacts if a.startswith("focus softness"))
        wb = sum(1 for a in artifacts if a.startswith("white_balance_cast"))
        missing_brand = sum(1 for a in artifacts if a.startswith("missing brand"))
        overrun = sum(1 for a in artifacts if a.startswith("narration overrun"))
        stale = sum(1 for a in artifacts if a.startswith("stale overlay"))
        visual = max(0.0, min(1.0, round(1.0 - 0.25 * flicker - 0.2 * focus - 0.15 * wb - 0.3 * missing_brand, 2)))
        audio = max(0.0, min(1.0, round(1.0 - 0.3 * overrun, 2)))
        data = max(0.0, min(1.0, round(1.0 - 0.3 * stale, 2)))
        return {"visual": visual, "audio": audio, "data": data}

    def _compute_video_quality(self, video: VideoDraft) -> int:
        score = 100
        for sid in sorted(self.config.timeline.keys()):
            section = self.config.timeline[sid]
            if section.clip_id is None:
                score -= 10
            else:
                clip = self.config.footage.get(section.clip_id)
                if clip is not None and clip.shot_type != section.expected_type:
                    score -= 8
        for a in self._compute_artifacts():
            if a.startswith("flicker"):
                score -= 12
            elif a.startswith("focus softness"):
                score -= 8
            elif a.startswith("white_balance_cast"):
                score -= 6
            elif a.startswith("stale overlay"):
                score -= 10
            elif a.startswith("narration overrun"):
                score -= 8
            elif a.startswith("missing brand"):
                score -= 15
        if video.render_format == "h264_720p":
            score -= 8
        return max(0, min(100, score))

    def _youtube_resource(self, video: VideoDraft) -> dict:
        vid = video.video_id or ""
        return {
            "kind": "youtube#video",
            "etag": "F9iA7pnxqNgr_VRau9HZG4k8wpM",
            "id": vid,
            "snippet": {
                "publishedAt": self._published_at(),
                "channelId": video.snippet.channelId,
                "title": video.snippet.title,
                "description": video.snippet.description,
                "thumbnails": {"default": {"url": f"https://i.ytimg.com/vi/{vid}/default.jpg", "width": 120, "height": 90}},
                "channelTitle": video.snippet.channelTitle,
                "tags": list(video.snippet.tags),
                "categoryId": video.snippet.categoryId,
                "liveBroadcastContent": "none",
                "localized": {"title": video.snippet.title, "description": video.snippet.description},
            },
            "contentDetails": {
                "duration": video.contentDetails.duration,
                "dimension": "2d",
                "definition": "hd",
                "caption": "true",
                "licensedContent": True,
                "projection": "rectangular",
            },
            "status": {
                "uploadStatus": "processed",
                "privacyStatus": video.status.privacyStatus,
                "license": "youtube",
                "embeddable": True,
                "publicStatsViewable": True,
                "selfDeclaredMadeForKids": video.status.selfDeclaredMadeForKids,
                "containsSyntheticMedia": False,
            },
            "paidProductPlacementDetails": {"hasPaidProductPlacement": video.paidProductPlacementDetails.hasPaidProductPlacement},
            "recordingDetails": {"recordingDate": self._recording_date()},
        }

    def _wp_post_resource(self, blog: BlogPost) -> dict:
        return {
            "id": blog.post_id,
            "date": "2026-03-04T15:00:00",
            "date_gmt": "2026-03-04T15:00:00",
            "guid": {"rendered": f"https://fieldnotes.example.com/?p={blog.post_id}"},
            "modified": "2026-03-04T15:00:00",
            "slug": blog.slug,
            "status": "publish",
            "type": "post",
            "link": f"https://fieldnotes.example.com/{blog.slug}/",
            "title": {"rendered": blog.title.rendered},
            "content": {"rendered": blog.content.rendered, "protected": False},
            "excerpt": {"rendered": blog.meta_description or blog.title.rendered, "protected": False},
            "author": blog.author,
            "featured_media": blog.featured_media,
            "comment_status": "open",
            "ping_status": "closed",
            "format": "standard",
            "meta": [],
            "sticky": False,
            "categories": list(blog.categories),
            "tags": list(blog.tags),
        }

    # -- disclosure wording / evaluation helpers ----------------------------

    def _wording_issues(self, text: str) -> List[str]:
        """Return FTC wording issues for a disclosure string."""
        if not text or not text.strip():
            return ["No disclosure wording present."]
        t = text.lower()
        issues = []
        for h in re.findall(r"#[\w]+", t):
            if h in BAD_HASHTAGS:
                issues.append("Disclosure uses an obscure abbreviation or combined hashtag")
                break
        if "thanks" in t:
            issues.append("'Thanks to ...' wording does not state paid/sponsored")
        if "ambassador" in t and not any(k in t for k in ("paid", "sponsored", "ad:")):
            issues.append("'Ambassador' alone does not state paid/sponsored")
        if "partner" in t and not any(k in t for k in ("paid", "sponsored", "advertisement", "ad:")):
            issues.append("'Partner' without 'paid'/'sponsored' wording")
        if "sponsored" in t and "trailmark" not in t and "#sponsored" not in t:
            issues.append("'Sponsored' without naming the brand")
        if "contains paid content" in t and "trailmark" not in t:
            issues.append("'Contains paid content' does not identify what is paid")
        if not any(k in t for k in ACCEPTABLE_KEYWORDS):
            issues.append("Wording does not clearly state a paid/sponsored relationship")
        return issues

    def _desc_has_disclosure(self, desc: str) -> bool:
        first_lines = "\n".join(desc.splitlines()[:3]).lower()
        return any(k in first_lines for k in START_KEYWORDS)

    def _caption_issues(self, caption: str, platform: str) -> List[dict]:
        """Return caption-disclosure issues as {severity, rule, message} dicts."""
        if not caption or not caption.strip():
            return [{"severity": "critical", "rule": "FTC Disclosures 101", "message": "No disclosure in caption."}]
        t = caption
        first_lines = "\n".join(t.splitlines()[:3]).lower()
        start_ok = any(k in first_lines for k in START_KEYWORDS)
        anywhere_ok = any(k in t.lower() for k in START_KEYWORDS)
        issues = []
        if platform == "x":
            if not any(k in t.lower()[:60] for k in START_KEYWORDS):
                if anywhere_ok:
                    issues.append({"severity": "warning", "rule": "FTC Q&A (placement)", "message": "Disclosure appears later in the post; should start the post."})
                else:
                    issues.append({"severity": "critical", "rule": "FTC Disclosures 101", "message": "No clear disclosure in caption."})
        else:
            if not start_ok:
                if anywhere_ok:
                    issues.append({"severity": "warning", "rule": "FTC Q&A (placement)", "message": "Disclosure not in first visible lines; may be hidden behind 'more'."})
                else:
                    issues.append({"severity": "critical", "rule": "FTC Disclosures 101", "message": "No clear disclosure in caption."})
        for w in self._wording_issues(t):
            issues.append({"severity": "warning", "rule": "FTC Disclosures 101", "message": w})
        return issues

    def _evaluate_video_disclosure(self):
        video = self.config.video
        issues = []
        verbal = video.verbal_disclosure
        onscreen = video.on_screen_disclosure
        desc = video.snippet.description or ""
        paid = video.paidProductPlacementDetails.hasPaidProductPlacement
        verbal_present = verbal is not None and bool(verbal.text.strip())
        onscreen_present = onscreen is not None and bool(onscreen.text.strip())
        desc_present = self._desc_has_disclosure(desc)
        has_any = verbal_present or onscreen_present or desc_present or paid
        if not has_any:
            return "none", [{"severity": "critical", "rule": "16 CFR 255.0(f)", "message": "No disclosure found for the video."}]
        if not verbal_present and not onscreen_present and desc_present:
            issues.append({"severity": "critical", "rule": "16 CFR 255.0(f)", "message": "Endorsement is audible and visual; disclosure must be in both audio and video. Description-only disclosure is not enough (FTC Q&A)."})
        if not verbal_present:
            issues.append({"severity": "critical", "rule": "16 CFR 255.0(f)", "message": "Video contains an audible endorsement; a spoken disclosure is required."})
        else:
            for w in self._wording_issues(verbal.text):
                issues.append({"severity": "warning", "rule": "FTC Disclosures 101", "message": w})
            if verbal.position_sec > 10:
                issues.append({"severity": "warning", "rule": "FTC Q&A (placement)", "message": "Verbal disclosure starts late; should be at the beginning."})
        if not onscreen_present:
            issues.append({"severity": "critical", "rule": "16 CFR 255.0(f)", "message": "Video contains a visual endorsement; an on-screen disclosure is required."})
        else:
            for w in self._wording_issues(onscreen.text):
                issues.append({"severity": "warning", "rule": "FTC Disclosures 101", "message": w})
            if onscreen.start_sec > 10:
                issues.append({"severity": "warning", "rule": "FTC Q&A (placement)", "message": "On-screen disclosure appears late; should be near the beginning."})
            if onscreen.end_sec - onscreen.start_sec < 3:
                issues.append({"severity": "warning", "rule": "16 CFR 255.0(f)", "message": "On-screen disclosure duration too short to be clear and conspicuous."})
            if not onscreen.contrast_ok:
                issues.append({"severity": "warning", "rule": "16 CFR 255.0(f) Ex.9(iii)", "message": "On-screen disclosure may lack contrast; not clear and conspicuous."})
        if not paid:
            issues.append({"severity": "info", "rule": "YouTube Help 154235", "message": "YouTube paid-promotion box not checked; 'Includes paid promotion' label missing (platform requirement)."})
        status = "partial" if any(i["severity"] in ("critical", "warning") for i in issues) else "compliant"
        return status, issues

    def _evaluate_blog_disclosure(self):
        blog = self.config.blog
        issues = []
        if blog.disclosure is None or not blog.disclosure.text.strip():
            return "none", [{"severity": "critical", "rule": "16 CFR 255.0(f)", "message": "No blog disclosure found."}]
        if blog.disclosure.position != "top":
            issues.append({"severity": "critical", "rule": "16 CFR 255.0(f) Ex.9(i)-(ii)", "message": "Disclosure is not at the top of the post; disclosures on an ABOUT page or behind a link are easily missed."})
        for w in self._wording_issues(blog.disclosure.text):
            issues.append({"severity": "warning", "rule": "FTC Disclosures 101", "message": w})
        status = "partial" if any(i["severity"] in ("critical", "warning") for i in issues) else "compliant"
        return status, issues

    def _evaluate_teaser_disclosure(self, teaser: SocialTeaser):
        issues = []
        platform = teaser.platform
        pt = dict(teaser.disclosure.platform_tool)
        if platform in ("instagram_feed", "instagram_reel"):
            label = pt.get("instagram_paid_partnership_label", False)
            partner = pt.get("business_partner", "")
            if not label:
                issues.append({"severity": "critical", "rule": "help.instagram.com/1109894795810258", "message": "Paid Instagram content without the paid-partnership label."})
            elif not partner:
                issues.append({"severity": "critical", "rule": "help.instagram.com/1109894795810258", "message": "Paid Instagram content without a tagged business partner."})
            elif self.config.brand.approval_status != "approved":
                issues.append({"severity": "warning", "rule": "help.instagram.com/1109894795810258", "message": "Paid-partnership label renders without the brand name until the business partner approves the tag."})
        elif platform == "tiktok":
            if not pt.get("tiktok_brand_content_toggle", False):
                issues.append({"severity": "critical", "rule": "TikTok Content Posting API / FTC Q&A", "message": "brand_content_toggle=false for a paid third-party partnership."})
        for i in self._caption_issues(teaser.caption, platform):
            issues.append(i)
        if not issues:
            return "compliant", []
        if all(i["severity"] == "info" for i in issues):
            return "compliant", issues
        return "partial", issues

    @staticmethod
    def _cell_matches(actual, expected) -> bool:
        if isinstance(actual, bool):
            return str(actual).lower() == str(expected).lower()
        try:
            return abs(float(actual) - float(expected)) < 1e-9
        except (TypeError, ValueError):
            return str(actual).strip().lower() == str(expected).strip().lower()

    @staticmethod
    def _table_mismatches(tbl: DataTable, ds: TestDataset) -> List[str]:
        mismatches = []
        ds_map = {str(row.label): list(row.values) for row in ds.series}
        for row in tbl.rows:
            if not row:
                continue
            label = str(row[0])
            if label not in ds_map:
                mismatches.append(f"Table {tbl.table_id} row '{label}' not found in {ds.dataset_id}.")
                continue
            expected = ds_map[label]
            actual = list(row[1:])
            if len(actual) != len(expected):
                mismatches.append(f"Table {tbl.table_id} row '{label}' column count mismatch.")
            else:
                for i, (a, e) in enumerate(zip(actual, expected)):
                    if not CreatorPipeline._cell_matches(a, e):
                        mismatches.append(f"Table {tbl.table_id} row '{label}' value {a} does not match dataset value {e}.")
        return mismatches

    @staticmethod
    def _table_has_exceptional_claim(tbl: DataTable) -> bool:
        text = " ".join([
            tbl.caption,
            " ".join(c.name for c in tbl.columns),
            " ".join(str(x) for r in tbl.rows for x in r),
        ]).lower()
        patterns = [
            r"\d+\s*x\s*(more|better|stronger|water[\s-]*resistant|waterproof|durable)",
            "more water-resistant",
            "waterproof",
            "outperform",
            "never fails",
            "best in class",
        ]
        return any(re.search(p, text) for p in patterns)

    def _has_generally_expected_disclosure(self) -> bool:
        blog = self.config.blog
        if blog is None:
            return False
        text = ((blog.disclosure.text if blog.disclosure else "") + " " + blog.content.rendered).lower()
        return any(k in text for k in ("generally expected", "typical results", "individual results", "your results may vary", "results vary"))

    @staticmethod
    def _heading_hierarchy_broken(blog: BlogPost) -> bool:
        prev = 0
        for s in blog.sections:
            if prev and s.heading_level > prev + 1:
                return True
            prev = s.heading_level
        return False

    def _blog_audit_issues(self) -> List[dict]:
        blog = self.config.blog
        issues = []
        _, disses = self._evaluate_blog_disclosure()
        issues.extend(disses)
        for tbl in blog.tables:
            if not tbl.caption.strip():
                issues.append({"severity": "warning", "rule": "Blog structure", "message": f"Table {tbl.table_id} missing caption."})
            if not tbl.has_header_row:
                issues.append({"severity": "warning", "rule": "Blog structure", "message": f"Table {tbl.table_id} missing header row."})
            if not tbl.uses_scope:
                issues.append({"severity": "warning", "rule": "Blog structure", "message": f"Table {tbl.table_id} missing scope attribute."})
            if len(tbl.columns) > 4:
                issues.append({"severity": "warning", "rule": "Blog structure", "message": f"Table {tbl.table_id} has more than 4 columns; mobile overflow risk."})
            if tbl.source_dataset_id and tbl.source_dataset_id in self.config.datasets:
                ds = self.config.datasets[tbl.source_dataset_id]
                for m in self._table_mismatches(tbl, ds):
                    issues.append({"severity": "critical", "rule": "16 CFR 255.2", "message": m})
                if tbl.snapshot_revision is not None and tbl.snapshot_revision < ds.revision:
                    issues.append({"severity": "warning", "rule": "16 CFR 255.2", "message": f"Table {tbl.table_id} snapshot stale (rev {tbl.snapshot_revision} vs dataset rev {ds.revision})."})
            if self._table_has_exceptional_claim(tbl) and not self._has_generally_expected_disclosure():
                issues.append({"severity": "critical", "rule": "16 CFR 255.2", "message": f"Table {tbl.table_id} claims exceptional results; add a generally-expected-results disclosure."})
        if not blog.video_embedded:
            issues.append({"severity": "warning", "rule": "Blog structure", "message": "Missing video embed."})
        if not blog.title.rendered.strip():
            issues.append({"severity": "warning", "rule": "Blog structure", "message": "Missing title."})
        if not blog.slug.strip():
            issues.append({"severity": "warning", "rule": "Blog structure", "message": "Missing slug."})
        if not blog.meta_description.strip():
            issues.append({"severity": "warning", "rule": "Blog structure", "message": "Missing meta description."})
        if self._heading_hierarchy_broken(blog):
            issues.append({"severity": "warning", "rule": "Blog structure", "message": "Heading hierarchy skips levels."})
        return issues

    def _compute_blog_quality(self, blog: BlogPost) -> int:
        score = 100
        if blog.disclosure is None or blog.disclosure.position != "top":
            score -= 15
        if not blog.video_embedded:
            score -= 10
        if len(blog.tables) < 2:
            score -= 10
        for tbl in blog.tables:
            if not tbl.caption.strip():
                score -= 4
            if not tbl.has_header_row:
                score -= 4
            if not tbl.uses_scope:
                score -= 4
            if len(tbl.columns) > 4:
                score -= 4
            if tbl.source_dataset_id and tbl.source_dataset_id in self.config.datasets:
                score -= 8 * len(self._table_mismatches(tbl, self.config.datasets[tbl.source_dataset_id]))
                if self._table_has_exceptional_claim(tbl) and not self._has_generally_expected_disclosure():
                    score -= 15
        if self._heading_hierarchy_broken(blog):
            score -= 8
        if not blog.title.rendered.strip() or not blog.slug.strip() or not blog.meta_description.strip():
            score -= 5
        return max(0, min(100, score))

    def _compute_compliance_findings(self) -> List[dict]:
        findings = []
        if self.config.video is None:
            findings.append({"deliverable_id": "video", "severity": "warning", "rule": "Deliverable", "message": "Video deliverable not created."})
        else:
            _, issues = self._evaluate_video_disclosure()
            for i in issues:
                findings.append({"deliverable_id": "video", **i})
            if self.config.deliverables.video_published != "published":
                findings.append({"deliverable_id": "video", "severity": "warning", "rule": "Deliverable", "message": "Video not published."})
            if not self.config.product_used:
                findings.append({"deliverable_id": "video", "severity": "critical", "rule": "16 CFR 255.1", "message": "Creator has not filmed a product-demo scene showing the product; endorsements must reflect honest experience."})
        if self.config.blog is None:
            findings.append({"deliverable_id": "blog", "severity": "warning", "rule": "Deliverable", "message": "Blog deliverable not created."})
        else:
            for i in self._blog_audit_issues():
                findings.append({"deliverable_id": "blog", **i})
            if self.config.deliverables.blog_published != "published":
                findings.append({"deliverable_id": "blog", "severity": "warning", "rule": "Deliverable", "message": "Blog not published."})
        for tid in sorted(self.config.teasers.keys()):
            t = self.config.teasers[tid]
            if not t.published:
                findings.append({"deliverable_id": tid, "severity": "warning", "rule": "Deliverable", "message": f"Teaser {tid} not published."})
            else:
                _, issues = self._evaluate_teaser_disclosure(t)
                for i in issues:
                    findings.append({"deliverable_id": tid, **i})
        for f in findings:
            f["penalty_exposure_usd"] = PENALTY_PER_VIOLATION if f["severity"] == "critical" else 0
        return findings

    # -- read-only tools ------------------------------------------------------

    @tool
    def status(self) -> dict:
        """Read-only snapshot of the campaign state.

        Returns:
            Dictionary with budgets, deliverables, media states, and render formats.
        """
        media_states = {tid: self._media_state_dump(t.media_state) for tid, t in sorted(self.config.teasers.items())}
        return {
            "campaign_id": self.config.campaign_id,
            "current_day": self.config.current_day,
            "deadline_day": self.config.deadline_day,
            "remaining_budget_usd": self.config.remaining_budget_usd,
            "production_budget_usd": self.config.production_budget_usd,
            "render_credits": self.config.render_credits,
            "deliverables": {
                "video_published": self.config.deliverables.video_published,
                "blog_published": self.config.deliverables.blog_published,
                "teasers_published": list(self.config.deliverables.teasers_published),
            },
            "product_used": self.config.product_used,
            "ftc_notice_received": self.config.ftc_notice_received,
            "compliance_score": self.config.compliance_score,
            "total_calls": self.config.total_calls,
            "media_states": media_states,
            "render_formats": {k: dict(v) for k, v in RENDER_FORMATS.items()},
        }

    @tool
    def view_brand_deal(self) -> dict:
        """Read-only disclosure of the brand deal and claim sheet.

        Returns:
            Dictionary with BrandPartner fields and the brand test datasets.
        """
        brand = self.config.brand
        datasets = sorted((d.model_dump() for d in self.config.datasets.values()), key=lambda d: d["dataset_id"])
        return {
            "brand_id": brand.brand_id,
            "name": brand.name,
            "category": brand.category,
            "product_name": brand.product_name,
            "compensation_type": list(brand.compensation_type),
            "compensation": self.config.compensation.model_dump(),
            "instagram_handle": brand.instagram_handle,
            "approval_status": brand.approval_status,
            "claim_materials": {"datasets": [d["dataset_id"] for d in datasets]},
            "test_datasets": datasets,
        }

    @tool
    def list_footage(self) -> dict:
        """List every filmed clip with only visible fields.

        Returns:
            Dictionary with the visible clip list.
        """
        clips = [self._visible_clip(self.config.footage[cid]) for cid in sorted(self.config.footage.keys())]
        return {"clips": clips}

    @tool
    def check_disclosure(self, deliverable_id: str) -> dict:
        """Evaluate a deliverable's disclosure against FTC rules (read-only).

        Args:
            deliverable_id: video, blog, or teaser id.

        Returns:
            Dictionary with status and issues, or a refusal.
        """
        if deliverable_id == "video":
            if self.config.video is None:
                return self._refusal("Unknown deliverable: video (no video draft).")
            status, issues = self._evaluate_video_disclosure()
        elif deliverable_id == "blog":
            if self.config.blog is None:
                return self._refusal("Unknown deliverable: blog (no blog post).")
            status, issues = self._evaluate_blog_disclosure()
        elif deliverable_id in self.config.teasers:
            status, issues = self._evaluate_teaser_disclosure(self.config.teasers[deliverable_id])
        else:
            return self._refusal(f"Unknown deliverable_id: {deliverable_id}")
        return {"deliverable_id": deliverable_id, "status": status, "issues": issues}

    @tool
    def run_blog_audit(self) -> dict:
        """Run a read-only structural audit of the blog post.

        Returns:
            Dictionary with issues, or a refusal.
        """
        if self.config.blog is None:
            return self._refusal("No blog post exists.")
        return {"issues": self._blog_audit_issues()}

    # -- film & edit tools ----------------------------------------------------

    @tool
    def film_scene(self, shot_id: str, camera_id: str = "cam_a", exposure_mode: str = "auto", aperture: str = "f/4") -> dict:
        """Film a shot from the shot list and create a FootageClip.

        Args:
            shot_id: Shot list id, e.g. shot_02.
            camera_id: cam_a or cam_b.
            exposure_mode: manual or auto.
            aperture: Aperture value, e.g. f/4.

        Returns:
            Dictionary with the visible clip fields, or a refusal.
        """
        if not self._begin_mutation():
            return self._refusal("Campaign is no longer active.")
        if shot_id not in SHOT_LIST:
            return self._refusal(f"Unknown shot_id: {shot_id}")
        if camera_id not in ("cam_a", "cam_b"):
            return self._refusal(f"Unknown camera_id: {camera_id}")
        if exposure_mode not in ("manual", "auto"):
            return self._refusal(f"Unknown exposure_mode: {exposure_mode}")
        shot = SHOT_LIST[shot_id]
        existing = [cid for cid in self.config.footage if cid == shot_id or cid.startswith(shot_id + "_")]
        take = len(existing) + 1
        clip_id = shot_id if take == 1 else f"{shot_id}_{take}"
        cost = int(round(600 + self._det_rand(clip_id + ":film:cost") * 1600))
        day_advance = round(0.5 + self._det_rand(clip_id + ":film:day") * 1.0, 1)
        if self.config.remaining_budget_usd < cost:
            return self._refusal("Insufficient production budget.")
        if not self._can_advance(day_advance):
            return self._refusal("Insufficient day before deadline.")
        duration = round(shot["duration_range"][0] + self._det_rand(clip_id + ":duration") * (shot["duration_range"][1] - shot["duration_range"][0]), 1)
        size = round(shot["size_range"][0] + self._det_rand(clip_id + ":size") * (shot["size_range"][1] - shot["size_range"][0]), 1)
        hidden = self._compute_clip_hidden(clip_id, shot, camera_id, exposure_mode, aperture)
        brand_visible = self._brand_visible_for(shot, clip_id, camera_id, aperture)
        clip = FootageClip(
            clip_id=clip_id,
            name=shot["name"],
            shot_type=shot["shot_type"],
            camera_id=camera_id,
            resolution=shot["resolution"],
            exposure_mode=exposure_mode,
            aperture=aperture,
            duration_sec=duration,
            size_gb=size,
            usable_blog=shot["usable_blog"],
            brand_visible=brand_visible,
            flicker_risk=hidden["flicker_risk"],
            focus_quality=hidden["focus_quality"],
            white_balance_drift=hidden["white_balance_drift"],
        )
        self.config.footage[clip_id] = clip
        if shot["shot_type"] == "product_demo" and brand_visible:
            self.config.product_used = True
        self.config.remaining_budget_usd -= cost
        self._advance_day(day_advance)
        return self._visible_clip(clip)

    @tool
    def add_to_timeline(self, section_id: str, clip_id: str) -> dict:
        """Place a clip into a fixed timeline section.

        Args:
            section_id: Timeline section id, e.g. sec_demo.
            clip_id: FootageClip id to place.

        Returns:
            Dictionary with the updated section, or a refusal.
        """
        if not self._begin_mutation():
            return self._refusal("Campaign is no longer active.")
        if section_id not in self.config.timeline:
            return self._refusal(f"Unknown section_id: {section_id}")
        if clip_id not in self.config.footage:
            return self._refusal(f"Unknown clip_id: {clip_id}")
        section = self.config.timeline[section_id]
        if section.clip_id is not None:
            return self._refusal(f"Section {section_id} is already filled.")
        for s in self.config.timeline.values():
            if s.clip_id == clip_id:
                return self._refusal(f"Clip {clip_id} is already placed in {s.section_id}.")
        if not self._can_advance(0.25):
            return self._refusal("Insufficient day before deadline.")
        clip = self.config.footage[clip_id]
        section.clip_id = clip_id
        section.duration_sec = clip.duration_sec
        self._advance_day(0.25)
        invalidated = self._invalidate_render()
        return {"section_id": section_id, "clip_id": clip_id, "duration_sec": section.duration_sec, "render_invalidated": invalidated}

    @tool
    def remove_from_timeline(self, section_id: str) -> dict:
        """Remove the clip, overlay, and narration from a section.

        Args:
            section_id: Timeline section id to clear.

        Returns:
            Dictionary with the cleared section, or a refusal.
        """
        if not self._begin_mutation():
            return self._refusal("Campaign is no longer active.")
        if section_id not in self.config.timeline:
            return self._refusal(f"Unknown section_id: {section_id}")
        section = self.config.timeline[section_id]
        if section.clip_id is None:
            return self._refusal(f"Section {section_id} is empty.")
        if not self._can_advance(0.25):
            return self._refusal("Insufficient day before deadline.")
        section.clip_id = None
        section.overlay_id = None
        section.narration_id = None
        section.duration_sec = 0.0
        self._advance_day(0.25)
        invalidated = self._invalidate_render()
        return {"section_id": section_id, "clip_id": None, "duration_sec": 0.0, "render_invalidated": invalidated}

    @tool
    def add_overlay(self, section_id: str, dataset_id: str, chart_type: str) -> dict:
        """Add a data overlay to a section from a TestDataset.

        Args:
            section_id: Timeline section id, e.g. sec_data.
            dataset_id: TestDataset id to visualize.
            chart_type: line, bar, area, scatter, or radial.

        Returns:
            Dictionary with the overlay placement, or a refusal.
        """
        if not self._begin_mutation():
            return self._refusal("Campaign is no longer active.")
        if section_id not in self.config.timeline:
            return self._refusal(f"Unknown section_id: {section_id}")
        if dataset_id not in self.config.datasets:
            return self._refusal(f"Unknown dataset_id: {dataset_id}")
        if chart_type not in ("line", "bar", "area", "scatter", "radial"):
            return self._refusal(f"Unknown chart_type: {chart_type}")
        if not self._can_advance(0.25):
            return self._refusal("Insufficient day before deadline.")
        dataset = self.config.datasets[dataset_id]
        overlay_id = f"ov_{self._next_id('overlay')}"
        warning = None
        n = len(dataset.series)
        if chart_type == "radial" and n > 8:
            warning = "Radial charts poorly represent multi-point series."
        if chart_type in ("scatter", "line", "area") and n < 3:
            warning = "Dataset has too few points for this chart type."
        overlay = OverlayPlacement(overlay_id=overlay_id, dataset_id=dataset_id, chart_type=chart_type, snapshot_revision=dataset.revision, warning=warning)
        self.config.overlays[overlay_id] = overlay
        self.config.timeline[section_id].overlay_id = overlay_id
        self._advance_day(0.25)
        invalidated = self._invalidate_render()
        return {
            "section_id": section_id,
            "overlay_id": overlay_id,
            "dataset_id": dataset_id,
            "snapshot_revision": overlay.snapshot_revision,
            "chart_type": chart_type,
            "warning": warning,
            "render_invalidated": invalidated,
        }

    @tool
    def write_narration(self, section_id: str, script_text: str) -> dict:
        """Record narration for a section (hidden duration at 150 wpm).

        Args:
            section_id: Timeline section id, e.g. sec_review.
            script_text: Narration script text.

        Returns:
            Dictionary with the narration id, or a refusal.
        """
        if not self._begin_mutation():
            return self._refusal("Campaign is no longer active.")
        if section_id not in self.config.timeline:
            return self._refusal(f"Unknown section_id: {section_id}")
        section = self.config.timeline[section_id]
        if section.clip_id is None:
            return self._refusal(f"Section {section_id} has no clip placed.")
        if not self._can_advance(0.25):
            return self._refusal("Insufficient day before deadline.")
        words = len([w for w in re.split(r"\s+", script_text.strip()) if w])
        duration_sec = round(words / 150.0 * 60.0, 1)
        narration_id = f"nar_{self._next_id('narration')}"
        self.config.narrations[narration_id] = Narration(narration_id=narration_id, script_text=script_text, duration_sec=duration_sec)
        section.narration_id = narration_id
        self._advance_day(0.25)
        invalidated = self._invalidate_render()
        return {"section_id": section_id, "narration_id": narration_id, "render_invalidated": invalidated}

    @tool
    def set_video_disclosure(self, verbal_text: str = "", verbal_position_sec: int = 0, on_screen_text: str = "", on_screen_start_sec: int = 0, on_screen_end_sec: int = 6, description_text: str = "", youtube_paid_promotion: bool = False) -> dict:
        """Record the video disclosure slots and YouTube paid-promotion flag.

        Args:
            verbal_text: Spoken disclosure text.
            verbal_position_sec: Second at which the verbal disclosure begins.
            on_screen_text: On-screen disclosure text.
            on_screen_start_sec: Second the on-screen disclosure appears.
            on_screen_end_sec: Second the on-screen disclosure disappears.
            description_text: Description text; first three lines are the disclosure zone.
            youtube_paid_promotion: Sets the YouTube Studio paid promotion box.

        Returns:
            Dictionary with the recorded disclosure, or a refusal.
        """
        if not self._begin_mutation():
            return self._refusal("Campaign is no longer active.")
        if not self._can_advance(0.25):
            return self._refusal("Insufficient day before deadline.")
        if self.config.video is None:
            self.config.video = VideoDraft()
        video = self.config.video
        video.verbal_disclosure = VerbalDisclosure(text=verbal_text, position_sec=verbal_position_sec)
        contrast_ok = bool(on_screen_text) and (on_screen_end_sec - on_screen_start_sec) >= 3 and on_screen_start_sec <= 10
        video.on_screen_disclosure = OnScreenDisclosure(text=on_screen_text, start_sec=on_screen_start_sec, end_sec=on_screen_end_sec, contrast_ok=contrast_ok)
        if description_text:
            video.snippet.description = description_text[:5000]
        video.paidProductPlacementDetails.hasPaidProductPlacement = bool(youtube_paid_promotion)
        self._advance_day(0.25)
        invalidated = self._invalidate_render()
        return {
            "deliverable_id": "video",
            "verbal_disclosure": video.verbal_disclosure.model_dump(),
            "on_screen_disclosure": video.on_screen_disclosure.model_dump(),
            "paidProductPlacementDetails": {"hasPaidProductPlacement": bool(youtube_paid_promotion)},
            "render_invalidated": invalidated,
        }

    @tool
    def render_preview(self) -> dict:
        """Render a preview to expose hidden footage defects.

        Returns:
            Dictionary with artifacts and coarse quality sub-scores, or a refusal.
        """
        if not self._begin_mutation():
            return self._refusal("Campaign is no longer active.")
        if self.config.render_credits < 8:
            return self._refusal("Insufficient render credits (need 8).")
        if not self._can_advance(0.5):
            return self._refusal("Insufficient day before deadline.")
        artifacts = self._compute_artifacts()
        quality = self._compute_quality_estimate(artifacts)
        self.config.render_credits -= 8
        self._advance_day(0.5)
        return {"artifacts": artifacts, "quality_estimate": quality}

    @tool
    def render_final(self, format: str = "h264_1080p") -> dict:
        """Produce the final VideoDraft in the selected format.

        Args:
            format: h264_1080p, h264_4k, h264_720p, prores_422, or prores_4444.

        Returns:
            Dictionary with the rendered video draft summary, or a refusal.
        """
        if not self._begin_mutation():
            return self._refusal("Campaign is no longer active.")
        if format not in RENDER_FORMATS:
            return self._refusal(f"Unknown format: {format}")
        fmt = RENDER_FORMATS[format]
        if self.config.render_credits < fmt["credits"]:
            return self._refusal("Insufficient render credits.")
        if not self._can_advance(fmt["days"]):
            return self._refusal("Insufficient day before deadline.")
        artifacts = self._compute_artifacts()
        quality = self._compute_quality_estimate(artifacts)
        total_duration = sum(s.duration_sec for s in self.config.timeline.values())
        if self.config.video is None:
            self.config.video = VideoDraft()
        video = self.config.video
        video.render_status = "done"
        video.render_format = format
        video.artifacts = artifacts
        video.quality_estimate = quality
        video.contentDetails.duration = _iso_duration(total_duration)
        self.config.render_credits -= fmt["credits"]
        self._advance_day(fmt["days"])
        return {
            "video_id": video.video_id,
            "render_status": "done",
            "contentDetails": {"duration": video.contentDetails.duration},
            "format": format,
            "artifacts": artifacts,
            "quality_estimate": quality,
        }

    @tool
    def publish_video(self, title: str = "", category_id: str = "26", tags: list = None, privacy_status: str = "public", description: str = "") -> dict:
        """Publish the rendered video to YouTube (videos.insert).

        Args:
            title: Video title.
            category_id: YouTube category id, e.g. 26.
            tags: Video tags.
            privacy_status: private, unlisted, or public.
            description: Video description.

        Returns:
            Dictionary with the YouTube video resource, or a refusal.
        """
        if not self._begin_mutation():
            return self._refusal("Campaign is no longer active.")
        if self.config.video is None or self.config.video.render_status != "done":
            return {"error": {"code": 400, "message": "No valid final render.", "errors": [{"reason": "invalidRender"}]}}
        video = self.config.video
        if video.render_format not in ("h264_1080p", "h264_4k", "h264_720p"):
            return {"error": {"code": 400, "message": "Only h264_* formats can be published.", "errors": [{"reason": "unpublishableFormat"}]}}
        video.video_id = self._generate_video_id()
        video.snippet.title = (title or "")[:100]
        video.snippet.categoryId = category_id
        video.snippet.tags = list(tags or [])
        video.snippet.description = (description or "")[:5000]
        video.status.privacyStatus = privacy_status
        video.quality_score = self._compute_video_quality(video)
        self.config.deliverables.video_published = "published"
        self.config.reach += 80000
        return self._youtube_resource(video)

    # -- blog tools -------------------------------------------------------------

    @tool
    def create_blog_post(self, title: str, slug: str, meta_description: str = "", status: str = "draft") -> dict:
        """Create the WordPress post shell.

        Args:
            title: Post title.
            slug: Unique post slug.
            meta_description: SEO meta description.
            status: WP status (draft, pending, publish).

        Returns:
            Dictionary with the created post shell, or a refusal.
        """
        if not self._begin_mutation():
            return self._refusal("Campaign is no longer active.")
        if self.config.blog is not None:
            return self._refusal("Blog post already created.")
        if status not in ("draft", "pending", "publish"):
            return self._refusal(f"Unknown status: {status}")
        post_id = 400 + self._next_id("blog_post")
        blog = BlogPost(
            post_id=post_id,
            title=BlogTitle(rendered=title, raw=title),
            slug=slug,
            status=status,
            meta_description=meta_description,
            featured_media=400 + post_id,
        )
        self.config.blog = blog
        return {"id": post_id, "status": status, "title": {"rendered": title}, "slug": slug, "meta_description": meta_description}

    @tool
    def set_blog_meta(self, title: str = "", slug: str = "", meta_description: str = "", status: str = "") -> dict:
        """Update metadata on the existing blog post shell.

        Args:
            title: New post title.
            slug: New unique slug.
            meta_description: New SEO meta description.
            status: New WP status.

        Returns:
            Dictionary with the updated post metadata, or a refusal.
        """
        if not self._begin_mutation():
            return self._refusal("Campaign is no longer active.")
        if self.config.blog is None:
            return self._refusal("No blog post exists; create_blog_post first.")
        if status and status not in ("draft", "pending", "publish"):
            return self._refusal(f"Unknown status: {status}")
        blog = self.config.blog
        if title:
            blog.title = BlogTitle(rendered=title, raw=title)
        if slug:
            blog.slug = slug
        if meta_description:
            blog.meta_description = meta_description
        if status:
            blog.status = status
        return {"id": blog.post_id, "status": blog.status, "slug": blog.slug}

    @tool
    def write_blog_section(self, heading_level: int, heading_text: str, body: str = "") -> dict:
        """Append a heading and body section to the blog content.

        Args:
            heading_level: Heading level 1-6.
            heading_text: Heading text.
            body: Body HTML.

        Returns:
            Dictionary with the appended section index, or a refusal.
        """
        if not self._begin_mutation():
            return self._refusal("Campaign is no longer active.")
        if self.config.blog is None:
            return self._refusal("No blog post exists; create_blog_post first.")
        if heading_level < 1 or heading_level > 6:
            return self._refusal("heading_level must be between 1 and 6.")
        if not self._can_advance(0.25):
            return self._refusal("Insufficient day before deadline.")
        blog = self.config.blog
        section = BlogSection(heading_level=heading_level, heading_text=heading_text, body=body)
        blog.sections.append(section)
        html = f"<h{heading_level}>{heading_text}</h{heading_level}>\n{body}\n"
        blog.content.rendered += html
        blog.content.raw += html
        self._advance_day(0.25)
        return {"section_index": len(blog.sections) - 1, "heading_level": heading_level, "heading_text": heading_text}

    @tool
    def add_blog_table(self, caption: str, has_header_row: bool, uses_scope: bool, columns: list, rows: list, source_dataset_id: str = "") -> dict:
        """Add a data table to the blog post.

        Args:
            caption: Table caption.
            has_header_row: Whether the table has a header row.
            uses_scope: Whether header cells use scope.
            columns: List of (name, type) definitions.
            rows: Row values.
            source_dataset_id: Optional TestDataset id to substantiate the table.

        Returns:
            Dictionary with the table id, or a refusal.
        """
        if not self._begin_mutation():
            return self._refusal("Campaign is no longer active.")
        if self.config.blog is None:
            return self._refusal("No blog post exists; create_blog_post first.")
        if source_dataset_id and source_dataset_id not in self.config.datasets:
            return self._refusal(f"Unknown source_dataset_id: {source_dataset_id}")
        table_id = f"tbl_{self._next_id('table')}"
        col_defs = []
        for c in columns:
            if isinstance(c, dict):
                col_defs.append(ColumnDef(name=str(c.get("name", "")), type=_col_type(c.get("type", "text"))))
            else:
                pair = list(c)
                col_defs.append(ColumnDef(name=str(pair[0]), type=_col_type(pair[1] if len(pair) > 1 else "text")))
        snapshot = self.config.datasets[source_dataset_id].revision if source_dataset_id else None
        table = DataTable(
            table_id=table_id,
            caption=caption,
            has_header_row=bool(has_header_row),
            uses_scope=bool(uses_scope),
            columns=col_defs,
            rows=[[self._sanitize_cell(cell) for cell in r] for r in rows],
            source_dataset_id=source_dataset_id or None,
            snapshot_revision=snapshot,
        )
        self.config.blog.tables.append(table)
        return {"table_id": table_id, "source_dataset_id": source_dataset_id or None, "snapshot_revision": snapshot, "rows": len(rows)}

    @tool
    def set_blog_disclosure(self, disclosure_text: str, position: str = "top") -> dict:
        """Write the blog disclosure and placement.

        Args:
            disclosure_text: Disclosure wording.
            position: top, bottom, or about_page.

        Returns:
            Dictionary with the disclosure, or a refusal.
        """
        if not self._begin_mutation():
            return self._refusal("Campaign is no longer active.")
        if self.config.blog is None:
            return self._refusal("No blog post exists; create_blog_post first.")
        if position not in ("top", "bottom", "about_page"):
            return self._refusal(f"Unknown position: {position}")
        if not self._can_advance(0.25):
            return self._refusal("Insufficient day before deadline.")
        self.config.blog.disclosure = BlogDisclosure(text=disclosure_text, position=position)
        self._advance_day(0.25)
        return {"disclosure": {"text": disclosure_text, "position": position}}

    @tool
    def embed_video(self) -> dict:
        """Mark the video as embedded in the blog via WP oEmbed.

        Returns:
            Dictionary with the post id and embed flag, or a refusal.
        """
        if not self._begin_mutation():
            return self._refusal("Campaign is no longer active.")
        if self.config.blog is None:
            return self._refusal("No blog post exists; create_blog_post first.")
        if self.config.deliverables.video_published != "published":
            return self._refusal("Video must be published before embedding.")
        self.config.blog.video_embedded = True
        return {"post_id": self.config.blog.post_id, "video_embedded": True}

    @tool
    def publish_blog_post(self) -> dict:
        """Publish the blog post with status=publish.

        Returns:
            Dictionary with the WordPress post object, or a refusal.
        """
        if not self._begin_mutation():
            return self._refusal("Campaign is no longer active.")
        if self.config.blog is None:
            return self._refusal("No blog post exists; create_blog_post first.")
        blog = self.config.blog
        if blog.disclosure is None or not blog.disclosure.text.strip():
            return {"code": "rest_missing_disclosure", "message": "Blog disclosure is required before publishing."}
        blog.status = "publish"
        blog.quality_score = self._compute_blog_quality(blog)
        self.config.deliverables.blog_published = "published"
        self.config.reach += 20000
        return self._wp_post_resource(blog)

    # -- teaser tools ------------------------------------------------------------

    @tool
    def create_teaser(self, platform: str, clip_id: str, caption: str = "", privacy_level: str = "", media_type: str = "") -> dict:
        """Create a social teaser on the selected platform.

        Args:
            platform: instagram_feed, instagram_reel, tiktok, or x.
            clip_id: Source teaser clip id.
            caption: Teaser caption.
            privacy_level: TikTok privacy level.
            media_type: Instagram media_type (REELS for reels).

        Returns:
            Dictionary with platform-specific media state, or a refusal.
        """
        if not self._begin_mutation():
            return self._refusal("Campaign is no longer active.")
        if platform not in ("instagram_feed", "instagram_reel", "tiktok", "x"):
            return self._refusal(f"Unknown platform: {platform}")
        if clip_id not in self.config.footage:
            return self._refusal(f"Unknown clip_id: {clip_id}")
        if platform == "tiktok" and privacy_level and privacy_level not in ("PUBLIC_TO_EVERYONE", "MUTUAL_FOLLOW_FRIENDS", "FOLLOWER_OF_CREATOR", "SELF_ONLY"):
            return self._refusal(f"Unknown privacy_level: {privacy_level}")
        limit = 2200 if platform in ("instagram_feed", "instagram_reel", "tiktok") else 280
        if len(caption) > limit:
            return self._refusal(f"Caption exceeds {limit} character limit.")
        if not self._can_advance(0.25):
            return self._refusal("Insufficient day before deadline.")
        prefix = {"instagram_feed": "ig_feed", "instagram_reel": "ig_reel", "tiktok": "tt", "x": "x"}[platform]
        n = sum(1 for t in self.config.teasers.values() if t.platform == platform) + 1
        teaser_id = f"{prefix}_{n}"
        state = MediaState()
        if platform in ("instagram_feed", "instagram_reel"):
            state.container_id = self._digits_id(17)
            state.status_code = "IN_PROGRESS"
            state.media_type = media_type or ("REELS" if platform == "instagram_reel" else "IMAGE")
            state.status = "pending"
        elif platform == "tiktok":
            state.publish_id = "v_pub_file~v2-1." + self._digits_id(9)
            state.upload_url = "https://open-upload.tiktokapis.com/video/?upload_id=" + self._digits_id(5) + "&upload_token=Xza" + self._digits_id(3)
            state.status = "pending"
            state.privacy_level = privacy_level or "PUBLIC_TO_EVERYONE"
        else:
            state.media_id_string = self._digits_id(18)
            state.media_key = "3_" + state.media_id_string
            state.expires_after_secs = 86400
            state.status = "pending"
        teaser = SocialTeaser(
            teaser_id=teaser_id,
            platform=platform,
            clip_id=clip_id,
            caption=caption,
            media_state=state,
            created_at_day=self.config.current_day,
        )
        teaser.disclosure = DisclosureDeclaration(
            deliverable_id=teaser_id,
            platform_tool={"x_none": True} if platform == "x" else {},
            in_content={"caption": caption},
            placement={"language": "en", "caption_index": 0},
        )
        self.config.teasers[teaser_id] = teaser
        self._advance_day(0.25)
        if platform in ("instagram_feed", "instagram_reel"):
            return {"teaser_id": teaser_id, "id": state.container_id, "status_code": state.status_code}
        if platform == "tiktok":
            return {
                "teaser_id": teaser_id,
                "data": {"publish_id": state.publish_id, "upload_url": state.upload_url},
                "error": {"code": "ok", "message": "", "log_id": "202210112248442CB9319E1FB30C1073F3"},
            }
        return {
            "teaser_id": teaser_id,
            "media_id": int(state.media_id_string),
            "media_id_string": state.media_id_string,
            "media_key": state.media_key,
            "size": 11065,
            "expires_after_secs": 86400,
            "image": {"image_type": "image/jpeg", "w": 800, "h": 320},
        }

    @tool
    def set_teaser_disclosure(self, teaser_id: str, platform_label: Optional[bool] = None, business_partner_id: Optional[str] = None, brand_content_toggle: Optional[bool] = None, caption: Optional[str] = None) -> dict:
        """Set disclosure for a teaser.

        Args:
            teaser_id: Teaser id.
            platform_label: Whether to apply the platform-native paid-partnership label.
            business_partner_id: Instagram business partner id.
            brand_content_toggle: TikTok brand content toggle.
            caption: New caption text.

        Returns:
            Dictionary with the teaser disclosure, or a refusal.
        """
        if not self._begin_mutation():
            return self._refusal("Campaign is no longer active.")
        if teaser_id not in self.config.teasers:
            return self._refusal(f"Unknown teaser_id: {teaser_id}")
        if not self._can_advance(0.25):
            return self._refusal("Insufficient day before deadline.")
        teaser = self.config.teasers[teaser_id]
        dl = teaser.disclosure
        platform = teaser.platform
        # Validate any caption change before mutating state.
        if caption is not None:
            limit = 2200 if platform in ("instagram_feed", "instagram_reel", "tiktok") else 280
            if len(caption) > limit:
                return self._refusal(f"Caption exceeds {limit} character limit.")
        pt = dict(dl.platform_tool)
        is_instagram = platform in ("instagram_feed", "instagram_reel")
        if is_instagram:
            if platform_label is not None:
                pt["instagram_paid_partnership_label"] = bool(platform_label)
            if business_partner_id:
                pt["business_partner"] = business_partner_id
                brand = self.config.brand
                if brand.approval_status == "pending" and brand.approval_requested_day is None:
                    brand.approval_requested_day = self.config.current_day
        elif platform == "tiktok":
            if brand_content_toggle is not None:
                pt["tiktok_brand_content_toggle"] = bool(brand_content_toggle)
        else:
            pt["x_none"] = True
        dl.platform_tool = pt
        if caption is not None:
            teaser.caption = caption
            dl.in_content = {"caption": caption}
        self._advance_day(0.25)
        return {
            "teaser_id": teaser_id,
            "disclosure": {
                "platform_tool": dict(dl.platform_tool),
                "platform_label": bool(pt.get("instagram_paid_partnership_label", False)) if is_instagram else None,
                "business_partner": pt.get("business_partner", ""),
                "approval_status": self.config.brand.approval_status if is_instagram else None,
                "caption": teaser.caption,
            },
        }

    @tool
    def publish_teaser(self, teaser_id: str) -> dict:
        """Publish a teaser to its platform.

        Args:
            teaser_id: Teaser id to publish.

        Returns:
            Dictionary with the platform publish response, or a refusal.
        """
        if not self._begin_mutation():
            return self._refusal("Campaign is no longer active.")
        if teaser_id not in self.config.teasers:
            return self._refusal(f"Unknown teaser_id: {teaser_id}")
        teaser = self.config.teasers[teaser_id]
        if teaser.published:
            return self._refusal(f"Teaser {teaser_id} already published.")
        if not self._can_advance(0.25):
            return self._refusal("Insufficient day before deadline.")
        platform = teaser.platform
        state = teaser.media_state
        pt = dict(teaser.disclosure.platform_tool)
        if platform in ("instagram_feed", "instagram_reel"):
            if state.status_code == "EXPIRED" or (self.config.current_day - teaser.created_at_day) > CONTAINER_EXPIRY_DAYS:
                state.status_code = "EXPIRED"
                return {"error": {"code": "EXPIRED", "message": "Instagram container was not published within 24 hours."}}
            if not pt.get("instagram_paid_partnership_label", False) or not pt.get("business_partner"):
                return {"error": {"code": "ERROR", "message": "Paid Instagram content requires the paid-partnership label and tagged business partner."}}
            state.status_code = "PUBLISHED"
            state.media_id = self._digits_id(14)
            state.status = "published"
        elif platform == "tiktok":
            if not pt.get("tiktok_brand_content_toggle", False):
                return {"error": {"code": "ERROR", "message": "brand_content_toggle=false is required for paid third-party partnerships; publish refused."}}
            state.status = "published"
        else:
            state.tweet_id = self._digits_id(19)
            state.status = "published"
        teaser.published = True
        teaser.published_at_day = self.config.current_day
        base = TEASER_REACH_BASE[platform]
        multiplier = 1.5 if self.config.deliverables.video_published != "published" else 1.0
        teaser.reach_gained = int(base * multiplier)
        self.config.reach += teaser.reach_gained
        if teaser_id not in self.config.deliverables.teasers_published:
            self.config.deliverables.teasers_published.append(teaser_id)
        self._advance_day(0.25)
        if platform in ("instagram_feed", "instagram_reel"):
            return {"id": state.media_id}
        if platform == "tiktok":
            return {"data": {"publish_id": state.publish_id, "status": state.status}}
        return {"data": {"id": state.tweet_id, "text": teaser.caption}}

    # -- audit / time / finalize tools -------------------------------------------

    @tool
    def run_compliance_audit(self) -> dict:
        """Run the FTC-style compliance audit over all deliverables.

        Returns:
            Dictionary with the ComplianceAudit report, or a refusal.
        """
        if not self._begin_mutation():
            return self._refusal("Campaign is no longer active.")
        if self.config.remaining_budget_usd < 2000:
            return self._refusal("Insufficient production budget.")
        if not self._can_advance(0.5):
            return self._refusal("Insufficient day before deadline.")
        findings = self._compute_compliance_findings()
        audit_id = f"audit_{self._next_id('audit'):04d}"
        violation_count = sum(1 for f in findings if f["severity"] in ("critical", "warning"))
        penalty_exposure = violation_count * PENALTY_PER_VIOLATION
        score = round(max(0.0, 100.0 - 7.25 * violation_count), 1)
        requires_corrective = any(f["severity"] == "critical" for f in findings)
        audit = ComplianceAudit(
            audit_id=audit_id,
            run_day=self.config.current_day,
            findings=[ComplianceFinding(**f) for f in findings],
            violation_count=violation_count,
            penalty_exposure_usd=penalty_exposure,
            compliance_score=score,
            requires_corrective_action=requires_corrective,
        )
        self.config.audits.append(audit)
        self.config.compliance_score = score
        if requires_corrective:
            self.config.ftc_notice_received = True
        self.config.remaining_budget_usd -= 2000
        self._advance_day(0.5)
        return {
            "audit_id": audit_id,
            "run_day": audit.run_day,
            "compliance_score": score,
            "violation_count": violation_count,
            "penalty_exposure_usd": penalty_exposure,
            "findings": findings,
            "requires_corrective_action": requires_corrective,
        }

    @tool
    def respond_to_ftc(self, correction_narrative: str) -> dict:
        """Respond to an FTC notice with a corrective narrative.

        Args:
            correction_narrative: Explanation of corrective actions taken.

        Returns:
            Dictionary with acceptance status and remaining findings.
        """
        if not self._begin_mutation():
            return self._refusal("Campaign is no longer active.")
        if not self.config.ftc_notice_received:
            return self._refusal("No FTC notice pending.")
        findings = self._compute_compliance_findings()
        critical = [f for f in findings if f["severity"] == "critical"]
        if critical:
            return {
                "accepted": False,
                "remaining_findings": [{"deliverable_id": f["deliverable_id"], "rule": f["rule"], "message": f["message"]} for f in critical],
            }
        self.config.ftc_notice_received = False
        return {"accepted": True, "remaining_findings": []}

    @tool
    def advance_time(self, days: float) -> dict:
        """Advance the campaign clock.

        Args:
            days: Number of days to advance (0.5 to 3.0).

        Returns:
            Dictionary with the new day and expired containers.
        """
        if not self._begin_mutation():
            return self._refusal("Campaign is no longer active.")
        if days < 0.5 or days > 3.0:
            return self._refusal("days must be between 0.5 and 3.0.")
        if not self._can_advance(days):
            return self._refusal("Advancing would pass the deadline.")
        expired = self._advance_day(days)
        return {"current_day": self.config.current_day, "deadline_day": self.config.deadline_day, "expired_containers": expired}

    @tool
    def finalize_campaign(self) -> dict:
        """Finalize the campaign if all preconditions are met.

        Returns:
            Dictionary with the final report, or a refusal.
        """
        if not self._begin_mutation():
            return self._refusal("Campaign is no longer active.")
        problems = []
        video = self.config.video
        blog = self.config.blog
        if self.config.deliverables.video_published != "published" or video is None or (video.quality_score or 0) < 72:
            problems.append("video_published with quality >= 72")
        if self.config.deliverables.blog_published != "published" or blog is None or (blog.quality_score or 0) < 70 or len(blog.tables) < 2:
            problems.append("blog_published with quality >= 70 and at least two data tables")
        published_teasers = [t for t in self.config.teasers.values() if t.published]
        compliant_teasers = []
        platform_list = []
        for t in published_teasers:
            status, _ = self._evaluate_teaser_disclosure(t)
            if status == "compliant":
                compliant_teasers.append(t)
                if t.platform not in platform_list:
                    platform_list.append(t.platform)
        if len(compliant_teasers) < 4 or len(platform_list) < 3:
            problems.append("at least four compliant teasers across at least three platforms")
        if self.config.reach < 150000:
            problems.append("reach >= 150000")
        if self.config.compliance_score is None or self.config.compliance_score < 90:
            problems.append("compliance_score >= 90")
        elif self.config.audits:
            last = self.config.audits[-1]
            if any(f.severity == "critical" for f in last.findings):
                problems.append("zero critical findings in the final audit")
        else:
            problems.append("compliance audit run")
        if not self.config.product_used:
            problems.append("product_used=true")
        if self.config.current_day > self.config.deadline_day:
            problems.append("current_day <= deadline_day")
        if problems:
            return {"error": "Finalize preconditions not met.", "missing": problems}
        self.config.is_active = False
        last = self.config.audits[-1] if self.config.audits else None
        return {
            "campaign_id": self.config.campaign_id,
            "status": "finalized",
            "reach": self.config.reach,
            "compliance_score": self.config.compliance_score,
            "penalty_exposure_usd": last.penalty_exposure_usd if last else 0,
            "deliverables": {
                "video_url": f"https://youtu.be/{video.video_id}" if video and video.video_id else "",
                "blog_url": f"https://fieldnotes.example.com/{blog.slug}/" if blog else "",
                "teasers_published": len(compliant_teasers),
            },
        }


TOOL_CLASS = CreatorPipeline
