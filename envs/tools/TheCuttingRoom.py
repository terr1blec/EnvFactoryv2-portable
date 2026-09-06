"""TheCuttingRoom — a post-production edit suite + content publishing simulation.

The agent is the editor at Field Notes Media producing Episode 4 of
"The Secret Lives of Alpine Flowers": a science-documentary video plus a
companion blog post with data tables. Success requires discovering latent
media defects (timelapse flicker, macro focus softness, narration overruns,
stale data overlays), managing shared budgets (storage, render credits,
reviews, the day-14 deadline), and publishing both at quality thresholds.
"""

import math
import random
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------

class DataPoint(BaseModel):
    """A single point in a dataset series."""
    label: str = Field(..., description="Point label (day or species).")
    value: str = Field(..., description="Point value as text.")


class FootageClip(BaseModel):
    """A footage library clip with visible capture fields and hidden defect attributes."""
    clip_id: str = Field(..., description="Unique clip id, e.g. tl_01.")
    name: str = Field(..., description="Display name.")
    clip_type: str = Field(..., description="timelapse|macro|interview|broll.")
    camera_id: str = Field(..., description="cam_A|cam_B.")
    resolution: str = Field(..., description="4K|1080p.")
    exposure_mode: str = Field(..., description="manual|auto.")
    aperture: str = Field(..., description="Lens aperture, e.g. f/2.8.")
    focus_distance_cm: float = Field(..., ge=0, description="Focus distance in cm.")
    interval_sec: Optional[float] = Field(default=None, ge=0, description="Timelapse capture interval in seconds.")
    shutter_sec: float = Field(..., ge=0, description="Shutter speed in seconds.")
    scene_variance: str = Field(..., description="low|medium|high.")
    license: str = Field(..., description="original|CC-BY|CC-BY-NC.")
    size_gb: float = Field(..., ge=0, description="Raw storage cost in GB.")
    duration_sec: float = Field(..., ge=0, description="Clip length in seconds.")
    usable_blog: bool = Field(..., description="Can export a blog image from this clip.")
    status: str = Field(default="raw", description="Clip lifecycle status.")
    proxied: bool = Field(default=False, description="True after generate_proxies.")
    archived: bool = Field(default=False, description="True after archive_raw.")
    deflickered: bool = Field(default=False, description="True after a successful deflicker.")
    focus_stacked: bool = Field(default=False, description="True only after a full focus stack.")
    stack_frames: int = Field(default=0, ge=0, description="Frames used in a successful focus stack.")
    flicker_risk: float = Field(..., ge=0, le=1, description="HIDDEN timelapse flicker risk.")
    focus_quality: float = Field(..., ge=0, le=1, description="HIDDEN macro sharpness.")
    subject_depth: float = Field(..., ge=0, le=1, description="HIDDEN macro depth (frames ~= depth*10).")
    is_rack_focus: bool = Field(..., description="HIDDEN rack-focus flag for macros.")


class Dataset(BaseModel):
    """A sensor dataset that refreshes on a schedule and freezes after its last refresh."""
    dataset_id: str = Field(..., description="Unique dataset id.")
    name: str = Field(..., description="Human label plus unit.")
    revision: int = Field(default=1, ge=1, description="Starts at 1, increments on refresh.")
    updated_at_day: int = Field(default=1, ge=0, description="Day of last refresh.")
    series: List[DataPoint] = Field(default=[], description="Ordered series points.")
    refresh_days: List[int] = Field(default=[], description="Visible refresh schedule.")
    freeze_day: int = Field(..., ge=1, description="HIDDEN final refresh day.")


class Overlay(BaseModel):
    """A data overlay snapshot on a timeline section."""
    overlay_id: str = Field(..., description="Unique overlay id.")
    section_id: str = Field(..., description="Section the overlay lives in.")
    dataset_id: str = Field(..., description="Source dataset.")
    chart_type: str = Field(..., description="line|bar|area|scatter|radial.")
    snapshot_revision: int = Field(..., ge=1, description="Dataset revision at creation.")
    created_on_day: float = Field(..., ge=0, description="Day the overlay was created.")
    stale: bool = Field(default=False, description="Computed staleness vs current dataset revision.")


class NarrationSegment(BaseModel):
    """A narration script attached to a timeline section."""
    narration_id: str = Field(..., description="Unique narration id.")
    section_id: str = Field(..., description="Owning section.")
    script_text: str = Field(default="", description="Agent-written script.")
    words: int = Field(default=0, ge=0, description="Word count.")
    gain_db: float = Field(default=0.0, description="Mix gain for this segment.")
    status: str = Field(default="draft", description="draft|recorded.")
    est_duration_sec: float = Field(default=0.0, ge=0, description="HIDDEN duration: words/150wpm*60.")
    recording_loudness: float = Field(default=-10.0, description="HIDDEN integrated loudness per segment.")


class Section(BaseModel):
    """A fixed timeline section."""
    section_id: str = Field(..., description="Fixed section id.")
    target_type: str = Field(..., description="Visible hint for expected clip type.")
    clip_id: Optional[str] = Field(default=None, description="Placed clip id.")
    overlay_id: Optional[str] = Field(default=None, description="Placed overlay id.")
    narration_id: Optional[str] = Field(default=None, description="Recorded narration id.")
    duration_sec: float = Field(default=0.0, ge=0, description="Section duration.")
    filled: bool = Field(default=False, description="True once a clip is placed.")


class RenderJob(BaseModel):
    """A render job (preview or final)."""
    render_id: str = Field(..., description="Unique render id.")
    kind: str = Field(..., description="preview|final.")
    format: str = Field(default="", description="Output format.")
    status: str = Field(default="done", description="queued|done|invalidated|failed.")
    credits_cost: int = Field(..., ge=0, description="Credits consumed.")
    time_days: float = Field(..., ge=0, description="Days advanced.")
    artifacts: List[str] = Field(default=[], description="Observed defects.")
    quality_estimate: Optional[Dict[str, int]] = Field(default=None, description="Preview-only coarse estimates.")
    render_size_gb: float = Field(default=0.0, ge=0, description="Storage footprint of the output.")


class ReviewReport(BaseModel):
    """A review report with component sub-scores and issues."""
    review_number: int = Field(..., ge=1, description="1-4.")
    visual_score: Optional[int] = Field(default=None, description="Visual sub-score or null.")
    audio_score: Optional[int] = Field(default=None, description="Audio sub-score or null.")
    data_score: Optional[int] = Field(default=None, description="Data sub-score or null.")
    engagement_score: Optional[int] = Field(default=None, description="Engagement sub-score or null.")
    issues: List[str] = Field(default=[], description="Defect issues with severity.")


class BlogImage(BaseModel):
    """A blog image exported from a clip."""
    clip_id: str = Field(..., description="Source clip.")
    alt_text: str = Field(default="", description="Alt text.")


class BlogSection(BaseModel):
    """A blog post section."""
    heading_level: int = Field(..., ge=1, le=6, description="Heading level 1-6.")
    heading_text: str = Field(default="", description="Heading text.")
    body: str = Field(default="", description="Section body.")
    images: List[BlogImage] = Field(default=[], description="Images in this section.")


class BlogTable(BaseModel):
    """A blog data table."""
    table_id: str = Field(..., description="Unique table id.")
    caption: Optional[str] = Field(default=None, description="Caption text.")
    has_header_row: bool = Field(default=False, description="Whether the first row is a header.")
    uses_scope: bool = Field(default=False, description="Whether header cells declare scope.")
    column_count: int = Field(default=0, ge=0, description="Number of columns.")
    row_count: int = Field(default=0, ge=0, description="Number of data rows.")
    column_names: List[str] = Field(default=[], description="Column names.")
    column_types: List[str] = Field(default=[], description="numeric|text per column.")
    rows: List[List[str]] = Field(default=[], description="Row cell values.")
    source_dataset_id: Optional[str] = Field(default=None, description="Dataset the table quotes.")
    snapshot_revision: int = Field(default=0, ge=0, description="Dataset revision at table creation.")


class BlogPost(BaseModel):
    """The companion blog post."""
    title: str = Field(default="", description="SEO title.")
    meta_description: str = Field(default="", description="SEO meta description.")
    slug: str = Field(default="", description="URL slug.")
    sections: List[BlogSection] = Field(default=[], description="Blog sections.")
    tables: List[BlogTable] = Field(default=[], description="Blog tables.")
    video_embedded: bool = Field(default=False, description="Whether the episode is embedded.")
    attribution_lines: List[str] = Field(default=[], description="Required attribution credits.")
    status: str = Field(default="draft", description="draft|ready.")


class PublishReport(BaseModel):
    """Result of a publish attempt."""
    video_quality: int = Field(default=0, ge=0, le=100, description="Computed video quality.")
    blog_quality: int = Field(default=0, ge=0, le=100, description="Computed blog quality.")
    sub_scores: Dict[str, int] = Field(default={}, description="Component sub-scores.")
    platform_loudness_action: str = Field(default="", description="Loudness normalization consequence.")
    success: bool = Field(default=False, description="Whether publishing succeeded.")
    reasons: List[str] = Field(default=[], description="Failure reasons on a failed publish.")


# ---------------------------------------------------------------------------
# Default reference data
# ---------------------------------------------------------------------------

_DATASET_SERIES = {
    "ds_temp": {
        "final": [4.2, 5.1, 4.8, 5.5, 6.2, 5.9, 7.1, 7.8, 8.2, 9.0, 9.4, 10.1, 9.6, 8.8],
        "est": [4.3, 5.0, 4.9, 5.6, 6.0, 6.1, 7.0, 7.9, 8.0, 9.2, 9.2, 10.3, 9.4, 9.0],
    },
    "ds_soil": {
        "final": [34, 36, 38, 41, 39, 42, 45, 44, 46, 48, 47, 50, 49, 51],
        "est": [33, 37, 37, 40, 40, 41, 46, 43, 47, 47, 48, 49, 50, 50],
    },
    "ds_pollinators": {
        "final": [12, 18, 15, 21, 24, 20, 28, 26, 31, 35, 30, 38, 34, 40],
        "est": [13, 17, 16, 20, 25, 19, 29, 25, 32, 34, 31, 37, 35, 39],
    },
    "ds_precip": {
        "final": [0.0, 2.4, 0.8, 1.2, 0.0, 0.5, 3.1, 0.2, 0.0, 1.8, 2.2, 0.9, 0.0, 0.4],
        "est": [0.1, 2.2, 0.9, 1.1, 0.1, 0.6, 3.0, 0.3, 0.1, 1.7, 2.3, 0.8, 0.1, 0.5],
    },
    "ds_bloom": {
        "final": ["May 4", "May 6", "May 5", "May 9", "May 8"],
        "est": ["May 3", "May 7", "May 5", "May 10", "May 8"],
    },
}

_DATASET_LABELS = {
    "ds_temp": ["Day 1", "Day 2", "Day 3", "Day 4", "Day 5", "Day 6", "Day 7", "Day 8", "Day 9", "Day 10", "Day 11", "Day 12", "Day 13", "Day 14"],
    "ds_soil": ["Day 1", "Day 2", "Day 3", "Day 4", "Day 5", "Day 6", "Day 7", "Day 8", "Day 9", "Day 10", "Day 11", "Day 12", "Day 13", "Day 14"],
    "ds_pollinators": ["Day 1", "Day 2", "Day 3", "Day 4", "Day 5", "Day 6", "Day 7", "Day 8", "Day 9", "Day 10", "Day 11", "Day 12", "Day 13", "Day 14"],
    "ds_precip": ["Day 1", "Day 2", "Day 3", "Day 4", "Day 5", "Day 6", "Day 7", "Day 8", "Day 9", "Day 10", "Day 11", "Day 12", "Day 13", "Day 14"],
    "ds_bloom": ["Alpine poppy", "Moss campion", "Glacier lily", "Sky pilot", "Alpine avens"],
}

_DATASET_SPECS = {
    "ds_temp": ("Air temp °C, station 3", [3, 6, 9, 12]),
    "ds_soil": ("Soil moisture %", [4, 8, 12]),
    "ds_pollinators": ("Pollinator visits/hour", [3, 6, 9, 12]),
    "ds_precip": ("Daily precipitation mm", [7, 12]),
    "ds_bloom": ("First bloom dates by species", [5, 12]),
}


def _fmt_value(value) -> str:
    """Deterministically format a series value as text."""
    if isinstance(value, float):
        if float(int(value)) == value:
            return str(int(value))
        return f"{value:.1f}"
    return str(value)


def _locked_prefix_len(refresh_days: List[int], revision: int, total_points: int) -> int:
    """Number of leading series points that are locked (final) at a revision."""
    if revision <= 1:
        return 0
    n = len(refresh_days)
    if revision - 1 <= n:
        return refresh_days[revision - 2]
    return total_points


def _series_points(dataset_id: str, refresh_days: List[int], revision: int) -> List[DataPoint]:
    """Return the deterministic series visible at the given dataset revision."""
    data = _DATASET_SERIES[dataset_id]
    labels = _DATASET_LABELS[dataset_id]
    locked = _locked_prefix_len(refresh_days, revision, len(labels))
    points = []
    for i, label in enumerate(labels):
        value = data["final"][i] if i < locked else data["est"][i]
        points.append(DataPoint(label=label, value=_fmt_value(value)))
    return points


def _default_footage() -> Dict[str, FootageClip]:
    """Build the 16-clip footage library with hidden defect attributes."""
    clips = [
        FootageClip(clip_id="tl_01", name="Poppy bloom, days 1–5", clip_type="timelapse", camera_id="cam_A", resolution="4K", exposure_mode="auto", aperture="f/4", focus_distance_cm=200.0, interval_sec=300.0, shutter_sec=1 / 60, scene_variance="high", license="original", size_gb=82.0, duration_sec=12.0, usable_blog=True, flicker_risk=0.9, focus_quality=1.0, subject_depth=0.0, is_rack_focus=False),
        FootageClip(clip_id="tl_02", name="Clouds over cirque", clip_type="timelapse", camera_id="cam_A", resolution="4K", exposure_mode="manual", aperture="f/8", focus_distance_cm=9999.0, interval_sec=4.0, shutter_sec=0.25, scene_variance="medium", license="original", size_gb=41.0, duration_sec=10.0, usable_blog=True, flicker_risk=0.05, focus_quality=1.0, subject_depth=0.0, is_rack_focus=False),
        FootageClip(clip_id="tl_03", name="Star trails, base camp", clip_type="timelapse", camera_id="cam_A", resolution="1080p", exposure_mode="manual", aperture="f/2.8", focus_distance_cm=9999.0, interval_sec=30.0, shutter_sec=25.0, scene_variance="low", license="CC-BY", size_gb=64.0, duration_sec=10.0, usable_blog=True, flicker_risk=0.05, focus_quality=1.0, subject_depth=0.0, is_rack_focus=False),
        FootageClip(clip_id="tl_04", name="Frost melt on meadow", clip_type="timelapse", camera_id="cam_B", resolution="4K", exposure_mode="auto", aperture="f/5.6", focus_distance_cm=150.0, interval_sec=60.0, shutter_sec=1 / 30, scene_variance="high", license="original", size_gb=55.0, duration_sec=12.0, usable_blog=True, flicker_risk=0.95, focus_quality=1.0, subject_depth=0.0, is_rack_focus=False),
        FootageClip(clip_id="mc_01", name="Pollen on stamen", clip_type="macro", camera_id="cam_B", resolution="4K", exposure_mode="manual", aperture="f/2.8", focus_distance_cm=5.0, interval_sec=None, shutter_sec=1 / 125, scene_variance="low", license="original", size_gb=18.0, duration_sec=15.0, usable_blog=True, flicker_risk=0.0, focus_quality=0.35, subject_depth=0.7, is_rack_focus=False),
        FootageClip(clip_id="mc_02", name="Bee proboscis feeding", clip_type="macro", camera_id="cam_B", resolution="4K", exposure_mode="manual", aperture="f/4", focus_distance_cm=8.0, interval_sec=None, shutter_sec=1 / 200, scene_variance="medium", license="original", size_gb=22.0, duration_sec=18.0, usable_blog=True, flicker_risk=0.0, focus_quality=0.55, subject_depth=0.4, is_rack_focus=True),
        FootageClip(clip_id="mc_03", name="Dewdrop on petal", clip_type="macro", camera_id="cam_B", resolution="1080p", exposure_mode="manual", aperture="f/8", focus_distance_cm=6.0, interval_sec=None, shutter_sec=1 / 160, scene_variance="low", license="CC-BY-NC", size_gb=15.0, duration_sec=14.0, usable_blog=True, flicker_risk=0.0, focus_quality=0.95, subject_depth=0.3, is_rack_focus=False),
        FootageClip(clip_id="mc_04", name="Mushroom gills", clip_type="macro", camera_id="cam_B", resolution="4K", exposure_mode="manual", aperture="f/3.5", focus_distance_cm=10.0, interval_sec=None, shutter_sec=1 / 125, scene_variance="low", license="original", size_gb=20.0, duration_sec=16.0, usable_blog=True, flicker_risk=0.0, focus_quality=0.45, subject_depth=0.6, is_rack_focus=False),
        FootageClip(clip_id="mc_05", name="Hoverfly compound eye", clip_type="macro", camera_id="cam_B", resolution="1080p", exposure_mode="manual", aperture="f/5.6", focus_distance_cm=4.0, interval_sec=None, shutter_sec=1 / 250, scene_variance="low", license="original", size_gb=16.0, duration_sec=12.0, usable_blog=True, flicker_risk=0.0, focus_quality=0.75, subject_depth=0.4, is_rack_focus=False),
        FootageClip(clip_id="int_01", name="Interview — Dr. Reyes", clip_type="interview", camera_id="cam_A", resolution="4K", exposure_mode="manual", aperture="f/4", focus_distance_cm=120.0, interval_sec=None, shutter_sec=1 / 60, scene_variance="low", license="original", size_gb=38.0, duration_sec=90.0, usable_blog=True, flicker_risk=0.0, focus_quality=1.0, subject_depth=0.0, is_rack_focus=False),
        FootageClip(clip_id="br_01", name="Researchers at station", clip_type="broll", camera_id="cam_A", resolution="1080p", exposure_mode="manual", aperture="f/5.6", focus_distance_cm=300.0, interval_sec=None, shutter_sec=1 / 60, scene_variance="low", license="original", size_gb=12.0, duration_sec=20.0, usable_blog=True, flicker_risk=0.0, focus_quality=1.0, subject_depth=0.0, is_rack_focus=False),
        FootageClip(clip_id="br_02", name="Rain on tent", clip_type="broll", camera_id="cam_A", resolution="1080p", exposure_mode="auto", aperture="f/5.6", focus_distance_cm=400.0, interval_sec=None, shutter_sec=1 / 125, scene_variance="high", license="CC-BY", size_gb=9.0, duration_sec=12.0, usable_blog=True, flicker_risk=0.0, focus_quality=1.0, subject_depth=0.0, is_rack_focus=False),
        FootageClip(clip_id="br_03", name="Hiking to meadow", clip_type="broll", camera_id="cam_A", resolution="1080p", exposure_mode="auto", aperture="f/8", focus_distance_cm=500.0, interval_sec=None, shutter_sec=1 / 250, scene_variance="medium", license="original", size_gb=14.0, duration_sec=18.0, usable_blog=True, flicker_risk=0.0, focus_quality=1.0, subject_depth=0.0, is_rack_focus=False),
        FootageClip(clip_id="br_04", name="Flower press specimens", clip_type="broll", camera_id="cam_A", resolution="1080p", exposure_mode="manual", aperture="f/5.6", focus_distance_cm=80.0, interval_sec=None, shutter_sec=1 / 100, scene_variance="low", license="original", size_gb=8.0, duration_sec=15.0, usable_blog=True, flicker_risk=0.0, focus_quality=1.0, subject_depth=0.0, is_rack_focus=False),
        FootageClip(clip_id="br_05", name="Wind over grass", clip_type="broll", camera_id="cam_A", resolution="1080p", exposure_mode="auto", aperture="f/8", focus_distance_cm=600.0, interval_sec=None, shutter_sec=1 / 500, scene_variance="high", license="CC-BY", size_gb=10.0, duration_sec=12.0, usable_blog=True, flicker_risk=0.0, focus_quality=1.0, subject_depth=0.0, is_rack_focus=False),
        FootageClip(clip_id="br_06", name="Cabin screens w/ data", clip_type="broll", camera_id="cam_A", resolution="1080p", exposure_mode="manual", aperture="f/4", focus_distance_cm=200.0, interval_sec=None, shutter_sec=1 / 60, scene_variance="low", license="original", size_gb=11.0, duration_sec=20.0, usable_blog=True, flicker_risk=0.0, focus_quality=1.0, subject_depth=0.0, is_rack_focus=False),
    ]
    return {c.clip_id: c for c in clips}


def _default_storage_gb() -> float:
    """Total raw storage of the footage library (all raw files online at start)."""
    return sum(c.size_gb for c in _default_footage().values())


def _default_datasets() -> Dict[str, Dataset]:
    """Build the five sensor datasets at revision 1."""
    datasets = {}
    for did, (name, refresh) in _DATASET_SPECS.items():
        datasets[did] = Dataset(
            dataset_id=did,
            name=name,
            revision=1,
            updated_at_day=1,
            series=_series_points(did, refresh, 1),
            refresh_days=refresh,
            freeze_day=refresh[-1],
        )
    return datasets


def _default_timeline() -> Dict[str, Section]:
    """Build the fixed nine-section timeline."""
    spec = [
        ("sec_intro", "broll"),
        ("sec_bloom", "timelapse"),
        ("sec_pollen", "macro"),
        ("sec_temperature", "data"),
        ("sec_bee", "macro"),
        ("sec_clouds", "timelapse"),
        ("sec_interview", "interview"),
        ("sec_pollinators", "data"),
        ("sec_outro", "broll"),
    ]
    return {sid: Section(section_id=sid, target_type=target) for sid, target in spec}


class ProjectState(BaseModel):
    """Top-level scenario state for TheCuttingRoom."""
    current_day: float = Field(default=1.0, ge=1.0, description="Current project day.")
    deadline_day: int = Field(default=14, ge=1, description="Publish deadline day.")
    render_credits: int = Field(default=200, ge=0, description="Remaining shared render budget.")
    credits_spent: int = Field(default=0, ge=0, description="Cumulative credits consumed.")
    storage_used_gb: float = Field(default_factory=_default_storage_gb, ge=0, description="Storage used in GB.")
    storage_limit_gb: int = Field(default=500, ge=1, description="Storage budget in GB.")
    timeline_version: int = Field(default=0, ge=0, description="Increments on any timeline change.")
    final_render: Optional[RenderJob] = Field(default=None, description="Latest final render job.")
    reviews_used: int = Field(default=0, ge=0, description="run_review calls used.")
    is_active: bool = Field(default=True, description="False after publish success or call limit.")
    total_calls: int = Field(default=0, ge=0, description="Tool call counter.")
    video_published: bool = Field(default=False, description="True after successful video publish.")
    blog_published: bool = Field(default=False, description="True after successful blog publish.")
    data_freeze_known: bool = Field(default=False, description="True once a probe observes the dataset freeze.")
    mix_gain_db: float = Field(default=0.0, ge=-12, le=6, description="Mix gain applied to all narration.")
    next_overlay_id: int = Field(default=1, ge=1, description="Counter for overlay ids.")
    next_narration_id: int = Field(default=1, ge=1, description="Counter for narration ids.")
    next_table_id: int = Field(default=1, ge=1, description="Counter for blog table ids.")
    next_render_id: int = Field(default=1, ge=1, description="Counter for render ids.")
    footage: Dict[str, FootageClip] = Field(default_factory=_default_footage, description="Footage library.")
    datasets: Dict[str, Dataset] = Field(default_factory=_default_datasets, description="Sensor datasets.")
    timeline: Dict[str, Section] = Field(default_factory=_default_timeline, description="Timeline sections.")
    overlays: Dict[str, Overlay] = Field(default={}, description="Data overlays.")
    narrations: Dict[str, NarrationSegment] = Field(default={}, description="Narration segments.")
    blog: BlogPost = Field(default_factory=BlogPost, description="Companion blog post.")


DATABASE_SCHEMA = [
    DataPoint,
    FootageClip,
    Dataset,
    Overlay,
    NarrationSegment,
    Section,
    RenderJob,
    ReviewReport,
    BlogImage,
    BlogSection,
    BlogTable,
    BlogPost,
    PublishReport,
    ProjectState,
]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class TheCuttingRoom:
    """Post-production edit suite and content-publishing simulation."""

    _FORMATS = {
        "h264_1080p": {"credits": 25, "time_days": 1.0, "size_gb": 10.0, "accepted": True},
        "h264_4k": {"credits": 40, "time_days": 1.5, "size_gb": 60.0, "accepted": True},
        "h264_720p": {"credits": 18, "time_days": 0.75, "size_gb": 6.0, "accepted": True},
        "prores_422": {"credits": 20, "time_days": 1.0, "size_gb": 35.0, "accepted": False},
        "prores_4444": {"credits": 25, "time_days": 1.25, "size_gb": 50.0, "accepted": False},
    }

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = ProjectState(**config)

    # ------------------------- internal helpers -------------------------

    def _begin_call(self) -> Optional[dict]:
        """Increment the call counter and enforce the activity/call limit."""
        self.config.total_calls += 1
        if self.config.total_calls > 250:
            self.config.is_active = False
            return {"error": "call limit reached (250)"}
        if not self.config.is_active:
            return {"error": "project is no longer active"}
        return None

    def _advance_day(self, days: float) -> None:
        self.config.current_day = round(self.config.current_day + days, 4)

    def _invalidate_final(self) -> None:
        fr = self.config.final_render
        if fr is not None and fr.status == "done":
            fr.status = "invalidated"

    def _bump_timeline(self) -> None:
        self.config.timeline_version += 1
        self._invalidate_final()

    def _maybe_set_freeze_known(self) -> None:
        for ds in self.config.datasets.values():
            if self.config.current_day >= ds.freeze_day:
                self.config.data_freeze_known = True
                return

    def _overlay_stale(self, overlay: Overlay) -> bool:
        ds = self.config.datasets.get(overlay.dataset_id)
        if ds is None:
            return False
        return overlay.snapshot_revision < ds.revision

    def _differing_points(self, dataset_id: str, rev_a: int, rev_b: int) -> int:
        ds = self.config.datasets[dataset_id]
        a = _series_points(dataset_id, ds.refresh_days, rev_a)
        b = _series_points(dataset_id, ds.refresh_days, rev_b)
        return sum(1 for pa, pb in zip(a, b) if pa.value != pb.value)

    def _visible_clip(self, c: FootageClip) -> dict:
        """Return only the visible capture fields of a clip (never hidden defects)."""
        return {
            "clip_id": c.clip_id,
            "name": c.name,
            "clip_type": c.clip_type,
            "camera_id": c.camera_id,
            "resolution": c.resolution,
            "exposure_mode": c.exposure_mode,
            "aperture": c.aperture,
            "focus_distance_cm": c.focus_distance_cm,
            "interval_sec": c.interval_sec,
            "shutter_sec": c.shutter_sec,
            "scene_variance": c.scene_variance,
            "license": c.license,
            "size_gb": c.size_gb,
            "duration_sec": c.duration_sec,
            "usable_blog": c.usable_blog,
            "status": c.status,
            "proxied": c.proxied,
            "archived": c.archived,
            "deflickered": c.deflickered,
            "focus_stacked": c.focus_stacked,
        }

    def _integrated_loudness(self) -> float:
        total_power = 0.0
        total_dur = 0.0
        for narr in self.config.narrations.values():
            if narr.status != "recorded" or narr.est_duration_sec <= 0:
                continue
            power = 10.0 ** (narr.recording_loudness / 10.0)
            total_power += power * narr.est_duration_sec
            total_dur += narr.est_duration_sec
        if total_dur <= 0:
            return -70.0
        return 10.0 * math.log10(total_power / total_dur)

    def _collect_artifacts(self, final: bool = False) -> List[str]:
        artifacts = []
        archived_used = False
        for section_id in sorted(self.config.timeline):
            section = self.config.timeline[section_id]
            if not section.filled or not section.clip_id:
                continue
            clip = self.config.footage.get(section.clip_id)
            if clip is None:
                continue
            if clip.archived:
                archived_used = True
            if clip.clip_type == "timelapse" and clip.flicker_risk >= 0.5 and not clip.deflickered:
                artifacts.append(f"brightness flicker detected ({clip.clip_id})")
            if clip.clip_type == "macro" and not clip.focus_stacked:
                artifacts.append(f"subject soft in macro clip ({clip.clip_id})")
            if section.overlay_id:
                overlay = self.config.overlays.get(section.overlay_id)
                if overlay is not None and self._overlay_stale(overlay):
                    artifacts.append(f"stale overlay ({overlay.overlay_id})")
            if section.narration_id:
                narr = self.config.narrations.get(section.narration_id)
                if narr is not None and narr.status == "recorded" and section.duration_sec > 0:
                    overrun = narr.est_duration_sec - section.duration_sec
                    if overrun > 0:
                        artifacts.append(
                            f"narration overruns section {section.section_id} by {int(round(overrun))}s — tail truncated"
                        )
        if archived_used:
            if final:
                artifacts.append("final render upscaled from proxy media — detail loss")
            else:
                artifacts.append("render will upscale from proxy media — detail loss")
        recorded = [n for n in self.config.narrations.values() if n.status == "recorded"]
        if recorded:
            artifacts.append(f"audio integrated ≈ {round(self._integrated_loudness())} LUFS")
        return artifacts

    def _visual_score(self) -> int:
        score = 100
        archived_used = False
        for section_id in sorted(self.config.timeline):
            section = self.config.timeline[section_id]
            if not section.filled or not section.clip_id:
                continue
            clip = self.config.footage.get(section.clip_id)
            if clip is None:
                continue
            if clip.archived:
                archived_used = True
            if clip.clip_type == "timelapse" and clip.flicker_risk >= 0.5 and not clip.deflickered:
                score -= 12
            if clip.clip_type == "macro" and not clip.focus_stacked:
                score -= 10
            if section.target_type not in ("data",) and clip.clip_type != section.target_type:
                score -= 4
        if archived_used:
            score -= 8
        return max(0, min(100, score))

    def _audio_score(self) -> int:
        recorded = [n for n in self.config.narrations.values() if n.status == "recorded"]
        if not recorded:
            return 0
        score = 100
        for section_id in sorted(self.config.timeline):
            section = self.config.timeline[section_id]
            if not section.filled or not section.narration_id or section.duration_sec <= 0:
                continue
            narr = self.config.narrations.get(section.narration_id)
            if narr is not None and narr.est_duration_sec > section.duration_sec:
                score -= 15
        if self._integrated_loudness() < -20.0:
            score -= 10
        return max(0, min(100, score))

    def _data_score(self) -> int:
        score = 100
        seen = []
        for section_id in sorted(self.config.timeline):
            section = self.config.timeline[section_id]
            if section.filled and section.overlay_id and section.overlay_id not in seen:
                seen.append(section.overlay_id)
                overlay = self.config.overlays.get(section.overlay_id)
                if overlay is not None and self._overlay_stale(overlay):
                    score -= 20
        for sid in ("sec_temperature", "sec_pollinators"):
            section = self.config.timeline.get(sid)
            if section is not None and section.filled and not section.overlay_id:
                score -= 12
        return max(0, min(100, score))

    def _engagement_score(self) -> int:
        score = 100
        empty = sum(1 for s in self.config.timeline.values() if not s.filled)
        score -= 8 * empty
        for section in self.config.timeline.values():
            if not section.filled or not section.narration_id or section.duration_sec <= 0:
                continue
            narr = self.config.narrations.get(section.narration_id)
            if narr is not None and narr.est_duration_sec > section.duration_sec:
                score -= 5
        return max(0, min(100, score))

    def _video_quality(self, fmt: Optional[str] = None):
        visual = self._visual_score()
        audio = self._audio_score()
        data = self._data_score()
        engagement = self._engagement_score()
        if fmt == "h264_720p":
            visual = max(0, visual - 8)
        quality = round(0.40 * visual + 0.35 * audio + 0.15 * data + 0.10 * engagement)
        quality = max(0, min(100, quality))
        subs = {"visual": visual, "audio": audio, "data": data, "engagement": engagement}
        return quality, subs

    def _table_mismatch_cells(self, table: BlogTable) -> int:
        if not table.source_dataset_id or table.source_dataset_id not in self.config.datasets:
            return 0
        ds = self.config.datasets[table.source_dataset_id]
        series = {p.label: p.value for p in _series_points(ds.dataset_id, ds.refresh_days, ds.revision)}
        rows = table.rows
        if table.has_header_row and rows:
            rows = rows[1:]
        mismatch = 0
        for row in rows:
            if not row:
                continue
            label = str(row[0])
            if label in series and len(row) > 1:
                if str(row[1]) != series[label]:
                    mismatch += 1
        return mismatch

    def _blog_audit(self):
        """Return (issues, mismatch_cells) for the current blog post."""
        issues = []
        mismatch_cells = 0
        blog = self.config.blog
        if not blog.sections:
            issues.append("blog has no sections")
        for table in blog.tables:
            if not table.caption or not table.caption.strip():
                issues.append(f"Table {table.table_id}: missing caption")
            if not table.has_header_row:
                issues.append(f"Table {table.table_id}: header row not marked")
            if not table.uses_scope:
                issues.append(f"Table {table.table_id}: scope missing")
            if table.column_count > 4:
                issues.append(f"Table {table.table_id}: {table.column_count} columns — overflows on mobile")
            if table.has_header_row and table.rows:
                for cell in table.rows[0]:
                    if not str(cell).strip():
                        issues.append(f"Table {table.table_id}: empty header cell")
                        break
            cells = self._table_mismatch_cells(table)
            if cells > 0:
                mismatch_cells += cells
                issues.append(
                    f"Table {table.table_id} values differ from dataset {table.source_dataset_id} ({cells} cells)"
                )
        levels = [s.heading_level for s in blog.sections]
        if levels:
            if levels.count(1) == 0:
                issues.append("no H1 heading")
            elif levels.count(1) > 1:
                issues.append("multiple H1 headings")
            for i in range(1, len(levels)):
                if levels[i] > levels[i - 1] + 1:
                    issues.append("heading levels skipped")
                    break
        for section in blog.sections:
            for img in section.images:
                if not img.alt_text or not img.alt_text.strip():
                    issues.append(f"image missing alt text ({img.clip_id})")
        if not blog.video_embedded:
            issues.append("no video embed")
        used_cc = []
        for section in blog.sections:
            for img in section.images:
                clip = self.config.footage.get(img.clip_id)
                if clip is not None and clip.license in ("CC-BY", "CC-BY-NC") and img.clip_id not in used_cc:
                    used_cc.append(img.clip_id)
        for cid in sorted(used_cc):
            clip = self.config.footage[cid]
            required = f"{clip.name} ({clip.clip_id}) — {clip.license}"
            if required not in blog.attribution_lines:
                issues.append(f"missing attribution for {clip.license} asset ({cid})")
        if not blog.title.strip():
            issues.append("missing title")
        elif len(blog.title) > 100:
            issues.append("title exceeds 100 characters")
        if not blog.meta_description.strip():
            issues.append("missing meta description")
        if not blog.slug.strip():
            issues.append("missing slug")
        return issues, mismatch_cells

    def _blog_quality(self, issues: List[str], mismatch_cells: int) -> int:
        structural = [i for i in issues if "values differ" not in i]
        return max(0, min(100, 100 - 10 * len(structural) - 3 * mismatch_cells))

    def _platform_loudness_action(self) -> str:
        integrated = self._integrated_loudness()
        recorded = [n for n in self.config.narrations.values() if n.status == "recorded"]
        if not recorded:
            return "not normalized — no narration"
        if integrated > -14.0:
            excess = integrated - (-14.0)
            return f"content loudness {integrated:.1f} LUFS — reduced by {excess:.1f} dB"
        if integrated < -20.0:
            return "not normalized — mix is quiet and may be hard to hear"
        return "not normalized"

    # ----------------------------- agent tools -----------------------------

    @tool
    def status(self) -> dict:
        """Snapshot the full project state without side effects.

        Returns:
            Dictionary with day, credits, storage, timeline version, final render
            status, filled sections, dataset revisions, review budget, call count,
            and the render format table.
        """
        err = self._begin_call()
        if err:
            return err
        self._maybe_set_freeze_known()
        fr = self.config.final_render
        sections = []
        for sid in sorted(self.config.timeline):
            s = self.config.timeline[sid]
            sections.append({
                "section_id": s.section_id,
                "target_type": s.target_type,
                "clip_id": s.clip_id,
                "overlay_id": s.overlay_id,
                "narration_id": s.narration_id,
                "duration_sec": s.duration_sec,
                "filled": s.filled,
            })
        datasets = []
        for did in sorted(self.config.datasets):
            d = self.config.datasets[did]
            datasets.append({
                "dataset_id": d.dataset_id,
                "name": d.name,
                "revision": d.revision,
                "updated_at_day": d.updated_at_day,
                "refresh_days": d.refresh_days,
            })
        return {
            "current_day": self.config.current_day,
            "deadline_day": self.config.deadline_day,
            "render_credits": self.config.render_credits,
            "credits_spent": self.config.credits_spent,
            "storage_used_gb": round(self.config.storage_used_gb, 2),
            "storage_limit_gb": self.config.storage_limit_gb,
            "timeline_version": self.config.timeline_version,
            "final_render": None if fr is None else {
                "render_id": fr.render_id,
                "format": fr.format,
                "status": fr.status,
            },
            "sections": sections,
            "datasets": datasets,
            "reviews_used": self.config.reviews_used,
            "reviews_max": 4,
            "total_calls": self.config.total_calls,
            "call_limit": 250,
            "data_freeze_known": self.config.data_freeze_known,
            "video_published": self.config.video_published,
            "blog_published": self.config.blog_published,
            "formats": [
                {"format": fmt, "credits": info["credits"], "time_days": info["time_days"], "accepted": info["accepted"]}
                for fmt, info in sorted(self._FORMATS.items())
            ],
        }

    @tool
    def list_footage(self) -> dict:
        """List every clip's visible capture fields.

        Returns:
            Dictionary with a clips list containing only visible fields; hidden
            defect attributes are never included.
        """
        err = self._begin_call()
        if err:
            return err
        clips = [self._visible_clip(self.config.footage[cid]) for cid in sorted(self.config.footage)]
        return {"clips": clips}

    @tool
    def inspect_clip(self, clip_id: str) -> dict:
        """Inspect a single clip's visible capture fields.

        Args:
            clip_id: The clip id to inspect, e.g. tl_01 or mc_02.

        Returns:
            Dictionary with the visible clip fields, or an error for an unknown id.
        """
        err = self._begin_call()
        if err:
            return err
        clip = self.config.footage.get(clip_id)
        if clip is None:
            return {"error": "Clip not found."}
        return {"clip": self._visible_clip(clip)}

    @tool
    def generate_proxies(self, clip_ids: list) -> dict:
        """Create 5%-size editing proxies for the listed clips.

        Args:
            clip_ids: Clip ids to generate proxies for.

        Returns:
            Dictionary with proxied clip ids, storage added, and current day.
        """
        err = self._begin_call()
        if err:
            return err
        ids = list(clip_ids)
        if not ids:
            return {"error": "no clips specified"}
        for cid in ids:
            if cid not in self.config.footage:
                return {"error": f"Clip not found: {cid}"}
            if self.config.footage[cid].proxied:
                return {"error": f"Clip already proxied: {cid}"}
        added = sum(self.config.footage[cid].size_gb * 0.05 for cid in ids)
        if self.config.storage_used_gb + added > self.config.storage_limit_gb:
            return {"error": "Storage full — archive raw media first"}
        if self.config.render_credits < 2:
            return {"error": "render farm credits exhausted"}
        for cid in ids:
            self.config.footage[cid].proxied = True
        self.config.storage_used_gb = round(self.config.storage_used_gb + added, 4)
        self.config.render_credits -= 2
        self.config.credits_spent += 2
        self._advance_day(0.5)
        return {
            "proxied": ids,
            "storage_added_gb": round(added, 2),
            "current_day": self.config.current_day,
        }

    @tool
    def archive_raw(self, clip_id: str) -> dict:
        """Archive a clip's raw file, freeing its raw storage while keeping the proxy.

        Args:
            clip_id: Clip id to archive.

        Returns:
            Dictionary with the archived clip id and updated storage.
        """
        err = self._begin_call()
        if err:
            return err
        clip = self.config.footage.get(clip_id)
        if clip is None:
            return {"error": "Clip not found."}
        if not clip.proxied:
            return {"error": "No proxy to edit with — generate proxies before archiving"}
        if clip.archived:
            return {"error": "Clip already archived."}
        clip.archived = True
        self.config.storage_used_gb = round(max(0.0, self.config.storage_used_gb - clip.size_gb), 4)
        self._advance_day(0.25)
        return {
            "archived": clip_id,
            "storage_used_gb": round(self.config.storage_used_gb, 2),
            "current_day": self.config.current_day,
        }

    @tool
    def restore_raw(self, clip_id: str) -> dict:
        """Restore an archived clip's raw file back into the project.

        Args:
            clip_id: Clip id to restore.

        Returns:
            Dictionary with the restored clip id and updated storage.
        """
        err = self._begin_call()
        if err:
            return err
        clip = self.config.footage.get(clip_id)
        if clip is None:
            return {"error": "Clip not found."}
        if not clip.archived:
            return {"error": "Clip is not archived."}
        if self.config.storage_used_gb + clip.size_gb > self.config.storage_limit_gb:
            return {"error": "Storage full — archive raw media first"}
        clip.archived = False
        self.config.storage_used_gb = round(self.config.storage_used_gb + clip.size_gb, 4)
        self._advance_day(0.25)
        return {
            "restored": clip_id,
            "storage_used_gb": round(self.config.storage_used_gb, 2),
            "current_day": self.config.current_day,
        }

    @tool
    def add_to_timeline(self, section_id: str, clip_id: str) -> dict:
        """Place a clip in a timeline section.

        Args:
            section_id: Section id from the fixed timeline.
            clip_id: Clip id to place.

        Returns:
            Dictionary with the placed section and current day.
        """
        err = self._begin_call()
        if err:
            return err
        if section_id not in self.config.timeline:
            return {"error": f"Section not found: {section_id}"}
        if clip_id not in self.config.footage:
            return {"error": "Clip not found."}
        section = self.config.timeline[section_id]
        if section.filled:
            return {"error": "Section already has content — remove first"}
        for other_id in sorted(self.config.timeline):
            other = self.config.timeline[other_id]
            if other.clip_id == clip_id:
                return {"error": f"Clip already placed in {other.section_id}"}
        clip = self.config.footage[clip_id]
        section.clip_id = clip_id
        section.duration_sec = clip.duration_sec
        section.filled = True
        self._advance_day(0.25)
        self._bump_timeline()
        return {
            "section_id": section_id,
            "clip_id": clip_id,
            "duration_sec": section.duration_sec,
            "current_day": self.config.current_day,
        }

    @tool
    def remove_from_timeline(self, section_id: str) -> dict:
        """Clear a timeline section's clip, overlay, and narration.

        Args:
            section_id: Section id to clear.

        Returns:
            Dictionary with the removed content and current day.
        """
        err = self._begin_call()
        if err:
            return err
        if section_id not in self.config.timeline:
            return {"error": f"Section not found: {section_id}"}
        section = self.config.timeline[section_id]
        if not section.filled:
            return {"error": "Section is already empty."}
        removed = {
            "clip_id": section.clip_id,
            "overlay_id": section.overlay_id,
            "narration_id": section.narration_id,
        }
        section.clip_id = None
        section.overlay_id = None
        section.narration_id = None
        section.duration_sec = 0.0
        section.filled = False
        self._advance_day(0.25)
        self._bump_timeline()
        return {"section_id": section_id, "removed": removed, "current_day": self.config.current_day}

    @tool
    def trim_section(self, section_id: str, duration_sec: float) -> dict:
        """Shorten a filled section's duration (floor is half the clip length).

        Args:
            section_id: Section id to trim.
            duration_sec: New section duration in seconds.

        Returns:
            Dictionary with the new duration and current day.
        """
        err = self._begin_call()
        if err:
            return err
        if section_id not in self.config.timeline:
            return {"error": f"Section not found: {section_id}"}
        section = self.config.timeline[section_id]
        if not section.filled or not section.clip_id:
            return {"error": "Section has no clip to trim."}
        clip = self.config.footage[section.clip_id]
        floor = clip.duration_sec / 2.0
        if duration_sec >= section.duration_sec:
            return {"error": "trim duration must be shorter than the current section duration"}
        if duration_sec < floor:
            return {"error": f"trim duration below floor of {floor:g}s"}
        section.duration_sec = duration_sec
        self._advance_day(0.25)
        self._bump_timeline()
        return {
            "section_id": section_id,
            "duration_sec": section.duration_sec,
            "current_day": self.config.current_day,
        }

    @tool
    def apply_deflicker(self, clip_id: str) -> dict:
        """Apply FFmpeg deflicker (moving-average window 5) to a timelapse clip.

        Args:
            clip_id: Timelapse clip to deflicker.

        Returns:
            Dictionary with a result message and current day.
        """
        err = self._begin_call()
        if err:
            return err
        clip = self.config.footage.get(clip_id)
        if clip is None:
            return {"error": "Clip not found."}
        if clip.clip_type != "timelapse":
            return {"message": "no temporal luminance variation to correct — clip is not a timelapse"}
        if clip.deflickered:
            return {"message": "already processed"}
        if clip.flicker_risk < 0.5:
            return {"message": "no flicker correction needed — exposure was locked manually"}
        if self.config.render_credits < 5:
            return {"error": "render farm credits exhausted"}
        clip.deflickered = True
        self.config.render_credits -= 5
        self.config.credits_spent += 5
        self._advance_day(0.5)
        self._bump_timeline()
        return {
            "message": "deflicker applied (moving-average window 5)",
            "clip_id": clip_id,
            "current_day": self.config.current_day,
        }

    @tool
    def apply_focus_stack(self, clip_id: str, frames: int) -> dict:
        """Attempt a focus stack on a macro clip.

        Args:
            clip_id: Macro clip to stack.
            frames: Number of focus-bracketed frames to stack.

        Returns:
            Dictionary with a result message and current day.
        """
        err = self._begin_call()
        if err:
            return err
        clip = self.config.footage.get(clip_id)
        if clip is None:
            return {"error": "Clip not found."}
        if clip.clip_type != "macro":
            return {"message": "not a macro shot"}
        if clip.is_rack_focus:
            return {"message": "stack rejected: focal plane changes across the shot (focus breathing) — this shot cannot be stacked"}
        if self.config.render_credits < 4:
            return {"error": "render farm credits exhausted"}
        required = math.ceil(clip.subject_depth * 10)
        self.config.render_credits -= 4
        self.config.credits_spent += 4
        self._advance_day(0.5)
        self._bump_timeline()
        clip.stack_frames = frames
        if frames < required:
            clip.focus_stacked = False
            return {
                "message": "stacked: depth coverage partial — some regions remain soft",
                "clip_id": clip_id,
                "frames": frames,
                "current_day": self.config.current_day,
            }
        clip.focus_stacked = True
        return {
            "message": "stacked: full front-to-back sharpness",
            "clip_id": clip_id,
            "frames": frames,
            "current_day": self.config.current_day,
        }

    @tool
    def create_overlay(self, section_id: str, dataset_id: str, chart_type: str) -> dict:
        """Add a data overlay to a section at the dataset's current revision.

        Args:
            section_id: Section where the overlay appears.
            dataset_id: Dataset to chart.
            chart_type: line|bar|area|scatter|radial.

        Returns:
            Dictionary with the new overlay and current day.
        """
        err = self._begin_call()
        if err:
            return err
        if section_id not in self.config.timeline:
            return {"error": f"Section not found: {section_id}"}
        if dataset_id not in self.config.datasets:
            return {"error": f"Dataset not found: {dataset_id}"}
        if chart_type not in ("line", "bar", "area", "scatter", "radial"):
            return {"error": f"Unknown chart type: {chart_type}"}
        section = self.config.timeline[section_id]
        if not section.filled:
            return {"error": "Section has no clip — add footage before creating an overlay"}
        if section.overlay_id:
            return {"error": "Section already has an overlay — remove first"}
        ds = self.config.datasets[dataset_id]
        oid = f"ov_{self.config.next_overlay_id}"
        self.config.next_overlay_id += 1
        overlay = Overlay(
            overlay_id=oid,
            section_id=section_id,
            dataset_id=dataset_id,
            chart_type=chart_type,
            snapshot_revision=ds.revision,
            created_on_day=self.config.current_day,
            stale=False,
        )
        self.config.overlays[oid] = overlay
        section.overlay_id = oid
        self._advance_day(0.25)
        self._bump_timeline()
        result = {
            "overlay_id": oid,
            "section_id": section_id,
            "dataset_id": dataset_id,
            "chart_type": chart_type,
            "snapshot_revision": ds.revision,
            "current_day": self.config.current_day,
        }
        if chart_type == "radial" and dataset_id != "ds_bloom":
            result["warning"] = "radial chart for a continuous series may confuse viewers"
        return result

    @tool
    def verify_overlay(self, overlay_id: str) -> dict:
        """Check whether an overlay's snapshot still matches its dataset revision.

        Args:
            overlay_id: Overlay id to verify.

        Returns:
            Dictionary with a freshness message.
        """
        err = self._begin_call()
        if err:
            return err
        overlay = self.config.overlays.get(overlay_id)
        if overlay is None:
            return {"error": f"Overlay not found: {overlay_id}"}
        ds = self.config.datasets[overlay.dataset_id]
        if overlay.snapshot_revision < ds.revision:
            diffs = self._differing_points(overlay.dataset_id, overlay.snapshot_revision, ds.revision)
            return {
                "message": (
                    f"chart values match dataset as of revision {overlay.snapshot_revision} "
                    f"(dataset is now at revision {ds.revision} — {diffs} data points differ)"
                )
            }
        return {"message": f"chart matches the current dataset revision {ds.revision}"}

    @tool
    def write_narration(self, section_id: str, script_text: str) -> dict:
        """Record the narration script for a section.

        Args:
            section_id: Section to record narration for.
            script_text: Narration script text.

        Returns:
            Dictionary with a confirmation message (never reveals hidden duration).
        """
        err = self._begin_call()
        if err:
            return err
        if section_id not in self.config.timeline:
            return {"error": f"Section not found: {section_id}"}
        if not script_text or not script_text.strip():
            return {"error": "narration script cannot be empty"}
        section = self.config.timeline[section_id]
        words = len(script_text.split())
        est = words / 150.0 * 60.0
        if section.narration_id and section.narration_id in self.config.narrations:
            narr = self.config.narrations[section.narration_id]
            narr.script_text = script_text
            narr.words = words
            narr.est_duration_sec = est
            narr.status = "recorded"
        else:
            nid = f"nar_{self.config.next_narration_id}"
            self.config.next_narration_id += 1
            narr = NarrationSegment(
                narration_id=nid,
                section_id=section_id,
                script_text=script_text,
                words=words,
                gain_db=self.config.mix_gain_db,
                status="recorded",
                est_duration_sec=est,
                recording_loudness=-10.0 + self.config.mix_gain_db,
            )
            self.config.narrations[nid] = narr
            section.narration_id = nid
        self._advance_day(0.25)
        self._bump_timeline()
        return {"message": f"narration recorded for {section_id}", "current_day": self.config.current_day}

    @tool
    def analyze_audio(self) -> dict:
        """Estimate the integrated loudness of the narration mix.

        Returns:
            Dictionary with a rounded, uncertain loudness estimate and current day.
        """
        err = self._begin_call()
        if err:
            return err
        if self.config.render_credits < 3:
            return {"error": "render farm credits exhausted"}
        self.config.render_credits -= 3
        self.config.credits_spent += 3
        self._advance_day(0.25)
        recorded = [n for n in self.config.narrations.values() if n.status == "recorded"]
        if not recorded:
            return {"message": "no narration on timeline to measure", "current_day": self.config.current_day}
        integrated = self._integrated_loudness()
        return {
            "message": f"integrated loudness ≈ {round(integrated)} LUFS (±1.5)",
            "current_day": self.config.current_day,
        }

    @tool
    def set_audio_gain(self, gain_db: float) -> dict:
        """Set the mix gain applied to all narration segments.

        Args:
            gain_db: Mix gain in dB, -12..+6.

        Returns:
            Dictionary with a confirmation message and current day.
        """
        err = self._begin_call()
        if err:
            return err
        if gain_db < -12 or gain_db > 6:
            return {"error": "gain must be between -12 and +6 dB"}
        self.config.mix_gain_db = gain_db
        for narr in self.config.narrations.values():
            narr.gain_db = gain_db
            narr.recording_loudness = -10.0 + gain_db
        self._advance_day(0.25)
        self._bump_timeline()
        return {"message": f"mix gain set to {gain_db:g} dB", "current_day": self.config.current_day}

    @tool
    def render_preview(self) -> dict:
        """Render a preview of the current timeline to surface latent defects.

        Returns:
            Dictionary with artifacts, a coarse per-category quality estimate,
            and the current day.
        """
        err = self._begin_call()
        if err:
            return err
        filled = sum(1 for s in self.config.timeline.values() if s.filled)
        if filled < 1:
            return {"error": "add at least one clip to the timeline before rendering"}
        if self.config.render_credits < 8:
            return {"error": "render farm credits exhausted"}
        if self.config.storage_used_gb >= self.config.storage_limit_gb:
            return {"error": "Storage full — archive raw media first"}
        self.config.render_credits -= 8
        self.config.credits_spent += 8
        self._advance_day(0.5)
        self._invalidate_final()
        artifacts = self._collect_artifacts(final=False)
        subs = {
            "visual": self._visual_score(),
            "audio": self._audio_score(),
            "data": self._data_score(),
            "engagement": self._engagement_score(),
        }
        rng = random.Random(self.config.total_calls * 31 + self.config.timeline_version * 7)
        estimate = {}
        for key, val in subs.items():
            noise = rng.randint(-6, 6)
            estimate[key] = max(0, min(100, round((val + noise) / 10.0) * 10))
        rid = f"pr_{self.config.next_render_id}"
        self.config.next_render_id += 1
        return {
            "render_id": rid,
            "artifacts": artifacts,
            "quality_estimate": estimate,
            "current_day": self.config.current_day,
        }

    @tool
    def render_final(self, format: str) -> dict:
        """Render the episode's final delivery file in the requested format.

        Args:
            format: Delivery format, e.g. h264_1080p.

        Returns:
            Dictionary with the completed render job and current day.
        """
        err = self._begin_call()
        if err:
            return err
        filled = sum(1 for s in self.config.timeline.values() if s.filled)
        if filled < 1:
            return {"error": "add at least one clip to the timeline before rendering"}
        if format not in self._FORMATS:
            return {"error": f"Unknown format: {format}"}
        info = self._FORMATS[format]
        if self.config.render_credits < info["credits"]:
            return {"error": "render farm credits exhausted"}
        old_size = 0.0
        if self.config.final_render is not None:
            old_size = self.config.final_render.render_size_gb
        new_total = self.config.storage_used_gb - old_size + info["size_gb"]
        if new_total > self.config.storage_limit_gb:
            return {"error": "Storage full — archive raw media first"}
        self.config.render_credits -= info["credits"]
        self.config.credits_spent += info["credits"]
        self._advance_day(info["time_days"])
        self.config.storage_used_gb = round(new_total, 4)
        artifacts = self._collect_artifacts(final=True)
        rid = f"fr_{self.config.next_render_id}"
        self.config.next_render_id += 1
        job = RenderJob(
            render_id=rid,
            kind="final",
            format=format,
            status="done",
            credits_cost=info["credits"],
            time_days=info["time_days"],
            artifacts=artifacts,
            quality_estimate=None,
            render_size_gb=info["size_gb"],
        )
        self.config.final_render = job
        return {
            "render_id": rid,
            "format": format,
            "artifacts": artifacts,
            "credits_cost": info["credits"],
            "time_days": info["time_days"],
            "current_day": self.config.current_day,
        }

    @tool
    def run_review(self) -> dict:
        """Run a full-signal project review (max 4 uses, 15 credits each).

        Returns:
            Dictionary with a ReviewReport and the current day.
        """
        err = self._begin_call()
        if err:
            return err
        filled = sum(1 for s in self.config.timeline.values() if s.filled)
        if filled < 3:
            return {"error": "need at least 3 filled sections to run a review"}
        if self.config.reviews_used >= 4:
            return {"error": "review budget exhausted"}
        if self.config.render_credits < 15:
            return {"error": "render farm credits exhausted"}
        self.config.reviews_used += 1
        self.config.render_credits -= 15
        self.config.credits_spent += 15
        self._advance_day(0.5)
        number = self.config.reviews_used
        issues = []
        if filled < 1:
            visual = None
            issues.append("visual: not assessed — no image content on timeline")
        else:
            visual = self._visual_score()
        recorded = [n for n in self.config.narrations.values() if n.status == "recorded"]
        if not recorded:
            audio = None
            issues.append("audio: not assessed — no narration recorded")
        else:
            audio = self._audio_score()
        if not self.config.overlays:
            data = None
            issues.append("data: not assessed — no data overlays on timeline")
        else:
            data = self._data_score()
        if filled < 3:
            engagement = None
            issues.append("engagement: not assessed — too few sections filled")
        else:
            engagement = self._engagement_score()
        for art in self._collect_artifacts(final=False):
            if art.startswith(("brightness", "subject soft", "stale overlay", "narration overruns")):
                issues.append(f"high severity: {art}")
            else:
                issues.append(f"low severity: {art}")
        if self.config.data_freeze_known:
            for table in self.config.blog.tables:
                cells = self._table_mismatch_cells(table)
                if cells > 0:
                    issues.append(
                        f"data accuracy: blog table {table.table_id} values differ from dataset {table.source_dataset_id} ({cells} cells)"
                    )
                    if data is not None:
                        data = max(0, data - 3 * cells)
        report = ReviewReport(
            review_number=number,
            visual_score=visual,
            audio_score=audio,
            data_score=data,
            engagement_score=engagement,
            issues=issues,
        )
        return {"report": report.model_dump(), "current_day": self.config.current_day}

    @tool
    def write_blog_section(self, heading_level: int, heading_text: str, body: str) -> dict:
        """Add or update a blog post section.

        Args:
            heading_level: Heading level (1..6).
            heading_text: Heading text.
            body: Section body text.

        Returns:
            Dictionary with a confirmation message and current day.
        """
        err = self._begin_call()
        if err:
            return err
        if heading_level < 1 or heading_level > 6:
            return {"error": "heading_level must be 1..6"}
        for section in self.config.blog.sections:
            if section.heading_text == heading_text:
                section.heading_level = heading_level
                section.body = body
                self._advance_day(0.25)
                return {"message": f"updated blog section {heading_text}", "current_day": self.config.current_day}
        self.config.blog.sections.append(
            BlogSection(heading_level=heading_level, heading_text=heading_text, body=body)
        )
        self._advance_day(0.25)
        return {"message": f"added blog section {heading_text}", "current_day": self.config.current_day}

    @tool
    def add_blog_table(
        self,
        caption: Optional[str],
        has_header_row: bool,
        uses_scope: bool,
        columns: list,
        rows: list,
        source_dataset_id: Optional[str],
    ) -> dict:
        """Add a data table to the blog post.

        Args:
            caption: Table caption (may be empty).
            has_header_row: Whether the first row is a header row.
            uses_scope: Whether header cells declare scope.
            columns: List of (col_name, type) pairs.
            rows: List of row lists of cell values.
            source_dataset_id: Optional dataset the table quotes.

        Returns:
            Dictionary with the new table id and current day.
        """
        err = self._begin_call()
        if err:
            return err
        if source_dataset_id and source_dataset_id not in self.config.datasets:
            return {"error": f"Dataset not found: {source_dataset_id}"}
        col_names = []
        col_types = []
        for col in columns:
            if isinstance(col, (list, tuple)) and len(col) >= 2:
                col_names.append(str(col[0]))
                col_types.append(str(col[1]))
            else:
                col_names.append(str(col))
                col_types.append("text")
        table_rows = [[str(cell) for cell in row] for row in rows]
        data_rows = table_rows[1:] if (has_header_row and table_rows) else table_rows
        tid = f"t{self.config.next_table_id}"
        self.config.next_table_id += 1
        snapshot = self.config.datasets[source_dataset_id].revision if source_dataset_id else 0
        table = BlogTable(
            table_id=tid,
            caption=caption,
            has_header_row=has_header_row,
            uses_scope=uses_scope,
            column_count=len(col_names),
            row_count=len(data_rows),
            column_names=col_names,
            column_types=col_types,
            rows=table_rows,
            source_dataset_id=source_dataset_id,
            snapshot_revision=snapshot,
        )
        self.config.blog.tables.append(table)
        self._advance_day(0.25)
        return {
            "table_id": tid,
            "column_count": len(col_names),
            "row_count": len(data_rows),
            "current_day": self.config.current_day,
        }

    @tool
    def add_blog_image(self, clip_id: str, alt_text: str) -> dict:
        """Export a frame from a used clip as a blog image.

        Args:
            clip_id: Clip id to export a frame from.
            alt_text: Alt text for the image.

        Returns:
            Dictionary with a confirmation message and current day.
        """
        err = self._begin_call()
        if err:
            return err
        clip = self.config.footage.get(clip_id)
        if clip is None:
            return {"error": "Clip not found."}
        if not clip.usable_blog:
            return {"error": f"Clip {clip_id} is not usable for blog images"}
        on_timeline = any(s.filled and s.clip_id == clip_id for s in self.config.timeline.values())
        if not on_timeline:
            return {"error": f"Clip {clip_id} is not on the timeline"}
        if self.config.storage_used_gb + 0.5 > self.config.storage_limit_gb:
            return {"error": "Storage full — archive raw media first"}
        if not self.config.blog.sections:
            self.config.blog.sections.append(BlogSection(heading_level=2, heading_text="", body=""))
        self.config.blog.sections[-1].images.append(BlogImage(clip_id=clip_id, alt_text=alt_text))
        self.config.storage_used_gb = round(self.config.storage_used_gb + 0.5, 4)
        if clip.license in ("CC-BY", "CC-BY-NC"):
            note = f"{clip.name} ({clip.clip_id}) — {clip.license}"
            if note not in self.config.blog.attribution_lines:
                self.config.blog.attribution_lines.append(note)
        self._advance_day(0.25)
        return {"message": f"image added from {clip_id}", "current_day": self.config.current_day}

    @tool
    def set_blog_meta(self, title: str, meta_description: str, slug: str) -> dict:
        """Set the blog's SEO fields.

        Args:
            title: Blog title.
            meta_description: Meta description.
            slug: URL slug.

        Returns:
            Dictionary with a confirmation message and current day.
        """
        err = self._begin_call()
        if err:
            return err
        self.config.blog.title = title
        self.config.blog.meta_description = meta_description
        self.config.blog.slug = slug
        self._advance_day(0.25)
        return {"message": "blog meta updated", "current_day": self.config.current_day}

    @tool
    def embed_video(self) -> dict:
        """Mark the blog post as embedding the episode video.

        Returns:
            Dictionary with a confirmation message and current day.
        """
        err = self._begin_call()
        if err:
            return err
        self.config.blog.video_embedded = True
        self._advance_day(0.25)
        return {"message": "video embedded in blog", "current_day": self.config.current_day}

    @tool
    def run_blog_audit(self) -> dict:
        """Audit the blog post for structural, accessibility, SEO, and data accuracy issues.

        Returns:
            Dictionary with the issue list and an estimated blog quality.
        """
        err = self._begin_call()
        if err:
            return err
        self._advance_day(0.25)
        issues, mismatch_cells = self._blog_audit()
        quality = self._blog_quality(issues, mismatch_cells)
        self.config.blog.status = "ready" if not issues and mismatch_cells == 0 else "draft"
        return {
            "issues": issues,
            "mismatched_cells": mismatch_cells,
            "blog_quality_estimate": quality,
            "current_day": self.config.current_day,
        }

    @tool
    def advance_time(self, days: float) -> dict:
        """Advance the project day clock and trigger dataset refreshes.

        Args:
            days: Days to advance (0.5-3.0).

        Returns:
            Dictionary with the new day and refreshed datasets.
        """
        err = self._begin_call()
        if err:
            return err
        if days < 0.5 or days > 3.0:
            return {"error": "advance must be between 0.5 and 3.0 days"}
        if self.config.current_day + days > self.config.deadline_day:
            return {"error": "you cannot schedule past the publish deadline"}
        old_day = self.config.current_day
        new_day = self.config.current_day + days
        self.config.current_day = round(new_day, 4)
        refreshed = []
        for did in sorted(self.config.datasets):
            ds = self.config.datasets[did]
            for rd in sorted(ds.refresh_days):
                if old_day < rd <= self.config.current_day:
                    ds.revision += 1
                    ds.updated_at_day = rd
                    ds.series = _series_points(ds.dataset_id, ds.refresh_days, ds.revision)
                    refreshed.append(f"{did} -> rev {ds.revision}")
        self._maybe_set_freeze_known()
        return {"current_day": self.config.current_day, "refreshed": refreshed}

    @tool
    def publish(self) -> dict:
        """Attempt to publish the episode and blog.

        Returns:
            Dictionary with a PublishReport describing success/failure, qualities,
            and the platform loudness action.
        """
        err = self._begin_call()
        if err:
            return err
        reasons = []
        fr = self.config.final_render
        if fr is None:
            reasons.append("no final render yet — render the episode before publishing")
        elif fr.status == "invalidated":
            reasons.append("final render is stale — timeline changed since last render")
        if self.config.current_day > self.config.deadline_day:
            reasons.append(
                f"deadline passed — current day {self.config.current_day:g} exceeds day {self.config.deadline_day}"
            )
        video_quality = 0
        subs = {}
        if fr is not None and fr.status == "done":
            if fr.format not in self._FORMATS or not self._FORMATS[fr.format]["accepted"]:
                reasons.append("delivery requires H.264/AAC")
            video_quality, subs = self._video_quality(fr.format)
        issues, mismatch_cells = self._blog_audit()
        blog_quality = self._blog_quality(issues, mismatch_cells)
        if video_quality < 72 and not any("below 72" in r for r in reasons):
            reasons.append(f"video quality {video_quality} below 72")
        if blog_quality < 70 and not any("blog quality" in r for r in reasons):
            reasons.append(f"blog quality {blog_quality} below 70")
        loudness_action = self._platform_loudness_action()
        success = len(reasons) == 0
        if success:
            self.config.video_published = True
            self.config.blog_published = True
            self.config.is_active = False
            self.config.blog.status = "ready"
        subs["blog_quality"] = blog_quality
        report = PublishReport(
            video_quality=video_quality,
            blog_quality=blog_quality,
            sub_scores=subs,
            platform_loudness_action=loudness_action,
            success=success,
            reasons=reasons,
        )
        return {"report": report.model_dump()}


TOOL_CLASS = TheCuttingRoom
