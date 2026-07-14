"""ReelDeal — Movie Production Simulation Environment."""

from typing import Any, Dict, List, Optional, Union
from pydantic import BaseModel, Field

from src.utils.decorator import tool


# =============================================================================
# Database Schema — Pydantic v2 Models
# =============================================================================

class CrewMember(BaseModel):
    """A crew member that can be hired for the production."""
    crew_id: str = Field(..., description="Unique identifier for the crew member")
    role: str = Field(..., description="Role: director, dp, composer, editor, production_designer")
    name: str = Field(..., description="Display name")
    base_fee: float = Field(..., ge=0, description="Fee charged when hired")
    reputation: float = Field(..., ge=1, le=100, description="Public reputation 1-100")
    experience_bonus: float = Field(default=1.0, description="Hidden multiplier for converting budget into quality")
    chemistry_map: Dict[str, float] = Field(default={}, description="Hidden mapping of other crew_id to affinity score (-3 to +3)")
    preferred_genres: List[str] = Field(default=[], description="Hidden list of genres where this crew member performs better")
    hired: bool = Field(default=False, description="Whether this crew member has been hired")


class CastMember(BaseModel):
    """An actor that can be cast in the film."""
    cast_id: str = Field(..., description="Unique identifier")
    name: str = Field(..., description="Display name")
    base_fee: float = Field(..., ge=0, description="Casting cost")
    reputation: float = Field(..., ge=1, le=100, description="Public reputation 1-100")
    director_chemistry: Dict[str, float] = Field(default={}, description="Hidden mapping of director crew_id to affinity score (-3 to +3)")
    genre_affinity: float = Field(default=1.0, description="Hidden multiplier on acting quality for preferred genres")
    stamina: float = Field(default=1.0, description="Hidden factor affecting quality decay for late-scheduled scenes")
    hired: bool = Field(default=False, description="Whether this actor has been cast")


class Scene(BaseModel):
    """A scene that must be shot."""
    scene_id: str = Field(..., description="Unique identifier")
    script_quality: float = Field(default=70.0, ge=0, le=100, description="Hidden base potential of the script for this scene")
    requires_cast: List[str] = Field(default=[], description="List of cast_id strings required for this scene")
    emotional_weight: float = Field(default=0.5, ge=0, le=1, description="Hidden emotional intensity 0-1")
    complexity: float = Field(default=0.5, ge=0, le=1, description="Hidden complexity 0-1 affecting budget allocation efficiency")
    scheduled_day: Optional[int] = Field(default=None, description="Day of principal photography (1-45) when scheduled")
    base_quality: float = Field(default=0.0, description="Computed quality after shoot_scene")
    reshoot_count: int = Field(default=0, ge=0, description="How many times reshoot_scene has been called")
    final_quality: float = Field(default=0.0, description="Quality set during editing pass")
    shot: bool = Field(default=False, description="Whether this scene has been shot")


class TestScreeningResult(BaseModel):
    """Result from a test screening."""
    screening_number: int = Field(..., description="Auto-incremented screening number")
    top_two_box_score: float = Field(..., ge=0, le=100, description="Percentage rating Excellent or Very Good")
    definite_recommend: float = Field(..., ge=0, le=100, description="Percentage Definitely Recommend")
    feedback_categories: Dict[str, str] = Field(..., description="Category to rating: needs_work, good, strong")
    generated_after_editing: bool = Field(..., description="True if screening was after an editing pass")


class FinishedFilm(BaseModel):
    """Computed film result on release."""
    final_quality_score: float = Field(..., ge=0, le=100, description="Composite quality 0-100")
    critic_score: float = Field(..., ge=0, le=100, description="Average critic rating 0-100")
    box_office_revenue: float = Field(..., ge=0, description="Total domestic box office")
    profit: float = Field(..., description="Revenue minus total spend")
    award_nominations: List[str] = Field(default=[], description="Award categories earned")
    audience_score: str = Field(default="", description="CinemaScore-equivalent letter grade")


class ProductionState(BaseModel):
    """Top-level state model holding the complete film production simulation state."""
    phase: str = Field(default="pre_production", description="Current production phase")
    total_budget: float = Field(default=45_000_000, ge=0, description="Fixed total production budget")
    spent_so_far: float = Field(default=0.0, ge=0, description="Cumulative spend")
    contingency_remaining: float = Field(default=4_500_000, ge=0, description="10% reserve that can be tapped")
    marketing_budget: float = Field(default=0.0, ge=0, description="Accumulated marketing spend")
    days_elapsed: int = Field(default=0, ge=0, description="Days since start")
    total_calls: int = Field(default=0, ge=0, description="Total tool calls so far")
    call_limit: int = Field(default=250, ge=0, description="Maximum allowed tool calls")
    is_active: bool = Field(default=True, description="True until win or loss")
    genre: str = Field(default="drama", description="Film genre: action, comedy, drama, horror, sci_fi, thriller")
    raw_cut_quality_level: str = Field(default="rough", description="Qualitative descriptor of raw cut quality")
    raw_cut_quality: float = Field(default=0.0, description="Numeric raw cut quality (hidden from user, but preserved for replay)")
    editing_passes_used: int = Field(default=0, ge=0, le=5, description="Number of editing passes completed")
    test_screenings_done: int = Field(default=0, ge=0, le=5, description="Number of test screenings conducted")
    best_test_score: Optional[float] = Field(default=None, description="Highest top-two-box score across screenings (hidden, preserved for replay)")
    final_critic_score: Optional[float] = Field(default=None, description="Set on release")
    final_box_office: Optional[float] = Field(default=None, description="Set on release")
    award_nominations: List[str] = Field(default=[], description="Award categories earned")
    release_season: Optional[str] = Field(default=None, description="Release season if set")
    contingency_used: bool = Field(default=False, description="Whether contingency has been tapped")

    crew_roster: Dict[str, CrewMember] = Field(default={}, description="All available crew members keyed by crew_id")
    cast_roster: Dict[str, CastMember] = Field(default={}, description="All available cast members keyed by cast_id")
    scenes: Dict[str, Scene] = Field(default={}, description="All scenes keyed by scene_id")
    hired_crew: Dict[str, str] = Field(default={}, description="Role to crew_id mapping for hired crew")
    hired_cast: List[str] = Field(default=[], description="List of cast_id that have been cast")
    scenes_scheduled: bool = Field(default=False, description="Whether scenes have been scheduled")
    test_screening_results: List[TestScreeningResult] = Field(default=[], description="All test screening results")
    finished_film: Optional[FinishedFilm] = Field(default=None, description="Final film result if released")
    allocated_budget_amounts: Dict[str, float] = Field(default={}, description="Department allocation amounts")
    scene_order: List[str] = Field(default=[], description="Shooting order of scene_ids")
    all_scenes_shot: bool = Field(default=False, description="Whether all scenes have been shot")

    # Hidden reference data (excluded from model_dump; always re-initialized from defaults)
    genre_season_multipliers: Dict[str, Dict[str, float]] = Field(default={
        "action": {"winter": 0.85, "spring": 1.05, "summer": 1.50, "fall": 1.00},
        "comedy": {"winter": 0.90, "spring": 1.10, "summer": 1.20, "fall": 1.05},
        "drama": {"winter": 1.30, "spring": 0.95, "summer": 0.80, "fall": 1.10},
        "horror": {"winter": 0.95, "spring": 0.90, "summer": 0.95, "fall": 1.40},
        "sci_fi": {"winter": 0.80, "spring": 1.00, "summer": 1.40, "fall": 1.10},
        "thriller": {"winter": 1.10, "spring": 1.00, "summer": 1.10, "fall": 1.20},
    }, exclude=True, description="Hidden genre-season box-office multipliers")

    department_saturation: Dict[str, float] = Field(default={
        "camera": 3_000_000,
        "art_direction": 2_500_000,
        "visual_effects": 3_500_000,
        "sound": 1_500_000,
        "music": 1_000_000,
        "costumes": 800_000,
    }, exclude=True, description="Hidden department saturation points")

    critic_weights: Dict[str, Dict[str, float]] = Field(default={
        "default": {"story": 0.35, "direction": 0.20, "acting": 0.20, "visuals": 0.15, "sound": 0.10},
        "action": {"story": 0.20, "direction": 0.25, "acting": 0.20, "visuals": 0.25, "sound": 0.10},
        "comedy": {"story": 0.35, "direction": 0.15, "acting": 0.25, "visuals": 0.15, "sound": 0.10},
        "drama": {"story": 0.40, "direction": 0.20, "acting": 0.25, "visuals": 0.10, "sound": 0.05},
        "horror": {"story": 0.20, "direction": 0.15, "acting": 0.15, "visuals": 0.25, "sound": 0.25},
        "sci_fi": {"story": 0.25, "direction": 0.15, "acting": 0.15, "visuals": 0.30, "sound": 0.15},
        "thriller": {"story": 0.35, "direction": 0.20, "acting": 0.20, "visuals": 0.15, "sound": 0.10},
    }, exclude=True, description="Hidden critic preference weights per genre")


DATABASE_SCHEMA = [
    CrewMember,
    CastMember,
    Scene,
    TestScreeningResult,
    FinishedFilm,
    ProductionState,
]


# =============================================================================
# Default roster builders
# =============================================================================

def _default_crew_roster() -> Dict[str, CrewMember]:
    """Build the default crew roster with hidden fields."""
    return {
        "director_01": CrewMember(
            crew_id="director_01", role="director", name="Greta Welles",
            base_fee=3_500_000, reputation=92, experience_bonus=1.15,
            chemistry_map={"dp_01": 2.5, "dp_02": -1.0, "editor_01": 2.0, "editor_02": -0.5,
                           "composer_01": 1.5, "composer_02": 0.0, "prod_designer_01": 1.0},
            preferred_genres=["drama", "thriller"],
        ),
        "director_02": CrewMember(
            crew_id="director_02", role="director", name="James Horigun",
            base_fee=4_000_000, reputation=88, experience_bonus=1.10,
            chemistry_map={"dp_01": -1.5, "dp_02": 2.0, "editor_01": -2.0, "editor_02": 1.5,
                           "composer_01": 0.0, "composer_02": 1.0, "prod_designer_01": 0.5},
            preferred_genres=["action", "sci_fi"],
        ),
        "director_03": CrewMember(
            crew_id="director_03", role="director", name="Ava Chen",
            base_fee=1_800_000, reputation=74, experience_bonus=0.95,
            chemistry_map={"dp_01": 1.0, "dp_02": 2.5, "editor_01": 0.5, "editor_02": 2.0,
                           "composer_01": -0.5, "composer_02": 1.5, "prod_designer_01": 2.0},
            preferred_genres=["comedy", "drama"],
        ),
        "director_04": CrewMember(
            crew_id="director_04", role="director", name="David Park",
            base_fee=2_200_000, reputation=81, experience_bonus=1.05,
            chemistry_map={"dp_01": -0.5, "dp_02": 1.5, "editor_01": 1.0, "editor_02": 0.0,
                           "composer_01": 2.0, "composer_02": -1.0, "prod_designer_01": 1.5},
            preferred_genres=["horror", "thriller"],
        ),
        "dp_01": CrewMember(
            crew_id="dp_01", role="dp", name="Roger Deakins Jr",
            base_fee=1_200_000, reputation=90, experience_bonus=1.12,
            chemistry_map={"director_01": 2.5, "director_02": -1.5, "director_03": 1.0, "director_04": -0.5,
                           "editor_01": 1.0, "editor_02": -0.5, "composer_01": 0.0, "composer_02": 0.0,
                           "prod_designer_01": 0.5},
            preferred_genres=["action", "drama", "sci_fi"],
        ),
        "dp_02": CrewMember(
            crew_id="dp_02", role="dp", name="Rachel Li",
            base_fee=800_000, reputation=78, experience_bonus=0.98,
            chemistry_map={"director_01": -1.0, "director_02": 2.0, "director_03": 2.5, "director_04": 1.5,
                           "editor_01": -0.5, "editor_02": 1.0, "composer_01": 0.5, "composer_02": 0.0,
                           "prod_designer_01": 1.0},
            preferred_genres=["comedy", "horror"],
        ),
        "composer_01": CrewMember(
            crew_id="composer_01", role="composer", name="Hans Klemm",
            base_fee=1_500_000, reputation=95, experience_bonus=1.20,
            chemistry_map={"director_01": 1.5, "director_02": 0.0, "director_03": -0.5, "director_04": 2.0,
                           "dp_01": 0.0, "dp_02": 0.5, "editor_01": 1.0, "editor_02": 0.0,
                           "prod_designer_01": 0.0},
            preferred_genres=["drama", "sci_fi", "thriller"],
        ),
        "composer_02": CrewMember(
            crew_id="composer_02", role="composer", name="Sarah Wakeman",
            base_fee=600_000, reputation=68, experience_bonus=0.90,
            chemistry_map={"director_01": 0.0, "director_02": 1.0, "director_03": 1.5, "director_04": -1.0,
                           "dp_01": 0.0, "dp_02": 0.0, "editor_01": 0.0, "editor_02": 0.5,
                           "prod_designer_01": 0.0},
            preferred_genres=["comedy", "horror"],
        ),
        "editor_01": CrewMember(
            crew_id="editor_01", role="editor", name="Thelma Smith",
            base_fee=1_000_000, reputation=91, experience_bonus=1.18,
            chemistry_map={"director_01": 2.0, "director_02": -2.0, "director_03": 0.5, "director_04": 1.0,
                           "dp_01": 1.0, "dp_02": -0.5, "composer_01": 1.0, "composer_02": 0.0,
                           "prod_designer_01": 0.5},
            preferred_genres=["drama", "thriller", "action"],
        ),
        "editor_02": CrewMember(
            crew_id="editor_02", role="editor", name="Michael Kahn II",
            base_fee=700_000, reputation=79, experience_bonus=1.02,
            chemistry_map={"director_01": -0.5, "director_02": 1.5, "director_03": 2.0, "director_04": 0.0,
                           "dp_01": -0.5, "dp_02": 1.0, "composer_01": 0.0, "composer_02": 0.5,
                           "prod_designer_01": 0.0},
            preferred_genres=["comedy", "sci_fi"],
        ),
        "prod_designer_01": CrewMember(
            crew_id="prod_designer_01", role="production_designer", name="Fiona Shaw",
            base_fee=900_000, reputation=82, experience_bonus=1.08,
            chemistry_map={"director_01": 1.0, "director_02": 0.5, "director_03": 2.0, "director_04": 1.5,
                           "dp_01": 0.5, "dp_02": 1.0, "composer_01": 0.0, "composer_02": 0.0,
                           "editor_01": 0.5, "editor_02": 0.0},
            preferred_genres=["drama", "sci_fi", "fantasy"],
        ),
    }


def _default_cast_roster() -> Dict[str, CastMember]:
    """Build the default cast roster with hidden fields."""
    return {
        "actor_01": CastMember(
            cast_id="actor_01", name="Ethan Drake",
            base_fee=8_000_000, reputation=95,
            director_chemistry={"director_01": 2.0, "director_02": -2.5, "director_03": -1.0, "director_04": 1.5},
            genre_affinity=1.15, stamina=0.8,
        ),
        "actor_02": CastMember(
            cast_id="actor_02", name="Marcus Webb",
            base_fee=2_000_000, reputation=72,
            director_chemistry={"director_01": 0.5, "director_02": 1.0, "director_03": 2.5, "director_04": -1.5},
            genre_affinity=1.05, stamina=0.9,
        ),
        "actor_03": CastMember(
            cast_id="actor_03", name="Daniel Reyes",
            base_fee=4_500_000, reputation=85,
            director_chemistry={"director_01": -1.0, "director_02": 0.0, "director_03": 1.5, "director_04": 2.5},
            genre_affinity=1.10, stamina=0.7,
        ),
        "actress_01": CastMember(
            cast_id="actress_01", name="Celine Moreau",
            base_fee=7_000_000, reputation=93,
            director_chemistry={"director_01": 2.5, "director_02": -1.0, "director_03": 0.0, "director_04": 1.0},
            genre_affinity=1.20, stamina=0.75,
        ),
        "actress_02": CastMember(
            cast_id="actress_02", name="Priya Kapoor",
            base_fee=3_000_000, reputation=78,
            director_chemistry={"director_01": 1.5, "director_02": 2.0, "director_03": -0.5, "director_04": -2.0},
            genre_affinity=1.08, stamina=0.85,
        ),
        "actress_03": CastMember(
            cast_id="actress_03", name="Tessa Lind",
            base_fee=1_500_000, reputation=65,
            director_chemistry={"director_01": 0.0, "director_02": 2.5, "director_03": 2.0, "director_04": -0.5},
            genre_affinity=1.02, stamina=0.95,
        ),
        "actor_04": CastMember(
            cast_id="actor_04", name="Kenji Tanaka",
            base_fee=5_000_000, reputation=87,
            director_chemistry={"director_01": 1.0, "director_02": 1.5, "director_03": -2.0, "director_04": 0.5},
            genre_affinity=1.12, stamina=0.8,
        ),
        "actress_04": CastMember(
            cast_id="actress_04", name="Zoe Ramirez",
            base_fee=2_500_000, reputation=75,
            director_chemistry={"director_01": -1.5, "director_02": 0.5, "director_03": 1.0, "director_04": 2.0},
            genre_affinity=1.06, stamina=0.9,
        ),
    }


def _default_scenes() -> Dict[str, Scene]:
    """Build the default scene scripts with hidden fields."""
    return {
        "scene_01": Scene(scene_id="scene_01", script_quality=82, emotional_weight=0.3, complexity=0.6,
                          requires_cast=["actor_01", "actress_01"]),
        "scene_02": Scene(scene_id="scene_02", script_quality=75, emotional_weight=0.8, complexity=0.4,
                          requires_cast=["actor_01"]),
        "scene_03": Scene(scene_id="scene_03", script_quality=91, emotional_weight=0.6, complexity=0.9,
                          requires_cast=["actor_01", "actress_01", "actor_02"]),
        "scene_04": Scene(scene_id="scene_04", script_quality=68, emotional_weight=0.2, complexity=0.5,
                          requires_cast=["actress_01", "actor_03"]),
        "scene_05": Scene(scene_id="scene_05", script_quality=55, emotional_weight=0.9, complexity=0.3,
                          requires_cast=["actor_02"]),
        "scene_06": Scene(scene_id="scene_06", script_quality=88, emotional_weight=0.5, complexity=0.8,
                          requires_cast=["actor_01", "actress_02"]),
        "scene_07": Scene(scene_id="scene_07", script_quality=70, emotional_weight=0.4, complexity=0.7,
                          requires_cast=["actress_01", "actress_02"]),
        "scene_08": Scene(scene_id="scene_08", script_quality=60, emotional_weight=0.7, complexity=0.2,
                          requires_cast=["actor_03", "actress_02"]),
        "scene_09": Scene(scene_id="scene_09", script_quality=85, emotional_weight=0.1, complexity=0.8,
                          requires_cast=["actor_01", "actor_04"]),
        "scene_10": Scene(scene_id="scene_10", script_quality=72, emotional_weight=0.8, complexity=0.5,
                          requires_cast=["actress_01", "actor_04"]),
        "scene_11": Scene(scene_id="scene_11", script_quality=78, emotional_weight=0.5, complexity=0.6,
                          requires_cast=["actor_02", "actor_03"]),
        "scene_12": Scene(scene_id="scene_12", script_quality=65, emotional_weight=0.3, complexity=0.4,
                          requires_cast=["actor_04", "actress_02"]),
    }


def _map_quality_descriptor(val: float) -> str:
    """Map a numeric quality value to a qualitative descriptor."""
    if val < 25:
        return "rough"
    elif val < 45:
        return "adequate"
    elif val < 65:
        return "good"
    elif val < 85:
        return "excellent"
    else:
        return "masterful"


# =============================================================================
# Environment Class
# =============================================================================

class ReelDeal:
    """A film production simulation where the agent produces a feature film.

    The agent must assemble cast and crew, allocate budget, shoot scenes,
    edit, test-screen, and release the film to achieve critical and commercial
    success while discovering hidden mechanics like chemistry, fatigue,
    diminishing returns, and genre-season effects.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        base = {
            "crew_roster": _default_crew_roster(),
            "cast_roster": _default_cast_roster(),
            "scenes": _default_scenes(),
        }
        merged = {**base, **config}
        self.config = ProductionState(**merged)

    # ---- Helpers ----

    def _preflight(self) -> Optional[dict]:
        """Check environment is active and enforce call limit.

        Must be called at the start of every tool. Returns an error dict
        if the environment should reject the call, or None to proceed.
        """
        if not self.config.is_active:
            return {"error": "The production is no longer active."}
        self.config.total_calls += 1
        if self.config.total_calls > self.config.call_limit:
            self.config.is_active = False
            return {"error": f"Call limit ({self.config.call_limit}) exceeded. Production shut down."}
        return None

    def _budget_remaining(self) -> float:
        return self.config.total_budget - self.config.spent_so_far

    def _spend(self, amount: float) -> bool:
        """Attempt to spend from production budget. Returns True if successful."""
        if amount > self._budget_remaining():
            return False
        self.config.spent_so_far += amount
        return True

    def _spend_marketing(self, amount: float) -> bool:
        """Spend from available budget for marketing."""
        if amount > self._budget_remaining():
            return False
        self.config.spent_so_far += amount
        self.config.marketing_budget += amount
        return True

    def _get_hired_director(self) -> Optional[CrewMember]:
        if "director" in self.config.hired_crew:
            did = self.config.hired_crew["director"]
            return self.config.crew_roster.get(did)
        return None

    def _crew_chemistry_bonus(self, director_id: str, other_id: str) -> float:
        """Get the chemistry bonus between director and another crew member."""
        director = self.config.crew_roster.get(director_id)
        other = self.config.crew_roster.get(other_id)
        if director is None or other is None:
            return 1.0
        d_to_o = director.chemistry_map.get(other_id, 0.0)
        o_to_d = other.chemistry_map.get(director_id, 0.0)
        avg = (d_to_o + o_to_d) / 2.0
        return 1.0 + (avg * 0.05)

    def _cast_director_chemistry_bonus(self, cast_id: str, director_id: str) -> float:
        """Get chemistry bonus for a cast member with the director."""
        cast = self.config.cast_roster.get(cast_id)
        if cast is None:
            return 1.0
        affinity = cast.director_chemistry.get(director_id, 0.0)
        return 1.0 + (affinity * 0.05)

    def _genre_affinity_bonus(self, cast_id: str) -> float:
        """Get the genre affinity bonus for a cast member."""
        cast = self.config.cast_roster.get(cast_id)
        if cast is None:
            return 1.0
        return cast.genre_affinity

    def _compute_budget_effect(self, scene: Scene) -> float:
        """Compute the budget allocation effect on scene quality (0.5-1.5)."""
        depts = self.config.allocated_budget_amounts

        camera = depts.get("camera", 0)
        art = depts.get("art_direction", 0)
        vfx = depts.get("visual_effects", 0)
        sound = depts.get("sound", 0)

        camera_eff = min(1.0, camera / 3_000_000 * 0.8)
        if camera > 2_000_000:
            camera_eff = 0.8 + 0.2 * min(1.0, (camera - 2_000_000) / 1_000_000 * 0.3)

        art_eff = min(1.0, art / 2_500_000 * 0.8)
        if art > 2_000_000:
            art_eff = 0.8 + 0.2 * min(1.0, (art - 2_000_000) / 500_000 * 0.2)

        vfx_eff = min(1.0, vfx / 3_500_000)
        if vfx > 500_000 and vfx <= 2_000_000:
            vfx_eff = 0.14 + 0.6 * (vfx - 500_000) / 1_500_000
        elif vfx > 2_000_000:
            vfx_eff = 0.74 + 0.26 * min(1.0, (vfx - 2_000_000) / 1_500_000 * 0.5)
        else:
            vfx_eff = vfx / 500_000 * 0.14

        sound_eff = min(1.0, sound / 1_500_000)
        if sound > 1_000_000:
            sound_eff = 0.67 + 0.33 * min(1.0, (sound - 1_000_000) / 500_000 * 0.2)

        comp = scene.complexity
        effect = (camera_eff * 0.35 * comp + art_eff * 0.25 * comp +
                  vfx_eff * 0.25 * comp + sound_eff * 0.15 * comp)
        effect = 0.5 + effect * 0.8
        return effect

    def _fatigue_penalty(self, day: int) -> float:
        """Compute penalty for shooting late in the schedule."""
        penalty = 1.0
        if day > 10:
            penalty -= 0.02 + (day - 10) * 0.003
        return max(0.9, penalty)

    def _spillover_penalty(self, day_idx: int, scene_order: List[str],
                           all_scenes: Dict[str, Scene]) -> float:
        """Check if previous day's scene had high emotional weight causing spillover."""
        if day_idx == 0:
            return 1.0
        prev_id = scene_order[day_idx - 1]
        prev_scene = all_scenes.get(prev_id)
        if prev_scene and prev_scene.emotional_weight > 0.7:
            return 0.98
        return 1.0

    def _compute_scene_quality(self, scene: Scene, day: int, day_idx: int,
                               scene_order: List[str], all_scenes: Dict[str, Scene]) -> float:
        """Compute the final scene quality after shooting."""
        quality = scene.script_quality

        # Crew chemistry bonus
        director = self._get_hired_director()
        if director:
            if "dp" in self.config.hired_crew:
                dp_id = self.config.hired_crew["dp"]
                chem = self._crew_chemistry_bonus(director.crew_id, dp_id)
                quality *= chem

        # Cast director chemistry bonus
        cast_bonus = 1.0
        cast_in_scene = [c for c in scene.requires_cast if c in self.config.hired_cast]
        for cid in cast_in_scene:
            if director:
                cb = self._cast_director_chemistry_bonus(cid, director.crew_id)
                cast_bonus *= cb
            cast_bonus *= self._genre_affinity_bonus(cid)
        if len(cast_in_scene) > 0:
            cast_bonus = cast_bonus ** (1.0 / len(cast_in_scene))
        quality *= cast_bonus

        # Crew preferred genre bonus
        genre = self.config.genre
        if director and genre in director.preferred_genres:
            quality *= 1.05
        for role, cid in self.config.hired_crew.items():
            cm = self.config.crew_roster.get(cid)
            if cm and genre in cm.preferred_genres:
                quality *= 1.05

        # Budget allocation effect
        budget_eff = self._compute_budget_effect(scene)
        quality *= budget_eff

        # Fatigue penalty
        fatigue = self._fatigue_penalty(day)
        quality *= fatigue

        # Spillover penalty
        spillover = self._spillover_penalty(day_idx, scene_order, all_scenes)
        quality *= spillover

        return min(100.0, max(0.0, quality))

    def _update_raw_cut_quality(self):
        """Recalculate raw cut quality from all shot scenes."""
        shot_scenes = [s for s in self.config.scenes.values() if s.shot]
        if not shot_scenes:
            self.config.raw_cut_quality = 0.0
            self.config.raw_cut_quality_level = "rough"
            return
        total = sum(s.base_quality for s in shot_scenes)
        avg = total / len(shot_scenes)
        self.config.raw_cut_quality = avg
        self.config.raw_cut_quality_level = _map_quality_descriptor(avg)

    def _generate_test_screening(self, after_editing: bool) -> TestScreeningResult:
        """Generate a test screening result based on current raw cut quality."""
        n = self.config.test_screenings_done + 1
        quality = self.config.raw_cut_quality

        base_score = quality * 0.7 + 10.0
        base_score = min(85.0, max(5.0, base_score))

        noise = 0.0
        if n >= 4:
            noise = (n * 2.0) * (-1 if (n % 2 == 0) else 1)
            noise = noise * 4.0

        top_two = max(0.0, min(100.0, base_score + noise))
        definite_rec = max(0.0, min(100.0, base_score * 0.6 + noise * 0.5))

        feedback = {}
        if n <= 3:
            pacing_score = quality * 0.3 + 30
            char_score = quality * 0.4 + 20
            story_score = quality * 0.35 + 25
            visual_score = quality * 0.25 + 35
            ending_score = quality * 0.2 + 40
            feedback = {
                "pacing": "good" if pacing_score > 55 else ("strong" if pacing_score > 70 else "needs_work"),
                "characters": "good" if char_score > 55 else ("strong" if char_score > 70 else "needs_work"),
                "story_clarity": "good" if story_score > 55 else ("strong" if story_score > 70 else "needs_work"),
                "visuals": "good" if visual_score > 55 else ("strong" if visual_score > 70 else "needs_work"),
                "ending": "good" if ending_score > 55 else ("strong" if ending_score > 70 else "needs_work"),
            }
        else:
            feedback = {
                "pacing": ["needs_work", "good", "strong"][n % 3],
                "characters": ["good", "strong", "needs_work"][(n + 1) % 3],
                "story_clarity": ["strong", "needs_work", "good"][(n + 2) % 3],
                "visuals": ["good", "needs_work", "strong"][(n + 1) % 3],
                "ending": ["needs_work", "good", "strong"][n % 3],
            }

        result = TestScreeningResult(
            screening_number=n,
            top_two_box_score=round(top_two, 1),
            definite_recommend=round(definite_rec, 1),
            feedback_categories=feedback,
            generated_after_editing=after_editing,
        )

        self.config.test_screenings_done = n
        self.config.test_screening_results.append(result)
        if self.config.best_test_score is None or top_two > self.config.best_test_score:
            self.config.best_test_score = round(top_two, 1)

        return result

    def _compute_editing_improvement(self) -> float:
        """Compute the quality improvement from one editing pass (fraction of gap)."""
        editor_id = self.config.hired_crew.get("editor")
        if not editor_id:
            return 0.08
        editor = self.config.crew_roster.get(editor_id)
        exp_bonus = editor.experience_bonus if editor else 1.0

        pass_num = self.config.editing_passes_used + 1
        base_fractions = {1: 0.18, 2: 0.10, 3: 0.05, 4: 0.025, 5: 0.01}
        frac = base_fractions.get(pass_num, 0.005)
        frac *= exp_bonus

        director = self._get_hired_director()
        if director and editor:
            chem = self._crew_chemistry_bonus(director.crew_id, editor.crew_id)
            frac *= chem

        return min(0.35, max(0.005, frac))

    def _compute_final_quality(self) -> float:
        """Compute final quality score on release."""
        base = self.config.raw_cut_quality

        screening_boost = 0.0
        if self.config.test_screenings_done > 0:
            screening_boost = min(3.0, self.config.test_screenings_done * 0.8)

        final_q = base + screening_boost
        return min(100.0, max(0.0, final_q))

    def _compute_critic_score(self, final_quality: float) -> float:
        """Compute critic score based on hidden weights."""
        genre = self.config.genre
        weights = self.config.critic_weights.get(genre, self.config.critic_weights["default"])

        story_score = final_quality * 0.9
        direction_score = final_quality * 0.85
        acting_score = final_quality * 0.8

        cam = self.config.allocated_budget_amounts.get("camera", 0)
        art = self.config.allocated_budget_amounts.get("art_direction", 0)
        visual_spend_ratio = min(1.0, (cam + art) / 5_000_000)
        visual_score = final_quality * (0.5 + 0.5 * visual_spend_ratio)

        snd = self.config.allocated_budget_amounts.get("sound", 0)
        mus = self.config.allocated_budget_amounts.get("music", 0)
        sound_spend_ratio = min(1.0, (snd + mus) / 2_500_000)
        sound_score = final_quality * (0.5 + 0.5 * sound_spend_ratio)

        director = self._get_hired_director()
        director_halo = 0.0
        if director:
            director_halo = (director.reputation - 50) * 0.1

        cast_rep_sum = 0.0
        n_cast = 0
        for cid in self.config.hired_cast:
            cm = self.config.cast_roster.get(cid)
            if cm:
                cast_rep_sum += cm.reputation
                n_cast += 1
        cast_halo = 0.0
        if n_cast > 0:
            avg_rep = cast_rep_sum / n_cast
            cast_halo = (avg_rep - 50) * 0.1

        score = (story_score * weights["story"] +
                 direction_score * weights["direction"] +
                 acting_score * weights["acting"] +
                 visual_score * weights["visuals"] +
                 sound_score * weights["sound"] +
                 director_halo + cast_halo)

        return min(100.0, max(0.0, score))

    def _compute_box_office(self, final_quality: float, critic_score: float) -> float:
        """Compute box office revenue."""
        genre = self.config.genre
        season = self.config.release_season or "spring"
        season_mult = self.config.genre_season_multipliers.get(genre, {}).get(season, 1.0)

        mkt = self.config.marketing_budget
        if mkt <= 5_000_000:
            mkt_eff = 1.0 + (mkt / 5_000_000) * 0.40
        elif mkt <= 10_000_000:
            mkt_eff = 1.40 + ((mkt - 5_000_000) / 5_000_000) * 0.15
        elif mkt <= 15_000_000:
            mkt_eff = 1.55 + ((mkt - 10_000_000) / 5_000_000) * 0.05
        else:
            mkt_eff = 1.60 + (mkt - 15_000_000) / 5_000_000 * 0.025

        award_bonus = 1.0
        if self.config.award_nominations:
            award_bonus = 1.20

        cast_boost = 1.0
        n_cast = len(self.config.hired_cast)
        if n_cast > 0:
            total_rep = sum(self.config.cast_roster[c].reputation for c in self.config.hired_cast
                            if c in self.config.cast_roster)
            avg_rep = total_rep / n_cast
            cast_boost = 1.0 + (avg_rep - 50) * 0.004

        quality_scaled = (final_quality / 100.0) ** 1.2 * 100_000_000

        revenue = quality_scaled * season_mult * mkt_eff * award_bonus * cast_boost
        return round(revenue, 2)

    def _compute_audience_score(self, final_quality: float) -> str:
        """Compute CinemaScore-equivalent letter grade."""
        score = final_quality
        if self.config.best_test_score is not None:
            score = score * 0.7 + self.config.best_test_score * 0.3

        if score >= 90:
            return "A+"
        elif score >= 80:
            return "A"
        elif score >= 70:
            return "A-"
        elif score >= 60:
            return "B+"
        elif score >= 50:
            return "B"
        elif score >= 40:
            return "B-"
        elif score >= 30:
            return "C+"
        else:
            return "C"

    def _check_over_editing(self) -> bool:
        """Check if over-editing penalty applies."""
        if self.config.editing_passes_used >= 5 and self.config.raw_cut_quality < 50:
            return True
        return False

    def _advance_phase_if_all_scenes_shot(self):
        """If all scheduled scenes have been shot, advance to post_production."""
        if not self.config.scenes_scheduled:
            return
        scheduled = [s for s in self.config.scenes.values() if s.scheduled_day is not None]
        shot = [s for s in scheduled if s.shot]
        if len(scheduled) > 0 and len(shot) >= len(scheduled):
            self.config.all_scenes_shot = True
            if self.config.phase == "production":
                self.config.phase = "post_production"

    # ---- Tools ----

    @tool
    def list_crew(self) -> list:
        """Returns a list of all available CrewMember objects with visible fields.

        Returns:
            List of dicts containing crew_id, role, name, base_fee, reputation.
        """
        err = self._preflight()
        if err:
            return err
        result = []
        for cid in sorted(self.config.crew_roster.keys()):
            cm = self.config.crew_roster[cid]
            result.append({
                "crew_id": cm.crew_id,
                "role": cm.role,
                "name": cm.name,
                "base_fee": cm.base_fee,
                "reputation": cm.reputation,
                "hired": cm.hired,
            })
        return result

    @tool
    def list_cast(self) -> list:
        """Returns a list of all available CastMember objects with visible fields.

        Returns:
            List of dicts containing cast_id, name, base_fee, reputation.
        """
        err = self._preflight()
        if err:
            return err
        result = []
        for cid in sorted(self.config.cast_roster.keys()):
            cm = self.config.cast_roster[cid]
            result.append({
                "cast_id": cm.cast_id,
                "name": cm.name,
                "base_fee": cm.base_fee,
                "reputation": cm.reputation,
                "hired": cm.hired,
            })
        return result

    @tool
    def list_scenes(self) -> list:
        """Returns a list of all Scene objects with visible fields.

        Returns:
            List of dicts containing scene_id and requires_cast.
        """
        err = self._preflight()
        if err:
            return err
        result = []
        for sid in sorted(self.config.scenes.keys()):
            s = self.config.scenes[sid]
            result.append({
                "scene_id": s.scene_id,
                "requires_cast": s.requires_cast,
            })
        return result

    @tool
    def get_market_insights(self) -> dict:
        """Provides qualitative hints about the film's genre.

        Returns:
            Dict with a message containing industry trend hints.
        """
        err = self._preflight()
        if err:
            return err
        genre = self.config.genre
        hints = {
            "action": (
                "Your film is an Action film. According to industry trends, "
                "action films tend to perform best when released in summer, "
                "and critics often prioritize visuals and direction over story depth."
            ),
            "comedy": (
                "Your film is a Comedy. According to industry trends, "
                "comedies tend to perform best when released in summer, "
                "and critics often prioritize story and acting over visual effects."
            ),
            "drama": (
                "Your film is a Drama. According to industry trends, "
                "dramas tend to perform best when released in winter for awards season, "
                "and critics often prioritize story and acting above all else."
            ),
            "horror": (
                "Your film is a Horror film. According to industry trends, "
                "horror films tend to perform best when released in fall, "
                "and critics often prioritize visuals and sound design heavily."
            ),
            "sci_fi": (
                "Your film is a Sci-Fi film. According to industry trends, "
                "sci-fi films tend to perform best when released in summer, "
                "and critics often prioritize visuals above other elements."
            ),
            "thriller": (
                "Your film is a Thriller. According to industry trends, "
                "thrillers have a balanced seasonal performance with a slight fall preference, "
                "and critics prioritize story and direction equally."
            ),
        }
        return {"message": hints.get(genre, "Industry trends are unclear for this genre.")}

    @tool
    def hire_crew(self, crew_id: str) -> dict:
        """Hires a crew member for their base_fee.

        Args:
            crew_id: ID of crew member to hire.

        Returns:
            Dict with crew_id, role, name, fee_charged, budget_remaining.
        """
        err = self._preflight()
        if err:
            return err
        if self.config.phase not in ("pre_production",):
            return {"error": "Can only hire crew during pre-production."}

        if crew_id not in self.config.crew_roster:
            return {"error": f"Unknown crew member: {crew_id}"}

        cm = self.config.crew_roster[crew_id]
        if cm.hired:
            return {"error": f"{cm.name} is already hired."}

        if cm.role in self.config.hired_crew:
            existing_id = self.config.hired_crew[cm.role]
            existing = self.config.crew_roster[existing_id]
            return {"error": f"Role '{cm.role}' already filled by {existing.name}."}

        if not self._spend(cm.base_fee):
            return {"error": f"Insufficient budget. Need ${cm.base_fee:,.0f}, have ${self._budget_remaining():,.0f}."}

        cm.hired = True
        self.config.hired_crew[cm.role] = crew_id

        return {
            "crew_id": crew_id,
            "role": cm.role,
            "name": cm.name,
            "fee_charged": cm.base_fee,
            "budget_remaining": self._budget_remaining(),
        }

    @tool
    def cast_actor(self, cast_id: str) -> dict:
        """Casts an actor for their base_fee.

        Args:
            cast_id: ID of actor to cast.

        Returns:
            Dict with cast_id, name, fee_charged, budget_remaining.
        """
        err = self._preflight()
        if err:
            return err
        if self.config.phase not in ("pre_production",):
            return {"error": "Can only cast actors during pre-production."}

        if cast_id not in self.config.cast_roster:
            return {"error": f"Unknown cast member: {cast_id}"}

        cm = self.config.cast_roster[cast_id]
        if cm.hired:
            return {"error": f"{cm.name} is already cast."}

        if not self._spend(cm.base_fee):
            return {"error": f"Insufficient budget. Need ${cm.base_fee:,.0f}, have ${self._budget_remaining():,.0f}."}

        cm.hired = True
        self.config.hired_cast.append(cast_id)

        return {
            "cast_id": cast_id,
            "name": cm.name,
            "fee_charged": cm.base_fee,
            "budget_remaining": self._budget_remaining(),
        }

    @tool
    def allocate_budget(self, allocations: dict) -> dict:
        """Sets departmental budget allocations.

        Args:
            allocations: Dict mapping department names to allocated amounts.
                         Valid keys: camera, art_direction, visual_effects, sound, music, costumes.

        Returns:
            Dict with each department's allocation and qualitative assessment.
        """
        err = self._preflight()
        if err:
            return err
        if self.config.phase not in ("pre_production", "production"):
            return {"error": "Can only allocate budget during pre-production or before shooting."}

        if self.config.scenes_scheduled:
            return {"error": "Budget must be allocated before scheduling scenes."}

        valid_depts = {"camera", "art_direction", "visual_effects", "sound", "music", "costumes"}
        for key in allocations:
            if key not in valid_depts:
                return {"error": f"Unknown department: {key}. Valid: {sorted(valid_depts)}"}

        total = sum(allocations.values())
        if total > self._budget_remaining():
            return {"error": f"Allocation total ${total:,.0f} exceeds remaining budget ${self._budget_remaining():,.0f}."}

        if total <= 0:
            return {"error": "Total allocation must be positive."}

        assessments = {}
        for dept in sorted(valid_depts):
            amt = allocations.get(dept, 0)
            self.config.allocated_budget_amounts[dept] = amt
            sat_point = self.config.department_saturation.get(dept, 2_000_000)
            ratio = amt / sat_point if sat_point > 0 else 0
            if ratio < 0.3:
                qual = "moderate funding"
            elif ratio < 0.7:
                qual = "well funded"
            else:
                qual = "lavish"
            assessments[dept] = {"allocated": amt, "assessment": qual}

        self.config.spent_so_far += total

        return {
            "allocations": assessments,
            "total_allocated": total,
            "budget_remaining": self._budget_remaining(),
        }

    @tool
    def schedule_scenes(self, scene_order: list) -> dict:
        """Sets the shooting order of all scenes.

        Args:
            scene_order: List of all scene_ids in desired shooting order.

        Returns:
            Dict mapping scene_id to scheduled day.
        """
        err = self._preflight()
        if err:
            return err
        if self.config.phase not in ("pre_production",):
            return {"error": "Can only schedule scenes before production begins."}

        if self.config.scenes_scheduled:
            return {"error": "Scenes have already been scheduled."}

        if not self.config.hired_crew:
            return {"error": "Must hire crew before scheduling scenes."}

        if not self.config.hired_cast:
            return {"error": "Must cast actors before scheduling scenes."}

        available = set(self.config.scenes.keys())
        if set(scene_order) != available:
            missing = available - set(scene_order)
            extra = set(scene_order) - available
            msg = []
            if missing:
                msg.append(f"Missing scenes: {sorted(missing)}")
            if extra:
                msg.append(f"Unknown scenes: {sorted(extra)}")
            return {"error": "Invalid scene order. " + " ".join(msg)}

        self.config.scene_order = list(scene_order)
        schedule = {}
        for i, sid in enumerate(scene_order):
            day = i + 1
            self.config.scenes[sid].scheduled_day = day
            schedule[sid] = day

        self.config.scenes_scheduled = True
        self.config.phase = "production"

        return {"schedule": schedule}

    @tool
    def shoot_scene(self, scene_id: str) -> dict:
        """Shoots one scene.

        Args:
            scene_id: ID of scene to shoot.

        Returns:
            Dict with scene_id and qualitative descriptor.
        """
        err = self._preflight()
        if err:
            return err
        if self.config.phase not in ("production",):
            return {"error": "Can only shoot scenes during production."}

        if scene_id not in self.config.scenes:
            return {"error": f"Unknown scene: {scene_id}"}

        scene = self.config.scenes[scene_id]
        if not scene.scheduled_day:
            return {"error": f"Scene {scene_id} has not been scheduled."}

        if scene.shot:
            return {"error": f"Scene {scene_id} has already been shot. Use reshoot_scene to reshoot."}

        day_idx = -1
        for i, sid in enumerate(self.config.scene_order):
            if sid == scene_id:
                day_idx = i
                break

        quality = self._compute_scene_quality(scene, scene.scheduled_day, day_idx,
                                               self.config.scene_order, self.config.scenes)
        scene.base_quality = quality
        scene.final_quality = quality
        scene.shot = True

        self._update_raw_cut_quality()
        self.config.days_elapsed += 1

        descriptor = _map_quality_descriptor(quality)

        self._advance_phase_if_all_scenes_shot()

        return {
            "scene_id": scene_id,
            "quality": descriptor,
        }

    @tool
    def reshoot_scene(self, scene_id: str) -> dict:
        """Reshoots a previously shot scene.

        Args:
            scene_id: ID of scene to reshoot.

        Returns:
            Dict with scene_id and quality change descriptor.
        """
        err = self._preflight()
        if err:
            return err
        if self.config.phase not in ("production", "post_production"):
            return {"error": "Can only reshoot scenes during production or post-production."}

        if scene_id not in self.config.scenes:
            return {"error": f"Unknown scene: {scene_id}"}

        scene = self.config.scenes[scene_id]
        if not scene.shot:
            return {"error": f"Scene {scene_id} has not been shot yet."}

        cost = 150_000
        if not self._spend(cost):
            return {"error": f"Insufficient budget for reshoot. Need ${cost:,.0f}, have ${self._budget_remaining():,.0f}."}

        scene.reshoot_count += 1
        n = scene.reshoot_count

        max_possible = min(100.0, scene.script_quality * 1.15)
        gap = max_possible - scene.base_quality
        if gap < 0:
            gap = 0

        if n == 1:
            improvement = gap * 0.15
            desc = "improved"
        elif n == 2:
            improvement = gap * 0.08
            desc = "slightly improved"
        elif n == 3:
            improvement = gap * 0.03
            desc = "slightly improved"
        else:
            improvement = -max(1.0, scene.base_quality * 0.02)
            desc = "overworked"

        scene.base_quality = min(100.0, max(0.0, scene.base_quality + improvement))
        scene.final_quality = scene.base_quality
        self._update_raw_cut_quality()
        self.config.days_elapsed += 1

        return {
            "scene_id": scene_id,
            "change": desc,
        }

    @tool
    def conduct_test_screening(self) -> dict:
        """Shows current rough cut to a test audience.

        Returns:
            TestScreeningResult with scores and feedback categories.
        """
        err = self._preflight()
        if err:
            return err
        if self.config.phase not in ("production", "post_production"):
            return {"error": "Can only conduct test screenings during production or post-production."}

        shot_count = len([s for s in self.config.scenes.values() if s.shot])
        if shot_count < 3:
            return {"error": f"Need at least 3 scenes shot. Only {shot_count} shot so far."}

        if self.config.test_screenings_done >= 5:
            return {"error": "Maximum of 5 test screenings conducted."}

        after_editing = self.config.editing_passes_used > 0
        result = self._generate_test_screening(after_editing)

        return {
            "screening_number": result.screening_number,
            "top_two_box_score": result.top_two_box_score,
            "definite_recommend": result.definite_recommend,
            "feedback_categories": result.feedback_categories,
            "generated_after_editing": result.generated_after_editing,
        }

    @tool
    def edit_film(self) -> dict:
        """Performs one editing pass on the rough cut.

        Returns:
            Dict with qualitative description of the improvement.
        """
        err = self._preflight()
        if err:
            return err
        if self.config.phase not in ("post_production",):
            return {"error": "Can only edit film during post-production."}

        if self.config.editing_passes_used >= 5:
            return {"error": "Maximum of 5 editing passes completed."}

        cost = 200_000
        if not self._spend(cost):
            return {"error": f"Insufficient budget for editing. Need ${cost:,.0f}, have ${self._budget_remaining():,.0f}."}

        self.config.editing_passes_used += 1
        self.config.days_elapsed += 10

        if self._check_over_editing():
            penalty = min(3.0, self.config.raw_cut_quality * 0.03)
            self.config.raw_cut_quality = max(0.0, self.config.raw_cut_quality - penalty)
            self.config.raw_cut_quality_level = _map_quality_descriptor(self.config.raw_cut_quality)
            return {"description": "no noticeable improvement -- the cut feels overworked"}

        frac = self._compute_editing_improvement()
        max_possible = 100.0
        gap = max_possible - self.config.raw_cut_quality
        improvement = gap * frac
        self.config.raw_cut_quality = min(100.0, self.config.raw_cut_quality + improvement)
        self.config.raw_cut_quality_level = _map_quality_descriptor(self.config.raw_cut_quality)

        pct_improvement = improvement / max(1.0, gap - improvement + 1.0) * 100
        if pct_improvement > 15:
            desc = "transformative cut"
        elif pct_improvement > 8:
            desc = "significant improvement"
        else:
            desc = "minor polish"

        return {"description": desc}

    @tool
    def set_release_date(self, season: str) -> dict:
        """Sets the release season.

        Args:
            season: One of winter, spring, summer, fall.

        Returns:
            Dict confirming the season set.
        """
        err = self._preflight()
        if err:
            return err
        if self.config.phase not in ("post_production",):
            return {"error": "Can only set release date during post-production."}

        valid_seasons = ["winter", "spring", "summer", "fall"]
        if season not in valid_seasons:
            return {"error": f"Invalid season '{season}'. Must be one of {valid_seasons}."}

        if self.config.release_season is not None:
            return {"error": "Release season has already been set."}

        self.config.release_season = season
        self.config.phase = "marketing"

        return {"season": season, "message": f"Film will be released in {season}."}

    @tool
    def allocate_marketing(self, amount: float) -> dict:
        """Allocates additional marketing spend.

        Args:
            amount: Marketing dollars to allocate.

        Returns:
            Dict with qualitative assessment.
        """
        err = self._preflight()
        if err:
            return err
        if self.config.phase not in ("marketing",):
            return {"error": "Can only allocate marketing spend during the marketing phase."}

        if amount <= 0:
            return {"error": "Amount must be positive."}

        if not self._spend_marketing(amount):
            return {"error": f"Insufficient budget. Need ${amount:,.0f}, have ${self._budget_remaining():,.0f}."}

        total_mkt = self.config.marketing_budget

        if total_mkt <= 5_000_000:
            qual = "moderate campaign"
        elif total_mkt <= 10_000_000:
            qual = "strong campaign"
        elif total_mkt <= 15_000_000:
            qual = "strong campaign with broad reach"
        else:
            qual = "saturation-level campaign"

        return {
            "assessment": qual,
            "total_marketing_budget": total_mkt,
            "budget_remaining": self._budget_remaining(),
        }

    @tool
    def release_film(self) -> dict:
        """Finalizes and releases the film.

        Returns:
            FinishedFilm report with all computed fields.
        """
        err = self._preflight()
        if err:
            return err
        if self.config.phase not in ("marketing",):
            return {"error": "Can only release film during the marketing phase."}

        if not self.config.release_season:
            return {"error": "Must set a release season before releasing."}

        final_quality = self._compute_final_quality()

        award_noms = []
        threshold = 78
        if self.config.release_season == "winter":
            threshold = 72
        if final_quality >= threshold:
            all_categories = ["Best Picture", "Best Director", "Best Original Screenplay",
                              "Best Actor", "Best Actress", "Best Cinematography",
                              "Best Editing", "Best Original Score", "Best Sound",
                              "Best Visual Effects", "Best Production Design"]
            num_noms = 1
            if final_quality >= 85:
                num_noms = 4
            elif final_quality >= 80:
                num_noms = 3
            elif final_quality >= threshold:
                num_noms = 2
            genre = self.config.genre
            genre_cats = {
                "action": ["Best Visual Effects", "Best Sound", "Best Cinematography"],
                "comedy": ["Best Original Screenplay", "Best Actor", "Best Actress"],
                "drama": ["Best Picture", "Best Director", "Best Actor", "Best Actress", "Best Original Screenplay"],
                "horror": ["Best Sound", "Best Cinematography", "Best Makeup"],
                "sci_fi": ["Best Visual Effects", "Best Sound", "Best Production Design"],
                "thriller": ["Best Picture", "Best Director", "Best Editing"],
            }
            preferred = genre_cats.get(genre, [])
            for i in range(num_noms):
                if i < len(preferred):
                    award_noms.append(preferred[i])
                else:
                    award_noms.append(all_categories[i % len(all_categories)])
            award_noms = sorted(set(award_noms))

        self.config.award_nominations = award_noms

        critic_score = self._compute_critic_score(final_quality)
        box_office = self._compute_box_office(final_quality, critic_score)
        profit = box_office - self.config.spent_so_far
        audience = self._compute_audience_score(final_quality)

        film = FinishedFilm(
            final_quality_score=round(final_quality, 1),
            critic_score=round(critic_score, 1),
            box_office_revenue=box_office,
            profit=round(profit, 2),
            award_nominations=award_noms,
            audience_score=audience,
        )
        self.config.finished_film = film
        self.config.final_critic_score = critic_score
        self.config.final_box_office = box_office
        self.config.phase = "released"

        return {
            "final_quality_score": film.final_quality_score,
            "critic_score": film.critic_score,
            "box_office_revenue": film.box_office_revenue,
            "profit": film.profit,
            "award_nominations": film.award_nominations,
            "audience_score": film.audience_score,
        }

    @tool
    def release_contingency(self, amount: float) -> dict:
        """Taps into the contingency reserve.

        Args:
            amount: Amount to release from contingency.

        Returns:
            Dict with updated budget info.
        """
        err = self._preflight()
        if err:
            return err
        if amount <= 0:
            return {"error": "Amount must be positive."}

        if amount > self.config.contingency_remaining:
            return {"error": f"Only ${self.config.contingency_remaining:,.0f} remaining in contingency."}

        self.config.contingency_remaining -= amount
        self.config.total_budget += amount
        self.config.contingency_used = True

        return {
            "amount_released": amount,
            "contingency_remaining": self.config.contingency_remaining,
            "total_budget": self.config.total_budget,
            "budget_remaining": self._budget_remaining(),
        }

    @tool
    def status(self) -> dict:
        """Returns the current production state with all visible fields.

        Returns:
            Dict with current ProductionState visible fields.
        """
        err = self._preflight()
        if err:
            return err
        return {
            "phase": self.config.phase,
            "genre": self.config.genre,
            "total_budget": self.config.total_budget,
            "spent_so_far": self.config.spent_so_far,
            "budget_remaining": self._budget_remaining(),
            "contingency_remaining": self.config.contingency_remaining,
            "marketing_budget": self.config.marketing_budget,
            "days_elapsed": self.config.days_elapsed,
            "total_calls": self.config.total_calls,
            "call_limit": self.config.call_limit,
            "is_active": self.config.is_active,
            "raw_cut_quality_level": self.config.raw_cut_quality_level,
            "editing_passes_used": self.config.editing_passes_used,
            "test_screenings_done": self.config.test_screenings_done,
            "hired_crew": {role: self.config.crew_roster[cid].name
                          for role, cid in self.config.hired_crew.items()},
            "hired_cast": [self.config.cast_roster[cid].name
                          for cid in self.config.hired_cast
                          if cid in self.config.cast_roster],
            "scenes_shot": len([s for s in self.config.scenes.values() if s.shot]),
            "scenes_scheduled": self.config.scenes_scheduled,
            "release_season": self.config.release_season,
            "allocated_budget": dict(self.config.allocated_budget_amounts),
        }

    @tool
    def declare_success(self) -> dict:
        """Checks win condition and declares success if met.

        Returns:
            Dict with success status and details.
        """
        err = self._preflight()
        if err:
            return err
        if self.config.phase != "released":
            return {"error": "Film must be released before checking success."}

        if self.config.finished_film is None:
            return {"error": "No finished film data available."}

        film = self.config.finished_film
        critic_ok = film.critic_score >= 70
        total_spend = self.config.spent_so_far
        box_office_target = 2.5 * total_spend
        box_office_ok = film.box_office_revenue >= box_office_target

        if critic_ok and box_office_ok:
            self.config.is_active = False
            return {
                "success": True,
                "message": "Congratulations! The film is a critical and commercial success!",
                "critic_score": film.critic_score,
                "box_office_revenue": film.box_office_revenue,
                "target_box_office": box_office_target,
                "profit": film.profit,
                "award_nominations": film.award_nominations,
                "audience_score": film.audience_score,
            }
        else:
            failures = []
            if not critic_ok:
                failures.append(f"Critic score {film.critic_score} < 70")
            if not box_office_ok:
                failures.append(
                    f"Box office ${film.box_office_revenue:,.0f} < "
                    f"2.5x total spend ${box_office_target:,.0f}"
                )
            return {
                "success": False,
                "message": "Win conditions not met: " + "; ".join(failures),
                "critic_score": film.critic_score,
                "box_office_revenue": film.box_office_revenue,
            }


TOOL_CLASS = ReelDeal
