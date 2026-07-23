"""
ReelDeal — Movie Production Simulation Environment

A film production management simulation where the agent manages a movie
from pre-production to release, balancing budget, crew, cast, schedule,
and hidden chemistry to achieve critical and commercial success.
"""

from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Union
import math

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Database Schema — Pydantic v2 models
# ---------------------------------------------------------------------------

class CrewMemberData(BaseModel):
    """Crew member definition (static reference data)."""
    crew_id: str = Field(..., description="Unique identifier, e.g. director_01")
    role: str = Field(..., description="One of: director, dp, composer, editor, production_designer")
    name: str = Field(..., description="Display name")
    base_fee: float = Field(..., ge=0, description="Cost to hire, deducted from budget")
    reputation: float = Field(..., ge=1, le=100, description="1–100, visible. Affects marketing boost and award consideration")
    experience_bonus: float = Field(default=1.0, description="Hidden (0.8–1.2). Multiplier on how well this crew member converts budget into quality")
    chemistry_map: Dict[str, float] = Field(default={}, description="Hidden. Maps other crew_id to affinity score (-3 to +3)")
    preferred_genres: List[str] = Field(default=[], description="Hidden. Genres for which this crew member's work gets a +5% quality bonus")

    model_config = {"extra": "forbid"}


class CastMemberData(BaseModel):
    """Cast member definition (static reference data)."""
    cast_id: str = Field(..., description="Unique identifier, e.g. actor_01")
    name: str = Field(..., description="Display name")
    base_fee: float = Field(..., ge=0, description="Cost to cast, deducted from budget")
    reputation: float = Field(..., ge=1, le=100, description="1–100, visible.")
    director_chemistry: Dict[str, float] = Field(default={}, description="Hidden. Maps director crew_id to affinity score (-3 to +3)")
    genre_affinity: float = Field(default=1.0, description="Hidden (0.8–1.2). Multiplier on acting quality for the film's genre")
    stamina: float = Field(default=0.8, ge=0.5, le=1.0, description="Hidden (0.5–1.0). Affects quality decay when scene is scheduled late")

    model_config = {"extra": "forbid"}


class SceneData(BaseModel):
    """Scene definition (static reference data, sampled per episode)."""
    scene_id: str = Field(..., description="Unique identifier, e.g. scene_01")
    script_quality: float = Field(..., ge=40, le=95, description="Hidden base potential quality")
    requires_cast: List[str] = Field(default=[], description="Cast member IDs that appear in this scene")
    emotional_weight: float = Field(..., ge=0, le=1, description="Hidden (0–1). High weight causes fatigue penalty on next day's scene if scheduled late")
    complexity: float = Field(..., ge=0, le=1, description="Hidden (0–1). Affects how much budget allocation improves quality")
    scheduled_day: Optional[int] = Field(default=None, description="Day of principal photography (1–45). Null until schedule_scenes")
    base_quality: float = Field(default=0.0, description="Computed after shoot_scene. Not directly visible.")
    reshoot_count: int = Field(default=0, ge=0, description="Number of reshoot_scene calls on this scene")
    final_quality: float = Field(default=0.0, description="Set during editing pass. Combines base_quality, reshoot adjustments, editing effects")
    shot: bool = Field(default=False, description="Whether this scene has been shot at least once")

    model_config = {"extra": "forbid"}


class DepartmentAllocationData(BaseModel):
    """Budget allocation for a single department."""
    dept_id: str = Field(..., description="One of: camera, art_direction, visual_effects, sound, music, costumes")
    allocated_amount: float = Field(default=0.0, ge=0, description="Budget assigned to this department")
    saturation_point: float = Field(default=3000000, description="Hidden. Spend beyond this yields increasingly less quality per dollar")
    efficiency_shape: str = Field(default="standard", description="Hidden. Shape identifier for the efficiency curve")

    model_config = {"extra": "forbid"}


class TestScreeningResult(BaseModel):
    """Result of a test screening."""
    screening_number: int = Field(..., ge=1, description="Auto-incremented order of this screening")
    top_two_box_score: float = Field(..., ge=0, le=100, description="Percentage rating 'Excellent' or 'Very Good'")
    definite_recommend: float = Field(..., ge=0, le=100, description="Percentage 'Definitely Recommend'")
    feedback_categories: Dict[str, str] = Field(default={}, description="Maps categories to 'needs_work', 'good', or 'strong'")
    generated_after_editing: bool = Field(default=False, description="True if after at least one editing pass")

    model_config = {"extra": "forbid"}


class FinishedFilm(BaseModel):
    """Computed on release."""
    final_quality_score: float = Field(..., ge=0, le=100, description="Final composite (0–100)")
    critic_score: float = Field(..., ge=0, le=100, description="Average of hidden critic ratings")
    box_office_revenue: float = Field(..., ge=0, description="Total domestic box office")
    profit: float = Field(..., description="Revenue minus (total_spent + marketing_spend)")
    award_nominations: List[str] = Field(default=[], description="Award categories earned")
    audience_score: str = Field(default="", description="CinemaScore-equivalent letter grade")

    model_config = {"extra": "forbid"}


class SceneState(BaseModel):
    """Mutable scene state tracked within ProductionState."""
    scene_id: str = Field(..., description="Unique identifier")
    script_quality: float = Field(..., ge=40, le=95, description="Hidden base potential quality")
    requires_cast: List[str] = Field(default=[], description="Cast member IDs that appear in this scene")
    emotional_weight: float = Field(..., ge=0, le=1, description="Hidden (0-1)")
    complexity: float = Field(..., ge=0, le=1, description="Hidden (0-1)")
    scheduled_day: Optional[int] = Field(default=None, description="Day of principal photography (1-45). Null until scheduled")
    base_quality: float = Field(default=0.0, description="Computed after shoot_scene")
    reshoot_count: int = Field(default=0, ge=0, description="Number of reshoot_scene calls")
    final_quality: float = Field(default=0.0, description="Set during editing pass")
    shot: bool = Field(default=False, description="Whether this scene has been shot at least once")

    model_config = {"extra": "forbid"}


class ProductionState(BaseModel):
    """Top-level state model holding the complete production state."""
    phase: str = Field(default="pre_production", description="Current phase gating tool availability",
                       pattern="^(pre_production|production|post_production|marketing|released|failed)$")
    total_budget: float = Field(default=45000000.0, ge=0, description="Fixed per episode")
    spent_so_far: float = Field(default=0.0, ge=0, description="Cumulative spend")
    contingency_remaining: float = Field(default=4500000.0, ge=0, description="10% of total budget (4,500,000)")
    marketing_budget: float = Field(default=0.0, ge=0, description="Total allocated to marketing")
    days_elapsed: int = Field(default=0, ge=0, description="Days used in production and post-production")
    total_calls: int = Field(default=0, ge=0, description="Tool call counter")
    call_limit: int = Field(default=250, ge=1, description="Episode ends at 250 if not won")
    is_active: bool = Field(default=True, description="False on win or loss")
    film_quality_score: float = Field(default=0.0, ge=0, le=100, description="Computed composite after release")
    raw_cut_quality: float = Field(default=0.0, ge=0, le=100, description="Quality of rough assembly before editing")
    editing_passes_used: int = Field(default=0, ge=0, le=10, description="Number of edit_film calls")
    test_screenings_done: int = Field(default=0, ge=0, le=10, description="Number of test screenings conducted")
    best_test_score: Optional[float] = Field(default=None, description="Highest top_two_box_score observed")
    final_critic_score: Optional[float] = Field(default=None, description="Set on release")
    final_box_office: Optional[float] = Field(default=None, description="Set on release")
    award_nominations: List[str] = Field(default=[], description="Award categories earned on release")
    genre: str = Field(default="drama", description="Genre of the film",
                       pattern="^(action|comedy|drama|horror|sci_fi|thriller)$")
    hired_crew: List[str] = Field(default=[], description="Crew member IDs currently hired")
    hired_cast: List[str] = Field(default=[], description="Cast member IDs currently hired")
    budget_allocations: Dict[str, float] = Field(default={}, description="Dept ID to allocated amount")
    scene_schedule: Optional[List[str]] = Field(default=None, description="Scene IDs in shooting order. Null until scheduled")
    scenes: Dict[str, SceneState] = Field(default={}, description="Scene states keyed by scene_id")
    release_season: Optional[str] = Field(default=None, description="Release season set by set_release_date",
                                          pattern="^(winter|spring|summer|fall)?$")
    latest_screening_results: List[TestScreeningResult] = Field(default=[], description="History of test screening results")
    finished_film: Optional[FinishedFilm] = Field(default=None, description="Computed on release")
    contingency_released: float = Field(default=0.0, ge=0, description="Total contingency released so far")
    scenes_shot_count: int = Field(default=0, ge=0, description="Number of scenes shot at least once")
    reshoot_total: int = Field(default=0, ge=0, description="Total reshoot calls")

    model_config = {"extra": "forbid"}


DATABASE_SCHEMA = [
    CrewMemberData,
    CastMemberData,
    SceneData,
    DepartmentAllocationData,
    TestScreeningResult,
    FinishedFilm,
    ProductionState,
]

# ---------------------------------------------------------------------------
# Reference Data (hidden and visible)
# ---------------------------------------------------------------------------

# Crew roster — 12 entries (added 2 production designers)
CREW_ROSTER = {
    "director_01": CrewMemberData(
        crew_id="director_01", role="director", name="Greta Welles",
        base_fee=3_500_000, reputation=92,
        experience_bonus=1.15,
        chemistry_map={
            "dp_01": 2.0, "dp_02": 1.0,
            "editor_01": 3.0, "editor_02": -1.0,
            "composer_01": 1.0, "composer_02": 0.0,
            "prod_designer_01": 2.0, "prod_designer_02": -1.0,
        },
        preferred_genres=["drama", "thriller"],
    ),
    "director_02": CrewMemberData(
        crew_id="director_02", role="director", name="James Horigun",
        base_fee=4_000_000, reputation=88,
        experience_bonus=1.10,
        chemistry_map={
            "dp_01": -1.0, "dp_02": 2.0,
            "editor_01": 0.0, "editor_02": 1.0,
            "composer_01": -1.0, "composer_02": 2.0,
            "prod_designer_01": 1.0, "prod_designer_02": 0.0,
        },
        preferred_genres=["action", "sci_fi"],
    ),
    "director_03": CrewMemberData(
        crew_id="director_03", role="director", name="Ava Chen",
        base_fee=1_800_000, reputation=74,
        experience_bonus=0.95,
        chemistry_map={
            "dp_01": 0.0, "dp_02": 1.0,
            "editor_01": -2.0, "editor_02": 2.0,
            "composer_01": 1.0, "composer_02": 1.0,
            "prod_designer_01": -1.0, "prod_designer_02": 2.0,
        },
        preferred_genres=["drama", "comedy"],
    ),
    "director_04": CrewMemberData(
        crew_id="director_04", role="director", name="David Park",
        base_fee=2_200_000, reputation=81,
        experience_bonus=1.05,
        chemistry_map={
            "dp_01": 1.0, "dp_02": -2.0,
            "editor_01": 1.0, "editor_02": 0.0,
            "composer_01": 2.0, "composer_02": -1.0,
            "prod_designer_01": 0.0, "prod_designer_02": 1.0,
        },
        preferred_genres=["thriller", "action"],
    ),
    "dp_01": CrewMemberData(
        crew_id="dp_01", role="dp", name="Roger Deakins Jr",
        base_fee=1_200_000, reputation=90,
        experience_bonus=1.15,
        chemistry_map={
            "director_01": 2.0, "director_02": -1.0,
            "director_03": 0.0, "director_04": 1.0,
        },
        preferred_genres=["drama", "action"],
    ),
    "dp_02": CrewMemberData(
        crew_id="dp_02", role="dp", name="Rachel Li",
        base_fee=800_000, reputation=78,
        experience_bonus=0.95,
        chemistry_map={
            "director_01": 1.0, "director_02": 2.0,
            "director_03": 1.0, "director_04": -2.0,
        },
        preferred_genres=["comedy", "horror"],
    ),
    "composer_01": CrewMemberData(
        crew_id="composer_01", role="composer", name="Hans Klemm",
        base_fee=1_500_000, reputation=95,
        experience_bonus=1.10,
        chemistry_map={
            "director_01": 1.0, "director_02": -1.0,
            "director_03": 1.0, "director_04": 2.0,
        },
        preferred_genres=["drama", "sci_fi"],
    ),
    "composer_02": CrewMemberData(
        crew_id="composer_02", role="composer", name="Sarah Wakeman",
        base_fee=600_000, reputation=68,
        experience_bonus=0.90,
        chemistry_map={
            "director_01": 0.0, "director_02": 2.0,
            "director_03": 1.0, "director_04": -1.0,
        },
        preferred_genres=["comedy", "horror"],
    ),
    "editor_01": CrewMemberData(
        crew_id="editor_01", role="editor", name="Thelma Smith",
        base_fee=1_000_000, reputation=91,
        experience_bonus=1.15,
        chemistry_map={
            "director_01": 3.0, "director_02": 0.0,
            "director_03": -2.0, "director_04": 1.0,
        },
        preferred_genres=["drama", "thriller"],
    ),
    "editor_02": CrewMemberData(
        crew_id="editor_02", role="editor", name="Michael Kahn II",
        base_fee=700_000, reputation=79,
        experience_bonus=0.95,
        chemistry_map={
            "director_01": -1.0, "director_02": 1.0,
            "director_03": 2.0, "director_04": 0.0,
        },
        preferred_genres=["action", "comedy"],
    ),
    "prod_designer_01": CrewMemberData(
        crew_id="prod_designer_01", role="production_designer", name="Maya Lin",
        base_fee=900_000, reputation=85,
        experience_bonus=1.05,
        chemistry_map={},
        preferred_genres=["drama", "action"],
    ),
    "prod_designer_02": CrewMemberData(
        crew_id="prod_designer_02", role="production_designer", name="Carlos Mendez",
        base_fee=550_000, reputation=71,
        experience_bonus=0.90,
        chemistry_map={},
        preferred_genres=["horror", "comedy"],
    ),
}

# Cast roster — 8 entries
CAST_ROSTER = {
    "actor_01": CastMemberData(
        cast_id="actor_01", name="Ethan Drake",
        base_fee=8_000_000, reputation=95,
        director_chemistry={
            "director_01": 2.0, "director_02": -1.0,
            "director_03": 1.0, "director_04": 0.0,
        },
        genre_affinity=1.15,
        stamina=0.70,
    ),
    "actor_02": CastMemberData(
        cast_id="actor_02", name="Marcus Webb",
        base_fee=2_000_000, reputation=72,
        director_chemistry={
            "director_01": -2.0, "director_02": 2.0,
            "director_03": 3.0, "director_04": -1.0,
        },
        genre_affinity=1.20,
        stamina=0.90,
    ),
    "actor_03": CastMemberData(
        cast_id="actor_03", name="Daniel Reyes",
        base_fee=4_500_000, reputation=85,
        director_chemistry={
            "director_01": 1.0, "director_02": 0.0,
            "director_03": -1.0, "director_04": 2.0,
        },
        genre_affinity=1.10,
        stamina=0.80,
    ),
    "actress_01": CastMemberData(
        cast_id="actress_01", name="Celine Moreau",
        base_fee=7_000_000, reputation=93,
        director_chemistry={
            "director_01": 1.0, "director_02": 3.0,
            "director_03": -2.0, "director_04": 0.0,
        },
        genre_affinity=1.15,
        stamina=0.60,
    ),
    "actress_02": CastMemberData(
        cast_id="actress_02", name="Priya Kapoor",
        base_fee=3_000_000, reputation=78,
        director_chemistry={
            "director_01": 0.0, "director_02": -1.0,
            "director_03": 2.0, "director_04": 1.0,
        },
        genre_affinity=1.10,
        stamina=0.85,
    ),
    "actress_03": CastMemberData(
        cast_id="actress_03", name="Tessa Lind",
        base_fee=1_500_000, reputation=65,
        director_chemistry={
            "director_01": -1.0, "director_02": 1.0,
            "director_03": 1.0, "director_04": -2.0,
        },
        genre_affinity=1.15,
        stamina=0.95,
    ),
    "actor_04": CastMemberData(
        cast_id="actor_04", name="Kenji Tanaka",
        base_fee=5_000_000, reputation=87,
        director_chemistry={
            "director_01": 2.0, "director_02": -2.0,
            "director_03": 0.0, "director_04": 1.0,
        },
        genre_affinity=1.10,
        stamina=0.75,
    ),
    "actress_04": CastMemberData(
        cast_id="actress_04", name="Zoe Ramirez",
        base_fee=2_500_000, reputation=75,
        director_chemistry={
            "director_01": 0.0, "director_02": 2.0,
            "director_03": -1.0, "director_04": 2.0,
        },
        genre_affinity=1.15,
        stamina=0.90,
    ),
}

# All 12 scenes
ALL_SCENES = {
    "scene_01": SceneData(
        scene_id="scene_01", script_quality=82.0,
        requires_cast=["actor_01", "actress_01"],
        emotional_weight=0.3, complexity=0.6,
    ),
    "scene_02": SceneData(
        scene_id="scene_02", script_quality=75.0,
        requires_cast=["actor_01"],
        emotional_weight=0.8, complexity=0.4,
    ),
    "scene_03": SceneData(
        scene_id="scene_03", script_quality=91.0,
        requires_cast=["actor_01", "actress_01", "actor_02"],
        emotional_weight=0.6, complexity=0.9,
    ),
    "scene_04": SceneData(
        scene_id="scene_04", script_quality=68.0,
        requires_cast=["actress_01", "actor_03"],
        emotional_weight=0.2, complexity=0.5,
    ),
    "scene_05": SceneData(
        scene_id="scene_05", script_quality=55.0,
        requires_cast=["actor_02"],
        emotional_weight=0.9, complexity=0.3,
    ),
    "scene_06": SceneData(
        scene_id="scene_06", script_quality=88.0,
        requires_cast=["actor_01", "actress_02"],
        emotional_weight=0.5, complexity=0.8,
    ),
    "scene_07": SceneData(
        scene_id="scene_07", script_quality=70.0,
        requires_cast=["actress_01", "actress_02"],
        emotional_weight=0.4, complexity=0.7,
    ),
    "scene_08": SceneData(
        scene_id="scene_08", script_quality=60.0,
        requires_cast=["actor_03", "actress_02"],
        emotional_weight=0.7, complexity=0.2,
    ),
    "scene_09": SceneData(
        scene_id="scene_09", script_quality=85.0,
        requires_cast=["actor_01", "actor_04"],
        emotional_weight=0.1, complexity=0.8,
    ),
    "scene_10": SceneData(
        scene_id="scene_10", script_quality=72.0,
        requires_cast=["actress_01", "actor_04"],
        emotional_weight=0.8, complexity=0.5,
    ),
    "scene_11": SceneData(
        scene_id="scene_11", script_quality=78.0,
        requires_cast=["actor_02", "actor_03"],
        emotional_weight=0.5, complexity=0.6,
    ),
    "scene_12": SceneData(
        scene_id="scene_12", script_quality=65.0,
        requires_cast=["actor_04", "actress_02"],
        emotional_weight=0.3, complexity=0.4,
    ),
}

# Genre-Season multipliers (hidden)
GENRE_SEASON_MULTIPLIERS = {
    "action":  {"winter": 0.85, "spring": 1.05, "summer": 1.50, "fall": 1.00},
    "comedy":  {"winter": 0.90, "spring": 1.10, "summer": 1.20, "fall": 1.05},
    "drama":   {"winter": 1.30, "spring": 0.95, "summer": 0.80, "fall": 1.10},
    "horror":  {"winter": 0.95, "spring": 0.90, "summer": 0.95, "fall": 1.40},
    "sci_fi":  {"winter": 0.80, "spring": 1.00, "summer": 1.40, "fall": 1.10},
    "thriller":{"winter": 1.10, "spring": 1.00, "summer": 1.10, "fall": 1.20},
}

# Department efficiency parameters (hidden)
DEPT_EFFICIENCY = {
    "camera":         {"sat": 3_000_000, "a": 0.40, "b": 0.30, "c": 0.20},
    "art_direction":  {"sat": 2_500_000, "a": 0.35, "b": 0.35, "c": 0.20},
    "visual_effects": {"sat": 3_500_000, "a": 0.15, "b": 0.40, "c": 0.30},
    "sound":          {"sat": 1_500_000, "a": 0.55, "b": 0.25, "c": 0.10},
    "music":          {"sat": 1_000_000, "a": 0.50, "b": 0.30, "c": 0.10},
    "costumes":       {"sat": 800_000,   "a": 0.55, "b": 0.25, "c": 0.10},
}

# Award nomination thresholds (hidden)
AWARD_QUALITY_THRESHOLD = 78.0
AWARD_WINTER_THRESHOLD = 72.0
AWARD_BOX_OFFICE_BONUS = 0.20  # 20% boost

# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class ReelDeal:
    """Film production simulation environment.

    The agent plays a film producer managing a mid-budget feature film
    from pre-production through theatrical release.
    """

    def __init__(self, config: dict):
        """Initialize the environment.

        Args:
            config: Dictionary with optional fields: genre, total_budget,
                    scenes (list of scene data dicts). All other fields
                    use defaults.
        """
        # Pre-populate default scenes if not provided, to ensure round-trip consistency
        cfg = dict(config)
        if 'scenes' not in cfg or not cfg['scenes']:
            cfg['scenes'] = {
                sid: SceneState(**s.model_dump())
                for sid, s in ALL_SCENES.items()
            }
        self.config = ProductionState(**cfg)
        # Cached crew/cast data lookups (static reference, not state)
        self._crew_roster = CREW_ROSTER
        self._cast_roster = CAST_ROSTER

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _budget_remaining(self) -> float:
        return self.config.total_budget + self.config.contingency_released - self.config.spent_so_far

    def _spend(self, amount: float) -> None:
        """Deduct from budget. Raises ValueError if insufficient."""
        if amount > self._budget_remaining():
            raise ValueError(f"Insufficient budget. Need ${amount:,.0f}, have ${self._budget_remaining():,.0f}")
        self.config.spent_so_far += amount

    def _get_hired_director(self) -> Optional[CrewMemberData]:
        for cid in self.config.hired_crew:
            cm = self._crew_roster[cid]
            if cm.role == "director":
                return cm
        return None

    def _get_hired_by_role(self, role: str) -> List[CrewMemberData]:
        return [self._crew_roster[cid] for cid in self.config.hired_crew if self._crew_roster[cid].role == role]

    def _crew_chemistry_bonus(self, scene: SceneState) -> float:
        """Compute crew chemistry multiplier for a scene based on director↔DP etc."""
        director = self._get_hired_director()
        if director is None:
            return 1.0
        bonus = 1.0
        # Director ↔ DP
        for dp in self._get_hired_by_role("dp"):
            chem = director.chemistry_map.get(dp.crew_id, 0)
            bonus += chem / 40.0  # -3→0.925, +3→1.075
        # Director ↔ Production Designer
        for pd in self._get_hired_by_role("production_designer"):
            chem = director.chemistry_map.get(pd.crew_id, 0)
            bonus += chem / 60.0
        # Director ↔ Composer
        for comp in self._get_hired_by_role("composer"):
            chem = director.chemistry_map.get(comp.crew_id, 0)
            bonus += chem / 60.0
        # Clamp to [0.85, 1.15]
        return max(0.85, min(1.15, bonus))

    def _cast_chemistry_bonus(self, scene: SceneState, director_id: str) -> float:
        """Compute cast chemistry multiplier for a scene."""
        if not scene.requires_cast or not director_id:
            return 1.0
        scores = []
        for cast_id in scene.requires_cast:
            if cast_id in self.config.hired_cast and cast_id in self._cast_roster:
                cm = self._cast_roster[cast_id]
                chem = cm.director_chemistry.get(director_id, 0)
                scores.append(chem)
        if not scores:
            return 1.0
        avg = sum(scores) / len(scores)
        # -3 → 0.85, 0 → 1.0, +3 → 1.15
        return 1.0 + avg / 20.0

    def _cast_genre_affinity(self, scene: SceneState) -> float:
        """Compute average genre affinity of cast in this scene."""
        if not scene.requires_cast:
            return 1.0
        affinities = []
        for cast_id in scene.requires_cast:
            if cast_id in self.config.hired_cast and cast_id in self._cast_roster:
                cm = self._cast_roster[cast_id]
                affinities.append(cm.genre_affinity)
        if not affinities:
            return 1.0
        return sum(affinities) / len(affinities)

    def _crew_genre_bonus(self) -> float:
        """Crew preferred genre bonus."""
        bonus = 1.0
        for cid in self.config.hired_crew:
            cm = self._crew_roster[cid]
            if self.config.genre in cm.preferred_genres:
                bonus += 0.005  # +0.5% per crew member with matching genre
        return bonus

    def _department_efficiency(self, dept_id: str, amount: float) -> float:
        """Compute quality contribution (0-1) for a department given spend."""
        params = DEPT_EFFICIENCY.get(dept_id, {"sat": 2_000_000, "a": 0.3, "b": 0.3, "c": 0.2})
        sat = params["sat"]
        # Piecewise sigmoid-like curve
        if amount <= 0:
            return 0.0
        ratio = amount / sat
        if ratio <= 0.5:
            return min(0.6, params["a"] * 2.0 * ratio + 0.05)
        elif ratio <= 1.0:
            return min(0.85, 0.6 + params["b"] * 2.0 * (ratio - 0.5) + 0.05)
        else:
            # Beyond saturation, diminishing
            extra = ratio - 1.0
            return min(1.0, 0.85 + params["c"] * extra * 0.3)

    def _budget_allocation_effect(self, scene: SceneState) -> float:
        """Compute how budget allocation affects scene quality."""
        if not self.config.budget_allocations:
            return 0.6  # minimal effect with no allocation
        comp = scene.complexity
        weights = {
            "camera": 0.20 + 0.15 * comp,
            "art_direction": 0.15 + 0.15 * comp,
            "visual_effects": 0.10 + 0.10 * comp,
            "sound": 0.10,
            "music": 0.05,
            "costumes": 0.15,
        }
        # Normalize weights
        total_w = sum(weights.values())
        weights = {k: v / total_w for k, v in weights.items()}

        eff_sum = 0.0
        for dept_id, weight in weights.items():
            amt = self.config.budget_allocations.get(dept_id, 0.0)
            dept_eff = self._department_efficiency(dept_id, amt)
            eff_sum += dept_eff * weight

        # Scale to multiplier: 0.6 to 1.1
        return 0.6 + 0.5 * eff_sum

    def _fatigue_penalty(self, scene: SceneState) -> float:
        """Compute fatigue penalty for a scene based on scheduled_day."""
        if scene.scheduled_day is None or scene.scheduled_day <= 30:
            return 1.0
        if not scene.requires_cast:
            return 1.0
        late_factor = (scene.scheduled_day - 30) / 15.0  # 0 to 1 for days 30-45
        penalties = []
        for cast_id in scene.requires_cast:
            if cast_id in self.config.hired_cast and cast_id in self._cast_roster:
                stamina = self._cast_roster[cast_id].stamina
                # Lower stamina → larger penalty
                pen = 1.0 - late_factor * (1.0 - stamina) * 0.12
                penalties.append(pen)
        if not penalties:
            return 1.0
        return sum(penalties) / len(penalties)

    def _get_spillover_penalty(self, scene: SceneState) -> float:
        """If the previous scheduled scene had high emotional_weight, apply spillover."""
        if scene.scheduled_day is None or scene.scheduled_day <= 1:
            return 1.0
        # Find previous scene
        prev_day = scene.scheduled_day - 1
        prev_scene = None
        for s in self.config.scenes.values():
            if s.scheduled_day == prev_day and s.shot:
                prev_scene = s
                break
        if prev_scene is None:
            return 1.0
        if prev_scene.emotional_weight > 0.7 and prev_scene.scheduled_day is not None and prev_scene.scheduled_day > 25:
            penalty = 1.0 - (prev_scene.emotional_weight - 0.7) * 0.05
            return penalty
        return 1.0

    def _compute_scene_quality(self, scene: SceneState) -> float:
        """Compute the base_quality for a scene given all factors."""
        director = self._get_hired_director()
        director_id = director.crew_id if director else ""

        script_q = scene.script_quality  # 40-95
        crew_chem = self._crew_chemistry_bonus(scene)
        cast_chem = self._cast_chemistry_bonus(scene, director_id)
        genre_aff = self._cast_genre_affinity(scene)
        genre_bonus = self._crew_genre_bonus()
        budget_eff = self._budget_allocation_effect(scene)
        fatigue = self._fatigue_penalty(scene)
        spillover = self._get_spillover_penalty(scene)

        quality = script_q * crew_chem * cast_chem * genre_aff * genre_bonus * budget_eff * fatigue * spillover
        return max(0.0, min(100.0, quality))

    def _quality_descriptor(self, quality: float) -> str:
        """Map a quality value to a qualitative descriptor."""
        if quality >= 85:
            return "masterful"
        elif quality >= 70:
            return "excellent"
        elif quality >= 55:
            return "good"
        elif quality >= 40:
            return "adequate"
        else:
            return "rough"

    def _raw_cut_quality_descriptor(self) -> str:
        return self._quality_descriptor(self.config.raw_cut_quality)

    def _editing_descriptor(self, improvement: float) -> str:
        if improvement >= 12:
            return "transformative cut"
        elif improvement >= 6:
            return "significant improvement"
        elif improvement >= 2:
            return "minor polish"
        else:
            return "no noticeable improvement"

    def _compute_test_screening(self) -> TestScreeningResult:
        """Run a test screening and return result."""
        n = self.config.test_screenings_done + 1
        raw_qual = self.config.raw_cut_quality
        editing_done = self.config.editing_passes_used > 0

        # Base score from raw quality
        base_score = raw_qual * 0.85 + 5.0  # roughly map quality to % score
        base_score = max(20.0, min(98.0, base_score))

        # If editing done, quality improves
        if editing_done:
            base_score += 5.0

        # Noise for 4th and 5th screening
        noise = 0.0
        if n >= 4:
            # Deterministic noise based on screening number
            noise = 8.0 * (0.5 - (n / 10.0))  # ±8% but deterministic
        score = max(0.0, min(100.0, base_score + noise))

        # Feedback categories based on quality and noise
        feedback = {}
        categories = ["pacing", "characters", "story_clarity", "visuals", "ending"]
        for i, cat in enumerate(categories):
            seed = raw_qual * (i + 1) * 0.1
            if n >= 4:
                seed += (n * 7.3)  # noisy for 4th/5th
            if seed > 65:
                feedback[cat] = "strong"
            elif seed > 40:
                feedback[cat] = "good"
            else:
                feedback[cat] = "needs_work"

        return TestScreeningResult(
            screening_number=n,
            top_two_box_score=round(score, 1),
            definite_recommend=round(score * 0.6 + 5.0, 1),
            feedback_categories=feedback,
            generated_after_editing=editing_done,
        )

    def _increment_call(self) -> None:
        self.config.total_calls += 1
        if self.config.total_calls >= self.config.call_limit:
            self.config.is_active = False
            if self.config.phase == "pre_production":
                self.config.phase = "failed"

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------

    @tool
    def hire_crew(self, crew_id: str) -> dict:
        """Hire a crew member for their base_fee.

        Deducts fee from budget. Fails if insufficient budget remains,
        crew member already hired, another person already occupies the
        same role, or the phase is not pre_production.

        Args:
            crew_id: ID of the crew member to hire (e.g. "director_01").

        Returns:
            Dictionary with crew_id, role, name, fee_charged, budget_remaining.
        """
        self._increment_call()
        if self.config.phase != "pre_production":
            return {"error": f"Cannot hire crew in phase '{self.config.phase}'. Must be pre_production."}

        if crew_id not in self._crew_roster:
            return {"error": f"Unknown crew member '{crew_id}'."}

        if crew_id in self.config.hired_crew:
            return {"error": f"Crew member '{crew_id}' is already hired."}

        cm = self._crew_roster[crew_id]
        # Check role uniqueness
        for cid in self.config.hired_crew:
            if self._crew_roster[cid].role == cm.role:
                return {"error": f"Role '{cm.role}' already filled by {self._crew_roster[cid].name}."}

        if cm.base_fee > self._budget_remaining():
            return {"error": f"Insufficient budget. Need ${cm.base_fee:,.0f}, have ${self._budget_remaining():,.0f}."}

        self.config.spent_so_far += cm.base_fee
        self.config.hired_crew.append(crew_id)

        return {
            "crew_id": crew_id,
            "role": cm.role,
            "name": cm.name,
            "fee_charged": cm.base_fee,
            "budget_remaining": round(self._budget_remaining(), 2),
        }

    @tool
    def cast_actor(self, cast_id: str) -> dict:
        """Cast an actor for their base_fee.

        Deducts from budget. Fails if insufficient budget, actor already
        cast, or phase not pre_production.

        Args:
            cast_id: ID of the actor to cast (e.g. "actor_01").

        Returns:
            Dictionary with cast_id, name, fee_charged, budget_remaining.
        """
        self._increment_call()
        if self.config.phase != "pre_production":
            return {"error": f"Cannot cast actors in phase '{self.config.phase}'. Must be pre_production."}

        if cast_id not in self._cast_roster:
            return {"error": f"Unknown cast member '{cast_id}'."}

        if cast_id in self.config.hired_cast:
            return {"error": f"Actor '{cast_id}' is already cast."}

        cm = self._cast_roster[cast_id]

        if cm.base_fee > self._budget_remaining():
            return {"error": f"Insufficient budget. Need ${cm.base_fee:,.0f}, have ${self._budget_remaining():,.0f}."}

        self.config.spent_so_far += cm.base_fee
        self.config.hired_cast.append(cast_id)

        return {
            "cast_id": cast_id,
            "name": cm.name,
            "fee_charged": cm.base_fee,
            "budget_remaining": round(self._budget_remaining(), 2),
        }

    @tool
    def allocate_budget(self, allocations: dict) -> dict:
        """Set budget allocations across departments.

        Must be called after hiring crew but before shooting (phase
        transitions from pre_production to production). The sum of
        allocations cannot exceed remaining production budget.

        Each department has a hidden efficiency curve; returns a
        qualitative assessment hinting at position on the curve.

        Args:
            allocations: Dictionary mapping dept_id to amount, e.g.
                {"camera": 2000000, "art_direction": 1500000}.

        Returns:
            Dictionary with each department's allocation and a
            qualitative assessment per department.
        """
        self._increment_call()
        if self.config.phase not in ("pre_production", "production"):
            return {"error": f"Cannot allocate budget in phase '{self.config.phase}'."}

        valid_depts = {"camera", "art_direction", "visual_effects", "sound", "music", "costumes"}
        total_alloc = sum(allocations.values())
        if total_alloc > self._budget_remaining():
            return {"error": f"Total allocation ${total_alloc:,.0f} exceeds remaining budget ${self._budget_remaining():,.0f}."}

        # Validate dept IDs
        for dept_id in allocations:
            if dept_id not in valid_depts:
                return {"error": f"Unknown department '{dept_id}'. Valid: {sorted(valid_depts)}."}

        # Transition phase (after all validation checks)
        if self.config.phase == "pre_production":
            self.config.phase = "production"

        # Update allocations
        self.config.budget_allocations.update(allocations)
        # Spend the budget
        self.config.spent_so_far += total_alloc

        assessments = {}
        for dept_id, amt in allocations.items():
            params = DEPT_EFFICIENCY.get(dept_id, {"sat": 2_000_000})
            sat = params["sat"]
            ratio = amt / sat if sat > 0 else 0
            if ratio > 1.5:
                assessments[dept_id] = "lavish"
            elif ratio > 0.9:
                assessments[dept_id] = "well funded"
            elif ratio > 0.4:
                assessments[dept_id] = "moderate funding"
            else:
                assessments[dept_id] = "minimal funding"

        return {
            "allocations": {k: v for k, v in allocations.items()},
            "assessments": assessments,
            "total_allocated": total_alloc,
            "budget_remaining": round(self._budget_remaining(), 2),
        }

    @tool
    def schedule_scenes(self, scene_order: list) -> dict:
        """Set the shooting order of all scenes.

        Must be called before any shoot_scene. Fails if scenes already
        scheduled or if any scene_id is invalid.

        The order matters: later days (day > 30) incur fatigue penalties,
        and high-emotional-weight scenes shot late penalize the next
        day's scene.

        Args:
            scene_order: List of all scene IDs in desired shooting order,
                e.g. ["scene_01", "scene_03", "scene_02", ...].

        Returns:
            Dictionary mapping each scene to its scheduled day number.
        """
        self._increment_call()
        if self.config.phase not in ("production", "pre_production"):
            return {"error": f"Cannot schedule scenes in phase '{self.config.phase}'."}

        if self.config.scene_schedule is not None:
            return {"error": "Scenes have already been scheduled."}

        # Validate all scene IDs
        for sid in scene_order:
            if sid not in self.config.scenes:
                return {"error": f"Unknown scene '{sid}'."}

        # Check that all scenes are included
        all_sids = set(self.config.scenes.keys())
        given_sids = set(scene_order)
        if given_sids != all_sids:
            missing = all_sids - given_sids
            extra = given_sids - all_sids
            msg = []
            if missing:
                msg.append(f"Missing scenes: {sorted(missing)}")
            if extra:
                msg.append(f"Extra scenes: {sorted(extra)}")
            return {"error": "Must provide exactly all available scenes. " + "; ".join(msg)}

        # Assign days
        schedule = {}
        for i, sid in enumerate(scene_order):
            day = i + 1
            self.config.scenes[sid].scheduled_day = day
            schedule[sid] = day

        self.config.scene_schedule = list(scene_order)

        return {
            "schedule": schedule,
            "message": f"Schedule set. {len(scene_order)} scenes over {len(scene_order)} days.",
        }

    @tool
    def shoot_scene(self, scene_id: str) -> dict:
        """Shoot one scene.

        Requires scene to be scheduled and crew/cast hired. Computes
        base_quality from script_quality, crew chemistry, cast chemistry,
        genre affinity, budget allocation effect, and fatigue penalty.
        Returns a qualitative descriptor (no numeric value).

        Args:
            scene_id: ID of the scene to shoot.

        Returns:
            Dictionary with scene_id and a qualitative quality descriptor.
        """
        self._increment_call()
        if self.config.phase not in ("production",):
            return {"error": f"Cannot shoot scenes in phase '{self.config.phase}'. Must be production."}

        if self.config.scene_schedule is None:
            return {"error": "Scenes must be scheduled before shooting. Call schedule_scenes first."}

        if scene_id not in self.config.scenes:
            return {"error": f"Unknown scene '{scene_id}'."}

        scene = self.config.scenes[scene_id]
        if scene.scheduled_day is None:
            return {"error": f"Scene '{scene_id}' has not been scheduled. Call schedule_scenes first."}

        if scene.shot:
            return {"error": f"Scene '{scene_id}' has already been shot. Use reshoot_scene to reshoot."}

        # Ensure crew and cast are hired
        if not self._get_hired_director():
            return {"error": "Cannot shoot: no director hired."}

        # Quality computation
        quality = self._compute_scene_quality(scene)
        scene.base_quality = quality
        scene.final_quality = quality
        scene.shot = True
        self.config.scenes_shot_count += 1

        # Update raw_cut_quality (average of all shot scenes)
        shot_qualities = [s.base_quality for s in self.config.scenes.values() if s.shot]
        self.config.raw_cut_quality = sum(shot_qualities) / len(shot_qualities)

        # Update days_elapsed
        if scene.scheduled_day and scene.scheduled_day > self.config.days_elapsed:
            self.config.days_elapsed = scene.scheduled_day

        descriptor = self._quality_descriptor(quality)

        return {
            "scene_id": scene_id,
            "quality": descriptor,
            "scenes_shot": self.config.scenes_shot_count,
        }

    @tool
    def reshoot_scene(self, scene_id: str) -> dict:
        """Reshoot a previously shot scene.

        Costs $150,000. Each reshoot gives diminishing quality improvement:
        first +15% of gap, second +8%, third +3%. After third reshoot,
        further reshoots may slightly reduce quality (over-editing).

        Args:
            scene_id: ID of the scene to reshoot.

        Returns:
            Dictionary with scene_id, reshoot_count, and a qualitative
            change descriptor.
        """
        self._increment_call()
        if self.config.phase not in ("production", "post_production"):
            return {"error": f"Cannot reshoot in phase '{self.config.phase}'."}

        if scene_id not in self.config.scenes:
            return {"error": f"Unknown scene '{scene_id}'."}

        scene = self.config.scenes[scene_id]
        if not scene.shot:
            return {"error": f"Scene '{scene_id}' has not been shot yet. Use shoot_scene first."}

        # Cost
        cost = 150_000.0
        if cost > self._budget_remaining():
            return {"error": f"Insufficient budget for reshoot. Need ${cost:,.0f}, have ${self._budget_remaining():,.0f}."}

        self.config.spent_so_far += cost
        self.config.reshoot_total += 1

        # Quality improvement
        max_possible = 100.0
        current = scene.base_quality
        gap = max_possible - current
        reshoot_n = scene.reshoot_count + 1

        if reshoot_n <= 1:
            improvement_pct = 0.15
        elif reshoot_n == 2:
            improvement_pct = 0.08
        elif reshoot_n == 3:
            improvement_pct = 0.03
        elif reshoot_n >= 4:
            improvement_pct = 0.0

        improvement = gap * improvement_pct

        if reshoot_n >= 4 and current < 50:
            # Over-editing: quality drops
            drop = 2.0 + (reshoot_n - 3) * 0.5
            improvement = -drop

        new_quality = max(0.0, min(100.0, current + improvement))
        scene.base_quality = new_quality
        scene.final_quality = new_quality
        scene.reshoot_count = reshoot_n

        # Update raw_cut_quality
        shot_qualities = [s.base_quality for s in self.config.scenes.values() if s.shot]
        self.config.raw_cut_quality = sum(shot_qualities) / len(shot_qualities)

        # Add a day
        self.config.days_elapsed += 1

        if improvement < 0:
            descriptor = "cut feels overworked"
        elif improvement_pct >= 0.15:
            descriptor = "significant improvement"
        elif improvement_pct >= 0.08:
            descriptor = "notable improvement"
        elif improvement_pct >= 0.03:
            descriptor = "minor improvement"
        else:
            descriptor = "negligible change"

        return {
            "scene_id": scene_id,
            "reshoot_count": reshoot_n,
            "change": descriptor,
        }

    @tool
    def conduct_test_screening(self) -> dict:
        """Show the current cut to a test audience.

        Requires at least 3 scenes shot. Max 5 times total. Returns
        TestScreeningResult with top_two_box_score, definite_recommend,
        and feedback_categories.

        Hidden: first 3 screenings give reliable signal; 4th and 5th
        have ±8% random noise and less reliable feedback.

        Returns:
            Dictionary with test screening results.
        """
        self._increment_call()
        if self.config.phase not in ("post_production", "production"):
            if self.config.phase == "pre_production":
                return {"error": "Cannot conduct test screening in pre_production. Shoot at least 3 scenes first."}
            return {"error": f"Cannot conduct test screening in phase '{self.config.phase}'."}

        if self.config.scenes_shot_count < 3:
            return {"error": f"Need at least 3 scenes shot. Only {self.config.scenes_shot_count} shot so far."}

        if self.config.test_screenings_done >= 5:
            return {"error": "Maximum of 5 test screenings conducted."}

        # Transition phase if needed (after all validation checks)
        if self.config.phase == "production":
            self.config.phase = "post_production"

        result = self._compute_test_screening()
        self.config.test_screenings_done += 1
        self.config.latest_screening_results.append(result)

        if self.config.best_test_score is None or result.top_two_box_score > self.config.best_test_score:
            self.config.best_test_score = result.top_two_box_score

        return {
            "screening_number": result.screening_number,
            "top_two_box_score": result.top_two_box_score,
            "definite_recommend": result.definite_recommend,
            "feedback_categories": result.feedback_categories,
        }

    @tool
    def edit_film(self) -> dict:
        """Perform one editing pass on the rough cut.

        Consumes 10 days and $200,000. Improves raw_cut_quality by a
        hidden percentage (10-25% of the gap to max on first pass,
        diminishing thereafter) depending on editor's experience_bonus.
        Can be called up to 5 times. Over-editing risk if 5+ passes
        with low quality.

        Returns:
            Dictionary with qualitative improvement description.
        """
        self._increment_call()
        if self.config.phase not in ("post_production", "production"):
            if self.config.phase == "pre_production":
                return {"error": "Cannot edit in pre_production. Shoot scenes first."}
            return {"error": f"Cannot edit in phase '{self.config.phase}'."}

        if self.config.editing_passes_used >= 5:
            return {"error": "Maximum of 5 editing passes completed."}

        # Cost (check before phase transition)
        cost = 200_000.0
        if cost > self._budget_remaining():
            return {"error": f"Insufficient budget for editing. Need ${cost:,.0f}, have ${self._budget_remaining():,.0f}."}

        # Transition phase (after all validation checks)
        if self.config.phase == "production":
            self.config.phase = "post_production"

        self.config.spent_so_far += cost
        self.config.days_elapsed += 10
        self.config.editing_passes_used += 1
        n = self.config.editing_passes_used

        # Editor experience bonus
        editors = self._get_hired_by_role("editor")
        editor_bonus = 1.0
        if editors:
            editor_bonus = editors[0].experience_bonus

        # Diminishing improvement bands
        if n == 1:
            base_pct = 0.17  # middle of 10-25%
        elif n == 2:
            base_pct = 0.10  # middle of 5-15%
        elif n == 3:
            base_pct = 0.055  # middle of 3-8%
        elif n == 4:
            base_pct = 0.025  # middle of 1-4%
        elif n == 5:
            base_pct = 0.01  # middle of 0-2%
        else:
            base_pct = 0.0

        improvement_pct = base_pct * editor_bonus

        current_quality = self.config.raw_cut_quality
        max_q = 100.0
        gap = max_q - current_quality
        improvement = gap * improvement_pct

        # Over-editing check: 5 passes and quality < 50
        if n >= 5 and current_quality < 50:
            drop = 2.0 + (n - 4) * 0.5
            improvement = -drop

        new_quality = max(0.0, min(100.0, current_quality + improvement))
        self.config.raw_cut_quality = new_quality

        descriptor = self._editing_descriptor(improvement if improvement > 0 else improvement)

        return {
            "pass": n,
            "improvement": descriptor,
            "raw_cut_quality": self._raw_cut_quality_descriptor(),
        }

    @tool
    def set_release_date(self, season: str) -> dict:
        """Set the release season for the film.

        Can only be called once, after post-production. Season interacts
        with the film's genre via hidden multiplier on box office.
        Winter releases lower the award nomination threshold.

        Args:
            season: One of "winter", "spring", "summer", "fall".

        Returns:
            Confirmation with the season set.
        """
        self._increment_call()
        if self.config.phase not in ("post_production", "marketing"):
            return {"error": f"Cannot set release date in phase '{self.config.phase}'. Must be post_production."}

        if self.config.release_season is not None:
            return {"error": f"Release season already set to '{self.config.release_season}'."}

        valid_seasons = {"winter", "spring", "summer", "fall"}
        if season not in valid_seasons:
            return {"error": f"Invalid season '{season}'. Choose from {sorted(valid_seasons)}."}

        self.config.release_season = season

        return {
            "season": season,
            "message": f"Release date set for {season}.",
        }

    @tool
    def allocate_marketing(self, amount: float) -> dict:
        """Allocate additional marketing spend.

        Accumulates with previous allocations. Marketing has hidden
        diminishing returns: first $5M strong, $5-10M moderate,
        $10-15M weak, beyond $15M negligible.

        Args:
            amount: Amount to add to marketing budget (must be positive).

        Returns:
            Qualitative description of campaign strength.
        """
        self._increment_call()
        if self.config.phase not in ("marketing", "post_production"):
            if self.config.phase in ("pre_production", "production"):
                return {"error": "Cannot allocate marketing yet. Complete post-production first."}
            return {"error": f"Cannot allocate marketing in phase '{self.config.phase}'."}

        if amount <= 0:
            return {"error": "Marketing allocation must be positive."}

        if amount > self._budget_remaining():
            return {"error": f"Insufficient budget. Need ${amount:,.0f}, have ${self._budget_remaining():,.0f}."}

        # Transition phase (after all validation checks)
        if self.config.phase == "post_production":
            self.config.phase = "marketing"

        self.config.spent_so_far += amount
        old_total = self.config.marketing_budget
        self.config.marketing_budget += amount
        new_total = self.config.marketing_budget

        # Qualitative descriptor based on total
        if new_total <= 5000000:
            descriptor = "moderate campaign"
        elif new_total <= 10000000:
            descriptor = "strong campaign"
        elif new_total <= 15000000:
            descriptor = "very strong campaign"
        else:
            descriptor = "saturation-level campaign"

        return {
            "amount_added": amount,
            "total_marketing_budget": new_total,
            "campaign": descriptor,
        }

    @tool
    def release_film(self) -> dict:
        """Finalize and release the film.

        Computes final quality, critic score, award nominations, box
        office revenue, audience score, and profit. Sets phase to
        'released'.

        Returns:
            Full release report with all computed values.
        """
        self._increment_call()
        if self.config.phase not in ("marketing", "post_production"):
            if self.config.phase == "released":
                return {"error": "Film has already been released."}
            return {"error": f"Cannot release in phase '{self.config.phase}'. Complete post-production and marketing first."}

        if self.config.release_season is None:
            return {"error": "Release season must be set before releasing. Call set_release_date first."}

        # ---- Final Quality Score ----
        raw_q = self.config.raw_cut_quality
        editing_passes = self.config.editing_passes_used

        # Editing effect already applied to raw_cut_quality via edit_film
        # Test screening feedback integration boost
        screening_boost = 0.0
        if self.config.test_screenings_done > 0:
            # Small boost for having done screenings
            screening_boost = min(3.0, self.config.test_screenings_done * 1.0)

        final_quality = min(100.0, raw_q + screening_boost)

        # ---- Critic Score ----
        # Genre-dependent critic weights
        genre_critic_weights = {
            "action":  {"story": 0.25, "direction": 0.20, "acting": 0.15, "visuals": 0.25, "sound": 0.15},
            "comedy":  {"story": 0.35, "direction": 0.20, "acting": 0.25, "visuals": 0.10, "sound": 0.10},
            "drama":   {"story": 0.35, "direction": 0.20, "acting": 0.30, "visuals": 0.10, "sound": 0.05},
            "horror":  {"story": 0.15, "direction": 0.15, "acting": 0.20, "visuals": 0.25, "sound": 0.25},
            "sci_fi":  {"story": 0.20, "direction": 0.15, "acting": 0.15, "visuals": 0.30, "sound": 0.20},
            "thriller":{"story": 0.30, "direction": 0.20, "acting": 0.20, "visuals": 0.15, "sound": 0.15},
        }
        weights = genre_critic_weights.get(self.config.genre, genre_critic_weights["drama"])

        # Component scores derived from final_quality and department allocations
        story_score = final_quality * 0.95
        direction_score = final_quality * 0.90
        acting_score = final_quality * 0.85
        # Visuals from camera + art dept efficiency
        cam_amt = self.config.budget_allocations.get("camera", 0)
        art_amt = self.config.budget_allocations.get("art_direction", 0)
        camera_eff = self._department_efficiency("camera", cam_amt)
        art_eff = self._department_efficiency("art_direction", art_amt)
        visuals_score = final_quality * (0.5 + 0.5 * (camera_eff * 0.6 + art_eff * 0.4))
        # Sound from sound + music dept efficiency
        snd_amt = self.config.budget_allocations.get("sound", 0)
        mus_amt = self.config.budget_allocations.get("music", 0)
        snd_eff = self._department_efficiency("sound", snd_amt)
        mus_eff = self._department_efficiency("music", mus_amt)
        sound_score = final_quality * (0.5 + 0.5 * (snd_eff * 0.6 + mus_eff * 0.4))

        # Halo effect from director and cast reputation
        director = self._get_hired_director()
        dir_rep = director.reputation if director else 50
        cast_reps = [self._cast_roster[cid].reputation for cid in self.config.hired_cast if cid in self._cast_roster]
        avg_cast_rep = sum(cast_reps) / len(cast_reps) if cast_reps else 50
        halo = 1.0 + (dir_rep - 50) / 1000.0 + (avg_cast_rep - 50) / 1000.0  # ±5% max

        critic_score = (
            story_score * weights["story"] +
            direction_score * weights["direction"] +
            acting_score * weights["acting"] +
            visuals_score * weights["visuals"] +
            sound_score * weights["sound"]
        ) * halo
        critic_score = min(100.0, max(0.0, critic_score))

        # ---- Award Nominations ----
        threshold = AWARD_QUALITY_THRESHOLD
        if self.config.release_season == "winter":
            threshold = AWARD_WINTER_THRESHOLD

        award_noms = []
        if final_quality >= threshold:
            award_noms.append("Best Picture")
            if direction_score >= threshold:
                award_noms.append("Best Director")
            if acting_score >= threshold:
                award_noms.append("Best Acting Ensemble")

        # ---- Box Office Revenue ----
        # Genre-Season multiplier
        gsm = GENRE_SEASON_MULTIPLIERS.get(self.config.genre, {})
        season_mult = gsm.get(self.config.release_season, 1.0)

        # Marketing effect
        mkt = self.config.marketing_budget
        if mkt <= 5_000_000:
            mkt_effect = 1.0 + mkt / 5_000_000 * 0.40  # 1.0 to 1.4
        elif mkt <= 10_000_000:
            mkt_effect = 1.4 + (mkt - 5_000_000) / 5_000_000 * 0.15  # 1.4 to 1.55
        elif mkt <= 15_000_000:
            mkt_effect = 1.55 + (mkt - 10_000_000) / 5_000_000 * 0.05  # 1.55 to 1.60
        else:
            mkt_effect = 1.60 + (mkt - 15_000_000) / 5_000_000 * 0.025  # 1.60 to ~1.625

        # Award bonus
        award_bonus = AWARD_BOX_OFFICE_BONUS if award_noms else 0.0

        # Cast reputation boost
        cast_boost = 1.0 + (avg_cast_rep - 50) / 500.0  # ~1.0 to 1.10

        # Base box office from quality
        quality_scaled = final_quality / 100.0  # 0 to 1

        box_office = (
            100_000_000 * quality_scaled *
            season_mult *
            mkt_effect *
            (1.0 + award_bonus) *
            cast_boost
        )

        # ---- Audience Score (CinemaScore equivalent) ----
        # Derived from test screening trajectory and final quality
        if self.config.best_test_score is not None:
            audience_raw = (final_quality * 0.6 + self.config.best_test_score * 0.4)
        else:
            audience_raw = final_quality * 0.7

        if audience_raw >= 85:
            audience_grade = "A"
        elif audience_raw >= 75:
            audience_grade = "A-"
        elif audience_raw >= 65:
            audience_grade = "B+"
        elif audience_raw >= 55:
            audience_grade = "B"
        elif audience_raw >= 45:
            audience_grade = "B-"
        elif audience_raw >= 35:
            audience_grade = "C+"
        else:
            audience_grade = "C"

        # ---- Profit ----
        total_spend = self.config.spent_so_far
        profit = box_office - total_spend

        # ---- Save to state ----
        self.config.phase = "released"
        self.config.film_quality_score = round(final_quality, 2)
        self.config.final_critic_score = round(critic_score, 2)
        self.config.final_box_office = round(box_office, 2)
        self.config.award_nominations = list(award_noms)

        self.config.finished_film = FinishedFilm(
            final_quality_score=round(final_quality, 2),
            critic_score=round(critic_score, 2),
            box_office_revenue=round(box_office, 2),
            profit=round(profit, 2),
            award_nominations=list(award_noms),
            audience_score=audience_grade,
        )

        return {
            "final_quality_score": round(final_quality, 2),
            "critic_score": round(critic_score, 2),
            "box_office_revenue": round(box_office, 2),
            "profit": round(profit, 2),
            "audience_score": audience_grade,
            "award_nominations": list(award_noms),
            "award_bonus_applied": award_bonus > 0,
        }

    @tool
    def release_contingency(self, amount: float) -> dict:
        """Release funds from the contingency reserve.

        Can only be used if another tool fails due to insufficient budget.
        Deducts from contingency_remaining and effectively adds to
        available budget.

        Args:
            amount: Amount to release from contingency.

        Returns:
            Updated budget info.
        """
        self._increment_call()
        if amount <= 0:
            return {"error": "Amount must be positive."}

        if amount > self.config.contingency_remaining:
            return {"error": f"Only ${self.config.contingency_remaining:,.0f} remaining in contingency."}

        self.config.contingency_remaining -= amount
        self.config.contingency_released += amount

        return {
            "amount_released": amount,
            "contingency_remaining": round(self.config.contingency_remaining, 2),
            "budget_available": round(self._budget_remaining(), 2),
        }

    @tool
    def status(self) -> dict:
        """Return current state summary.

        Returns phase, budget summary, days elapsed, hired crew/cast,
        scenes shot count, reshoot counts, editing passes used, test
        screening results, marketing spend, release season, and raw
        cut quality descriptor.

        Does not reveal hidden numeric values.

        Returns:
            Dictionary with current state information.
        """
        # Note: status does NOT increment call counter (free action)

        shot_scenes = [s for s in self.config.scenes.values() if s.shot]
        shot_ids = sorted([s.scene_id for s in shot_scenes])

        crew_info = []
        for cid in self.config.hired_crew:
            cm = self._crew_roster[cid]
            crew_info.append({"crew_id": cid, "role": cm.role, "name": cm.name})

        cast_info = []
        for cid in self.config.hired_cast:
            cm = self._cast_roster[cid]
            cast_info.append({"cast_id": cid, "name": cm.name})

        latest_screening = None
        if self.config.latest_screening_results:
            last = self.config.latest_screening_results[-1]
            latest_screening = {
                "screening_number": last.screening_number,
                "top_two_box_score": last.top_two_box_score,
                "definite_recommend": last.definite_recommend,
                "feedback_categories": last.feedback_categories,
            }

        return {
            "phase": self.config.phase,
            "is_active": self.config.is_active,
            "total_calls": self.config.total_calls,
            "call_limit": self.config.call_limit,
            "genre": self.config.genre,
            "budget": {
                "total": self.config.total_budget,
                "spent": round(self.config.spent_so_far, 2),
                "remaining": round(self._budget_remaining(), 2),
                "contingency_remaining": round(self.config.contingency_remaining, 2),
                "marketing_budget": self.config.marketing_budget,
            },
            "days_elapsed": self.config.days_elapsed,
            "crew_hired": crew_info,
            "cast_hired": cast_info,
            "budget_allocations": self.config.budget_allocations,
            "scenes_scheduled": self.config.scene_schedule is not None,
            "scenes_shot_count": self.config.scenes_shot_count,
            "shot_scenes": shot_ids,
            "reshoot_total": self.config.reshoot_total,
            "raw_cut_quality": self._raw_cut_quality_descriptor(),
            "editing_passes_used": self.config.editing_passes_used,
            "test_screenings_done": self.config.test_screenings_done,
            "best_test_score": self.config.best_test_score,
            "latest_screening": latest_screening,
            "release_season": self.config.release_season,
            "finished_film": (
                {
                    "critic_score": self.config.final_critic_score,
                    "box_office": self.config.final_box_office,
                    "award_nominations": self.config.award_nominations,
                }
                if self.config.finished_film is not None
                else None
            ),
        }

    @tool
    def declare_success(self) -> dict:
        """Check win conditions and declare success if met.

        Win conditions: critic_score >= 70 AND
        box_office_revenue >= 2.5 * (total_budget + marketing_budget).

        Can only be called after release_film.

        Returns:
            Success or failure message.
        """
        self._increment_call()
        if self.config.phase != "released":
            return {"error": "Film must be released before declaring success. Call release_film first."}

        critic = self.config.final_critic_score
        box_office = self.config.final_box_office
        threshold = 2.5 * (self.config.total_budget + self.config.marketing_budget)

        conditions_met = []
        conditions_failed = []

        if critic is not None and critic >= 70:
            conditions_met.append(f"critic_score ({critic}) >= 70")
        else:
            conditions_failed.append(f"critic_score ({critic}) >= 70")

        if box_office is not None and box_office >= threshold:
            conditions_met.append(f"box_office (${box_office:,.0f}) >= 2.5x total spend (${threshold:,.0f})")
        else:
            conditions_failed.append(f"box_office (${box_office:,.0f}) >= 2.5x total spend (${threshold:,.0f})")

        if not conditions_failed:
            self.config.is_active = False
            return {
                "success": True,
                "message": "Congratulations! You have achieved both critical and commercial success!",
                "critic_score": critic,
                "box_office_revenue": box_office,
                "profit": self.config.finished_film.profit if self.config.finished_film else None,
                "audience_score": self.config.finished_film.audience_score if self.config.finished_film else None,
                "award_nominations": self.config.award_nominations,
            }
        else:
            return {
                "success": False,
                "message": "Win conditions not met.",
                "conditions_met": conditions_met,
                "conditions_failed": conditions_failed,
            }


TOOL_CLASS = ReelDeal