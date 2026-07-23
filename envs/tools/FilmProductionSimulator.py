"""
Film Production Simulation Environment

A scheduling-and-budget simulation where the agent acts as line producer for an
independent feature film, managing a $500,000 budget, 12 scenes, 30 shooting days,
cast, crew, locations, and hidden quality mechanics.
"""

from pydantic import BaseModel, Field
from typing import Dict, List, Optional
from src.utils.decorator import tool

# ============================================================
# DATABASE SCHEMA — Pydantic v2 models
# ============================================================

class Scene(BaseModel):
    """A scene from the screenplay that must be scheduled and shot."""
    scene_id: str = Field(..., description="Unique identifier (scene_01 through scene_12)")
    title: str = Field(..., description="Short description of the scene")
    duration_days: float = Field(..., ge=0.5, le=1.5, description="How many shooting days this scene requires (0.5, 1.0, or 1.5)")
    required_cast: List[str] = Field(..., description="List of cast_member IDs needed for this scene")
    requires_post_heavy: bool = Field(default=False, description="True if the scene requires significant VFX/post work")
    preferred_location_type: str = Field(..., pattern=r"^(indoor|outdoor)$", description="Indoor or outdoor")
    story_order: int = Field(..., ge=1, le=12, description="Scene's position in the screenplay (1-12)")


class CastMember(BaseModel):
    """An actor available for casting."""
    cast_id: str = Field(..., description="Unique identifier (cast_01 through cast_07)")
    name: str = Field(..., description="Actor display name")
    daily_rate: float = Field(..., ge=232, le=500, description="Per-day actor fee in USD")
    tier: str = Field(default="supporting", pattern=r"^(lead|supporting|ensemble)$", description="Actor tier")
    strength: int = Field(..., ge=1, le=10, description="Base acting quality contribution (1-10)")
    hidden_available_start: int = Field(default=1, ge=1, le=30, description="First day this actor is available (hidden)")
    hidden_available_end: int = Field(default=30, ge=1, le=30, description="Last day this actor is available (hidden)")
    hidden_chemistry_map: Dict[str, int] = Field(default={}, description="Maps other cast_id to bonus/penalty (-5 to +15), hidden")


class CrewDepartment(BaseModel):
    """A below-the-line department with a fatigue mechanic."""
    dept_id: str = Field(..., description="Unique identifier")
    name: str = Field(..., description="Display name")
    base_daily_cost: float = Field(..., ge=0, description="Fixed cost per shooting day")
    quality_multiplier: float = Field(default=1.0, ge=0, le=1, description="Department quality contribution factor (visible)")
    fatigue_counter: int = Field(default=0, ge=0, description="Consecutive days worked without rest (hidden)")
    fatigue_threshold: int = Field(default=6, ge=1, description="Consecutive days after which fatigue penalties begin (hidden)")
    fatigue_penalty_per_day: float = Field(default=0.02, ge=0, le=1, description="Quality reduction per day above threshold (hidden)")


class Location(BaseModel):
    """A shooting location with a permit window."""
    location_id: str = Field(..., description="Unique identifier (loc_01 through loc_05)")
    name: str = Field(..., description="Display name")
    type: str = Field(..., pattern=r"^(indoor|outdoor)$", description="Indoor or outdoor")
    daily_cost: float = Field(..., ge=0, description="Per-day location fee")
    hidden_permit_start: int = Field(default=1, ge=1, le=30, description="First day the permit is valid (hidden)")
    hidden_permit_end: int = Field(default=30, ge=1, le=30, description="Last day the permit is valid (hidden)")


class ScheduleEntry(BaseModel):
    """A record of a scheduled scene shoot."""
    entry_id: int = Field(..., ge=0, description="Auto-incrementing identifier")
    scene_id: str = Field(..., description="Which scene is being shot")
    start_day: int = Field(..., ge=1, le=30, description="First day of shooting this scene")
    assigned_cast: List[str] = Field(..., description="cast_id values assigned to required roles")
    assigned_depts: List[str] = Field(..., description="dept_id values working this scene (all 5)")
    location_id: str = Field(..., description="Location used")
    daily_cost: float = Field(..., ge=0, description="Total per-day cost (cast + crew + location)")
    scene_quality_contribution: Optional[float] = Field(default=None, description="Quality points this scene contributed (populated after produce_film)")


class QualityBreakdown(BaseModel):
    """Breakdown of quality score by category."""
    acting_score: Optional[int] = Field(default=None, ge=0, le=100, description="0-100 sub-score from cast strength and chemistry")
    cinematography_score: Optional[int] = Field(default=None, ge=0, le=100, description="0-100 sub-score from camera department")
    sound_score: Optional[int] = Field(default=None, ge=0, le=100, description="0-100 sub-score from sound department")
    production_design_score: Optional[int] = Field(default=None, ge=0, le=100, description="0-100 sub-score from art department, fatigue, and location appropriateness")
    post_production_score: Optional[int] = Field(default=None, ge=0, le=100, description="0-100 sub-score penalized if post-heavy scenes are too close to wrap")
    narrative_coherence_score: Optional[int] = Field(default=None, ge=0, le=100, description="0-100 based on shooting order vs. story order deviation")
    budget_efficiency_score: Optional[int] = Field(default=None, ge=0, le=100, description="0-100 based on departments meeting minimum budget thresholds")
    overall_score: Optional[int] = Field(default=None, ge=0, le=100, description="Weighted average of all sub-scores")


class ProductionState(BaseModel):
    """Global episode state — the top-level scenario holding the full film production state."""
    is_active: bool = Field(default=True, description="True while the episode is ongoing")
    current_day: int = Field(default=1, ge=1, le=30, description="Current production day (1-30)")
    total_budget: float = Field(default=500000.0, ge=0, description="Total production budget in USD")
    remaining_budget: float = Field(default=500000.0, ge=0, description="Remaining unallocated/unspent budget")
    scenes_completed: int = Field(default=0, ge=0, le=12, description="Number of scenes scheduled (0-12)")
    total_calls: int = Field(default=0, ge=0, description="Cumulative tool call counter")
    call_limit: int = Field(default=200, ge=1, description="Maximum allowed tool calls")
    target_quality: int = Field(default=75, ge=0, le=100, description="Quality score threshold for success")
    film_produced: bool = Field(default=False, description="True after produce_film is called and the film is completed")
    final_quality_score: Optional[int] = Field(default=None, description="Final aggregate quality score, populated after produce_film")
    schedule_locked: bool = Field(default=False, description="True after produce_film is called; blocks further scheduling")
    episode_script_id: str = Field(default="concrete_horizons", description="Which script scenario is active")
    next_entry_id: int = Field(default=1, ge=1, description="Auto-incrementing counter for ScheduleEntry IDs")

    # Reference data — initialized from constants below
    scenes: Dict[str, Scene] = Field(default={}, description="All available scenes, keyed by scene_id")
    cast_members: Dict[str, CastMember] = Field(default={}, description="All available cast members, keyed by cast_id")
    crew_departments: Dict[str, CrewDepartment] = Field(default={}, description="All crew departments, keyed by dept_id")
    locations: Dict[str, Location] = Field(default={}, description="All available locations, keyed by location_id")

    # Scheduling state
    schedule_entries: List[ScheduleEntry] = Field(default=[], description="Current schedule entries in order")
    occupied_days: Dict[int, int] = Field(default={}, description="Maps day number to entry_id for quick overlap check")

    # Budget tracking
    budget_allocations: Dict[str, float] = Field(default={
        "unallocated": 500000.0,
        "cast": 0.0,
        "camera": 0.0,
        "grip_electric": 0.0,
        "art": 0.0,
        "sound": 0.0,
        "costume": 0.0,
        "locations": 0.0,
        "post_production": 0.0,
    }, description="Budget allocated per department; sum equals total_budget")
    budget_spent: Dict[str, float] = Field(default={
        "cast": 0.0,
        "camera": 0.0,
        "grip_electric": 0.0,
        "art": 0.0,
        "sound": 0.0,
        "costume": 0.0,
        "locations": 0.0,
        "post_production": 0.0,
    }, description="Actual spending tracked per department")


DATABASE_SCHEMA = [
    Scene,
    CastMember,
    CrewDepartment,
    Location,
    ScheduleEntry,
    QualityBreakdown,
    ProductionState,
]


# ============================================================
# REFERENCE DATA — Script 1 "Concrete Horizons"
# ============================================================

SCENES_DATA = [
    Scene(scene_id="scene_01", title="Opening: City Street", duration_days=1.0,
          required_cast=["cast_01", "cast_03"], requires_post_heavy=False,
          preferred_location_type="outdoor", story_order=1),
    Scene(scene_id="scene_02", title="Apartment Argument", duration_days=1.5,
          required_cast=["cast_01", "cast_02", "cast_04"], requires_post_heavy=False,
          preferred_location_type="indoor", story_order=2),
    Scene(scene_id="scene_03", title="Rooftop Conversation", duration_days=1.0,
          required_cast=["cast_01", "cast_03"], requires_post_heavy=False,
          preferred_location_type="outdoor", story_order=5),
    Scene(scene_id="scene_04", title="Office Confrontation", duration_days=1.0,
          required_cast=["cast_02", "cast_05"], requires_post_heavy=False,
          preferred_location_type="indoor", story_order=3),
    Scene(scene_id="scene_05", title="Warehouse Chase", duration_days=1.5,
          required_cast=["cast_03", "cast_06", "cast_07"], requires_post_heavy=True,
          preferred_location_type="outdoor", story_order=7),
    Scene(scene_id="scene_06", title="Hospital Room", duration_days=1.0,
          required_cast=["cast_01", "cast_04"], requires_post_heavy=False,
          preferred_location_type="indoor", story_order=4),
    Scene(scene_id="scene_07", title="Car Drive Montage", duration_days=0.5,
          required_cast=["cast_01", "cast_02"], requires_post_heavy=True,
          preferred_location_type="outdoor", story_order=6),
    Scene(scene_id="scene_08", title="Cafe Meeting", duration_days=1.0,
          required_cast=["cast_03", "cast_05"], requires_post_heavy=False,
          preferred_location_type="indoor", story_order=8),
    Scene(scene_id="scene_09", title="Night Club Scene", duration_days=1.0,
          required_cast=["cast_02", "cast_04", "cast_06"], requires_post_heavy=True,
          preferred_location_type="indoor", story_order=9),
    Scene(scene_id="scene_10", title="Park Confrontation", duration_days=1.0,
          required_cast=["cast_01", "cast_05", "cast_07"], requires_post_heavy=False,
          preferred_location_type="outdoor", story_order=10),
    Scene(scene_id="scene_11", title="Dock Finale", duration_days=1.5,
          required_cast=["cast_01", "cast_02", "cast_03", "cast_04"], requires_post_heavy=True,
          preferred_location_type="outdoor", story_order=11),
    Scene(scene_id="scene_12", title="Epilogue: Rooftop", duration_days=1.0,
          required_cast=["cast_01", "cast_03"], requires_post_heavy=False,
          preferred_location_type="outdoor", story_order=12),
]

CAST_DATA = [
    CastMember(cast_id="cast_01", name="Jordan Hayes", daily_rate=450.0, tier="lead", strength=8,
               hidden_available_start=1, hidden_available_end=28,
               hidden_chemistry_map={"cast_03": 12, "cast_04": 5, "cast_05": -6}),
    CastMember(cast_id="cast_02", name="Morgan Chen", daily_rate=350.0, tier="lead", strength=7,
               hidden_available_start=1, hidden_available_end=18,
               hidden_chemistry_map={"cast_04": -8, "cast_06": 10}),
    CastMember(cast_id="cast_03", name="Sam Rivera", daily_rate=300.0, tier="supporting", strength=6,
               hidden_available_start=5, hidden_available_end=28,
               hidden_chemistry_map={"cast_01": 12, "cast_05": 8, "cast_06": -5}),
    CastMember(cast_id="cast_04", name="Taylor Kim", daily_rate=275.0, tier="supporting", strength=7,
               hidden_available_start=8, hidden_available_end=28,
               hidden_chemistry_map={"cast_01": 5, "cast_02": -8, "cast_06": 7}),
    CastMember(cast_id="cast_05", name="Alex Patel", daily_rate=250.0, tier="supporting", strength=5,
               hidden_available_start=1, hidden_available_end=22,
               hidden_chemistry_map={"cast_01": -6, "cast_03": 8}),
    CastMember(cast_id="cast_06", name="Jamie O'Brien", daily_rate=232.0, tier="ensemble", strength=4,
               hidden_available_start=3, hidden_available_end=12,
               hidden_chemistry_map={"cast_02": 10, "cast_03": -5, "cast_04": 7}),
    CastMember(cast_id="cast_07", name="Riley Santos", daily_rate=232.0, tier="ensemble", strength=4,
               hidden_available_start=10, hidden_available_end=25,
               hidden_chemistry_map={}),
]

CREW_DATA = [
    CrewDepartment(dept_id="camera", name="Camera Department", base_daily_cost=2200.0,
                   quality_multiplier=1.0, fatigue_threshold=6, fatigue_penalty_per_day=0.02),
    CrewDepartment(dept_id="grip_electric", name="Grip & Electric", base_daily_cost=1800.0,
                   quality_multiplier=0.9, fatigue_threshold=6, fatigue_penalty_per_day=0.02),
    CrewDepartment(dept_id="art", name="Art Department", base_daily_cost=1500.0,
                   quality_multiplier=0.8, fatigue_threshold=6, fatigue_penalty_per_day=0.02),
    CrewDepartment(dept_id="sound", name="Sound Department", base_daily_cost=800.0,
                   quality_multiplier=1.0, fatigue_threshold=6, fatigue_penalty_per_day=0.02),
    CrewDepartment(dept_id="costume", name="Costume Department", base_daily_cost=600.0,
                   quality_multiplier=0.7, fatigue_threshold=6, fatigue_penalty_per_day=0.02),
]

LOCATIONS_DATA = [
    Location(location_id="loc_01", name="Riverside Warehouse", type="indoor", daily_cost=500.0,
             hidden_permit_start=1, hidden_permit_end=20),
    Location(location_id="loc_02", name="Downtown Loft", type="indoor", daily_cost=700.0,
             hidden_permit_start=1, hidden_permit_end=30),
    Location(location_id="loc_03", name="City Park", type="outdoor", daily_cost=400.0,
             hidden_permit_start=1, hidden_permit_end=15),
    Location(location_id="loc_04", name="Harbor Docks", type="outdoor", daily_cost=900.0,
             hidden_permit_start=8, hidden_permit_end=28),
    Location(location_id="loc_05", name="Suburban House", type="indoor", daily_cost=600.0,
             hidden_permit_start=1, hidden_permit_end=25),
]

# Department budget thresholds (hidden — % of total budget)
BUDGET_THRESHOLDS = {
    "camera": 0.06,
    "grip_electric": 0.05,
    "art": 0.04,
    "sound": 0.02,
    "costume": 0.015,
    "post_production": 0.08,
}

# Department <-> dept_id mapping for budget categories
COST_DEPT_MAP = {
    "camera": "camera",
    "grip_electric": "grip_electric",
    "art": "art",
    "sound": "sound",
    "costume": "costume",
}

# All department IDs that have budget thresholds (excluding cast, locations, unallocated)
THRESHOLD_DEPARTMENTS = ["camera", "grip_electric", "art", "sound", "costume", "post_production"]


# ============================================================
# HELPER FUNCTIONS
# ============================================================

def _get_chemistry(cast_a: str, cast_b: str,
                   cast_members: Dict[str, CastMember]) -> int:
    """Return the chemistry bonus/penalty between two cast members, or 0."""
    if cast_a == cast_b:
        return 0
    cm_a = cast_members.get(cast_a)
    if cm_a and cast_b in cm_a.hidden_chemistry_map:
        return cm_a.hidden_chemistry_map[cast_b]
    cm_b = cast_members.get(cast_b)
    if cm_b and cast_a in cm_b.hidden_chemistry_map:
        return cm_b.hidden_chemistry_map[cast_a]
    return 0





def _get_occupied_days_from_entries(
    entries: List[ScheduleEntry],
    scenes: Dict[str, Scene]
) -> Dict[int, int]:
    """Build a dict of day -> entry_id from schedule entries."""
    occupied = {}
    for entry in entries:
        scene = scenes.get(entry.scene_id)
        if scene:
            num_days = _duration_to_days(scene.duration_days)
            for d in range(entry.start_day, entry.start_day + num_days):
                occupied[d] = entry.entry_id
    return occupied


def _duration_to_days(duration: float) -> int:
    """Convert a fractional duration to whole calendar days occupied.
    0.5 -> 1, 1.0 -> 1, 1.5 -> 2
    """
    if duration == int(duration):
        return int(duration)
    return int(duration) + 1


# ============================================================
# ENVIRONMENT CLASS
# ============================================================

class FilmProductionSimulator:
    """Film production scheduling-and-budget simulation.

    The agent acts as line producer: schedule 12 scenes, assign cast,
    allocate crew, choose locations, manage a $500K budget.
    Target: quality score >= 75.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = ProductionState(**config)
        # Populate reference data if not already present (e.g. from an empty init)
        if not self.config.scenes:
            self._init_reference_data()

    def _init_reference_data(self) -> None:
        """Initialize all reference data from constants."""
        for s in SCENES_DATA:
            self.config.scenes[s.scene_id] = s
        for c in CAST_DATA:
            self.config.cast_members[c.cast_id] = c
        for d in CREW_DATA:
            self.config.crew_departments[d.dept_id] = d
        for loc in LOCATIONS_DATA:
            self.config.locations[loc.location_id] = loc

    # ----------------------------------------------------------
    # Internal Helpers
    # ----------------------------------------------------------

    def _increment_calls(self) -> None:
        """Increment the tool call counter and check limit."""
        self.config.total_calls += 1
        if self.config.total_calls >= self.config.call_limit:
            self.config.is_active = False

    def _check_active(self) -> bool:
        """Return True if the episode is still active."""
        return self.config.is_active and not self.config.schedule_locked and not self.config.film_produced

    def _get_daily_cost(self, scene_id: str, cast_ids: List[str], location_id: str) -> float:
        """Compute the total daily cost for a scene shoot day."""
        scene = self.config.scenes[scene_id]
        cast_cost = sum(self.config.cast_members[cid].daily_rate for cid in cast_ids)
        crew_cost = sum(d.base_daily_cost for d in self.config.crew_departments.values())
        loc_cost = self.config.locations[location_id].daily_cost
        return cast_cost + crew_cost + loc_cost

    def _charge_costs(self, scene_id: str, cast_ids: List[str],
                      location_id: str, duration_days: float) -> float:
        """Charge costs to department budgets and return total cost."""
        num_days = _duration_to_days(duration_days)
        daily_cost = self._get_daily_cost(scene_id, cast_ids, location_id)
        total_cost = daily_cost * num_days

        # Deduct from remaining_budget
        self.config.remaining_budget -= total_cost

        # Track spending per department
        cast_daily = sum(self.config.cast_members[cid].daily_rate for cid in cast_ids)
        self.config.budget_spent["cast"] += cast_daily * num_days
        for dept_id in COST_DEPT_MAP:
            dept = self.config.crew_departments[dept_id]
            self.config.budget_spent[dept_id] += dept.base_daily_cost * num_days
        loc = self.config.locations[location_id]
        self.config.budget_spent["locations"] += loc.daily_cost * num_days

        return total_cost

    def _refund_costs(self, scene_id: str, cast_ids: List[str],
                      location_id: str, duration_days: float,
                      refund_pct: float = 0.8) -> float:
        """Refund a percentage of costs back to budgets."""
        num_days = _duration_to_days(duration_days)
        daily_cost = self._get_daily_cost(scene_id, cast_ids, location_id)
        total_cost = daily_cost * num_days
        refund = total_cost * refund_pct

        self.config.remaining_budget += refund

        cast_daily = sum(self.config.cast_members[cid].daily_rate for cid in cast_ids)
        self.config.budget_spent["cast"] -= cast_daily * num_days * refund_pct
        for dept_id in COST_DEPT_MAP:
            dept = self.config.crew_departments[dept_id]
            self.config.budget_spent[dept_id] -= dept.base_daily_cost * num_days * refund_pct
        loc = self.config.locations[location_id]
        self.config.budget_spent["locations"] -= loc.daily_cost * num_days * refund_pct

        return refund

    def _recompute_fatigue(self) -> None:
        """Recompute fatigue counters for all crew departments based on the current schedule."""
        # Reset all counters
        for dept in self.config.crew_departments.values():
            dept.fatigue_counter = 0

        if not self.config.schedule_entries:
            return

        # Build ordered list of (start_day, end_day) intervals
        intervals = []
        for entry in self.config.schedule_entries:
            scene = self.config.scenes.get(entry.scene_id)
            if scene:
                dur_days = _duration_to_days(scene.duration_days)
                intervals.append((entry.start_day, entry.start_day + dur_days - 1))

        intervals.sort(key=lambda x: x[0])

        # Simulate fatigue: walk through days 1..max_day
        max_day = max(end for _, end in intervals) if intervals else 0

        for day in range(1, max_day + 1):
            # Is this day a shoot day for any entry?
            is_working = any(start <= day <= end for start, end in intervals)
            if is_working:
                for dept in self.config.crew_departments.values():
                    dept.fatigue_counter += 1
            else:
                for dept in self.config.crew_departments.values():
                    dept.fatigue_counter = 0

    def _apply_fatigue_penalty(self, dept_id: str, base_score: float) -> float:
        """Apply fatigue penalty to a department's score."""
        dept = self.config.crew_departments[dept_id]
        if dept.fatigue_counter > dept.fatigue_threshold:
            extra_days = dept.fatigue_counter - dept.fatigue_threshold
            penalty = extra_days * dept.fatigue_penalty_per_day
            return base_score * (1.0 - penalty)
        return base_score

    def _get_budget_allocation(self, dept_id: str) -> float:
        """Get the budget allocation for a specific department."""
        return self.config.budget_allocations.get(dept_id, 0.0)

    def _is_below_threshold(self, dept_id: str) -> bool:
        """Check if a department's allocation is below its minimum effective threshold."""
        threshold_pct = BUDGET_THRESHOLDS.get(dept_id)
        if threshold_pct is None:
            return False
        allocation = self._get_budget_allocation(dept_id)
        required = threshold_pct * self.config.total_budget
        return allocation < required

    def _compute_quality(self, partial: bool = False) -> QualityBreakdown:
        """Compute quality scores from the current schedule.

        If partial=True, only scheduled scenes are considered (for test_screening).
        """
        entries = self.config.schedule_entries
        if not entries:
            return QualityBreakdown()

        # Recompute fatigue before scoring
        self._recompute_fatigue()

        # ---- 1. Acting Score ----
        total_acting_raw = 0.0

        for entry in entries:
            scene = self.config.scenes.get(entry.scene_id)
            if not scene:
                continue
            cast_ids = entry.assigned_cast
            # Base contributions: sum of strengths
            base = sum(self.config.cast_members[cid].strength for cid in cast_ids if cid in self.config.cast_members)
            # Chemistry: sum of all pair bonuses
            chem = 0
            for i in range(len(cast_ids)):
                for j in range(i + 1, len(cast_ids)):
                    chem += _get_chemistry(cast_ids[i], cast_ids[j], self.config.cast_members)
            total_acting_raw += base + chem

        # Scale to 0-100: divide by a factor calibrated so that a good schedule reaches ~80-85
        # With total raw acting ≈ 247 for the intended configuration, factor 3.0 gives ~82
        acting_score = max(0, min(100, int(total_acting_raw / 3.0)))

        # ---- 2. Cinematography Score (camera) ----
        cam = self.config.crew_departments["camera"]
        cine_base = cam.quality_multiplier * 100
        cine_fatigue = self._apply_fatigue_penalty("camera", cine_base)
        if self._is_below_threshold("camera"):
            cine_fatigue *= 0.5
        cinematography_score = max(0, min(100, int(cine_fatigue)))

        # ---- 3. Sound Score ----
        snd = self.config.crew_departments["sound"]
        sound_base = snd.quality_multiplier * 100
        sound_fatigue = self._apply_fatigue_penalty("sound", sound_base)
        if self._is_below_threshold("sound"):
            sound_fatigue *= 0.5
        sound_score = max(0, min(100, int(sound_fatigue)))

        # ---- 4. Production Design Score (art) ----
        art = self.config.crew_departments["art"]
        pd_base = art.quality_multiplier * 100
        pd_fatigue = self._apply_fatigue_penalty("art", pd_base)
        # Location appropriateness bonus: if scene's preferred_location_type matches location type, bonus
        # We need to check if scenes are shot at appropriate locations
        location_match_count = 0
        total_scenes = len(entries)
        for entry in entries:
            scene = self.config.scenes.get(entry.scene_id)
            loc = self.config.locations.get(entry.location_id)
            if scene and loc and scene.preferred_location_type == loc.type:
                location_match_count += 1
        # Bonus up to 20% for full match
        location_bonus = (location_match_count / max(total_scenes, 1)) * 20
        pd_score_raw = pd_fatigue + location_bonus
        if self._is_below_threshold("art"):
            pd_score_raw *= 0.5
        production_design_score = max(0, min(100, int(pd_score_raw)))

        # ---- 5. Post-Production Score ----
        if partial:
            post_production_score = None  # "N/A" for partial screenings
        else:
            # Count post-heavy scenes ending in days 26-30 (post-production buffer zone)
            penalty_count = 0
            for entry in entries:
                scene = self.config.scenes.get(entry.scene_id)
                if scene and scene.requires_post_heavy:
                    end_day = entry.start_day + _duration_to_days(scene.duration_days) - 1
                    if 26 <= end_day <= 30:
                        penalty_count += 1

            pp_score = max(0, 100 - 10 * penalty_count)
            if self._is_below_threshold("post_production"):
                pp_score = int(pp_score * 0.5)
            post_production_score = pp_score

        # ---- 6. Narrative Coherence Score ----
        deviation_sum = 0.0
        for entry in entries:
            scene = self.config.scenes.get(entry.scene_id)
            if scene:
                # "schedule position" = the start_day as a proxy for shooting order
                deviation_sum += abs(entry.start_day - scene.story_order)
        avg_deviation = deviation_sum / max(len(entries), 1)
        narrative_coherence_score = max(0, min(100, int(100 - 5 * avg_deviation)))

        # ---- 7. Budget Efficiency Score ----
        depts_meeting = 0
        depts_total = 0
        for dept_id in THRESHOLD_DEPARTMENTS:
            if not self._is_below_threshold(dept_id):
                depts_meeting += 1
            depts_total += 1
        budget_efficiency_score = int((depts_meeting / max(depts_total, 1)) * 100)

        # ---- Overall Score (Weighted Average) ----
        scores = {
            "acting": acting_score,
            "cinematography": cinematography_score,
            "sound": sound_score,
            "production_design": production_design_score,
            "narrative_coherence": narrative_coherence_score,
            "budget_efficiency": budget_efficiency_score,
        }
        weights = {
            "acting": 0.20,
            "cinematography": 0.15,
            "sound": 0.10,
            "production_design": 0.15,
            "narrative_coherence": 0.10,
            "budget_efficiency": 0.15,
        }

        weighted_sum = 0.0
        weight_total = 0.0
        for key, val in scores.items():
            weighted_sum += val * weights[key]
            weight_total += weights[key]

        if post_production_score is not None:
            weighted_sum += post_production_score * 0.15
            weight_total += 0.15

        overall_score = int(weighted_sum / max(weight_total, 1)) if weight_total > 0 else 0

        return QualityBreakdown(
            acting_score=acting_score,
            cinematography_score=cinematography_score,
            sound_score=sound_score,
            production_design_score=production_design_score,
            post_production_score=post_production_score,
            narrative_coherence_score=narrative_coherence_score,
            budget_efficiency_score=budget_efficiency_score,
            overall_score=overall_score,
        )

    # ----------------------------------------------------------
    # TOOLS
    # ----------------------------------------------------------

    @tool
    def view_script(self) -> dict:
        """Return the list of all 12 Scene objects with visible fields.

        Returns:
            Dictionary with a 'scenes' key containing a list of scene summaries.
        """
        self._increment_calls()
        scenes_list = []
        for s in self.config.scenes.values():
            scenes_list.append({
                "scene_id": s.scene_id,
                "title": s.title,
                "duration_days": s.duration_days,
                "required_cast": list(s.required_cast),
                "requires_post_heavy": s.requires_post_heavy,
                "preferred_location_type": s.preferred_location_type,
                "story_order": s.story_order,
            })
        # Sort by scene_id for determinism
        scenes_list.sort(key=lambda x: x["scene_id"])
        return {"scenes": scenes_list}

    @tool
    def view_cast(self) -> dict:
        """Return the list of all 7 CastMember objects with visible fields.

        Hidden fields (available_start, available_end, chemistry_map) are never returned.

        Returns:
            Dictionary with a 'cast' key containing a list of cast member summaries.
        """
        self._increment_calls()
        cast_list = []
        for c in self.config.cast_members.values():
            cast_list.append({
                "cast_id": c.cast_id,
                "name": c.name,
                "daily_rate": c.daily_rate,
                "tier": c.tier,
                "strength": c.strength,
            })
        cast_list.sort(key=lambda x: x["cast_id"])
        return {"cast": cast_list}

    @tool
    def view_crew(self) -> dict:
        """Return the list of all 5 CrewDepartment objects with visible fields.

        Hidden fields (fatigue_counter, fatigue_threshold, fatigue_penalty_per_day) are never returned.

        Returns:
            Dictionary with a 'crew' key containing a list of crew department summaries.
        """
        self._increment_calls()
        crew_list = []
        for d in self.config.crew_departments.values():
            crew_list.append({
                "dept_id": d.dept_id,
                "name": d.name,
                "base_daily_cost": d.base_daily_cost,
                "quality_multiplier": d.quality_multiplier,
            })
        crew_list.sort(key=lambda x: x["dept_id"])
        return {"crew": crew_list}

    @tool
    def view_locations(self) -> dict:
        """Return the list of all 5 Location objects with visible fields.

        Hidden fields (permit_start, permit_end) are never returned.

        Returns:
            Dictionary with a 'locations' key containing a list of location summaries.
        """
        self._increment_calls()
        loc_list = []
        for loc in self.config.locations.values():
            loc_list.append({
                "location_id": loc.location_id,
                "name": loc.name,
                "type": loc.type,
                "daily_cost": loc.daily_cost,
            })
        loc_list.sort(key=lambda x: x["location_id"])
        return {"locations": loc_list}

    @tool
    def view_budget(self) -> dict:
        """Return a budget topsheet: total budget, remaining budget, and per-department breakdown.

        Returns:
            Dictionary with total_budget, remaining_budget, and a 'breakdown' dict
            showing how much has been spent and how much remains in each department.
        """
        self._increment_calls()
        breakdown = {}
        for dept_id in ["cast", "camera", "grip_electric", "art", "sound", "costume", "locations", "post_production"]:
            allocated = self.config.budget_allocations.get(dept_id, 0.0)
            spent = self.config.budget_spent.get(dept_id, 0.0)
            remaining = max(0.0, allocated - spent)
            breakdown[dept_id] = {
                "allocated": allocated,
                "spent": spent,
                "remaining": remaining,
            }
        return {
            "total_budget": self.config.total_budget,
            "remaining_budget": self.config.remaining_budget,
            "breakdown": breakdown,
        }

    @tool
    def adjust_budget(self, department_id: str, amount: float) -> dict:
        """Move budget between departments.

        Positive amount increases the department's allocation (taken from unallocated).
        Negative amount decreases the department's allocation (returned to unallocated).

        Args:
            department_id: One of 'cast', 'camera', 'grip_electric', 'art', 'sound',
                           'costume', 'locations', 'post_production'.
            amount: Positive to increase, negative to decrease the department's allocation.

        Returns:
            Updated budget topsheet (same structure as view_budget).
        """
        self._increment_calls()

        valid_depts = {"cast", "camera", "grip_electric", "art", "sound", "costume", "locations", "post_production"}
        if department_id not in valid_depts:
            return {"error": f"Invalid department '{department_id}'. Must be one of: {', '.join(sorted(valid_depts))}"}

        # Enforce that post_production never drops below 5% of total budget
        min_pp = 0.05 * self.config.total_budget
        # Compute the hypothetical new post_production allocation before any writes
        current_pp = self.config.budget_allocations.get("post_production", 0.0)
        if department_id == "post_production":
            new_pp = current_pp + amount
        else:
            new_pp = current_pp
        if new_pp < min_pp:
            return {"error": f"Cannot reduce post_production allocation below 5% of total budget (${min_pp:.2f}). "
                             f"Current post_production allocation: ${current_pp:.2f}"}

        if amount > 0:
            # Increase target dept, decrease unallocated
            source = self.config.budget_allocations.get("unallocated", 0.0)
            if source < amount:
                return {"error": f"Insufficient unallocated funds. Available: ${source:.2f}, requested: ${amount:.2f}"}
            self.config.budget_allocations["unallocated"] = source - amount
            self.config.budget_allocations[department_id] = self.config.budget_allocations.get(department_id, 0.0) + amount
        elif amount < 0:
            # Decrease target dept, increase unallocated
            abs_amt = -amount
            current = self.config.budget_allocations.get(department_id, 0.0)
            spent = self.config.budget_spent.get(department_id, 0.0)
            remaining = current - spent
            if remaining < abs_amt:
                return {"error": f"Insufficient remaining allocation in '{department_id}'. "
                                 f"Allocated: ${current:.2f}, spent: ${spent:.2f}, "
                                 f"remaining: ${remaining:.2f}, requested decrease: ${abs_amt:.2f}"}
            self.config.budget_allocations[department_id] = current - abs_amt
            self.config.budget_allocations["unallocated"] = self.config.budget_allocations.get("unallocated", 0.0) + abs_amt

        return self.view_budget()

    @tool
    def schedule_scene(self, scene_id: str, start_day: int,
                       cast_assignments: dict, location_id: str) -> dict:
        """Schedule a scene for shooting.

        Checks cast availability, location permit window, day overlap, and budget.
        On success, creates a ScheduleEntry, deducts costs, advances current_day.

        Args:
            scene_id: ID of the scene to schedule (e.g., 'scene_01').
            start_day: Day shooting begins (>= current_day and <= 30).
            cast_assignments: Dict mapping each required cast role (cast_id from scene's
                              required_cast list) to a cast member ID.
            location_id: Location ID for the shoot.

        Returns:
            Dictionary with the created ScheduleEntry details on success,
            or an error message on failure.
        """
        self._increment_calls()

        if not self._check_active():
            return {"error": "Episode is no longer active. The film has already been produced or the call limit has been reached."}

        # Validate scene
        if scene_id not in self.config.scenes:
            return {"error": f"Unknown scene '{scene_id}'."}
        scene = self.config.scenes[scene_id]

        # Check that this scene hasn't already been scheduled
        for existing_entry in self.config.schedule_entries:
            if existing_entry.scene_id == scene_id:
                return {"error": f"Scene '{scene_id}' is already scheduled (entry #{existing_entry.entry_id}). Remove it first or schedule a different scene."}

        # Validate location
        if location_id not in self.config.locations:
            return {"error": f"Unknown location '{location_id}'."}
        location = self.config.locations[location_id]

        # Validate start_day
        if start_day < self.config.current_day:
            return {"error": f"start_day ({start_day}) must be >= current_day ({self.config.current_day})."}
        if start_day > 30:
            return {"error": f"start_day ({start_day}) must be <= 30."}

        num_days = _duration_to_days(scene.duration_days)
        end_day = start_day + num_days - 1
        if end_day > 30:
            return {"error": f"Scene '{scene_id}' requires days {start_day}–{end_day}, but day {end_day} exceeds the 30-day schedule limit."}

        # Validate cast_assignments
        required = set(scene.required_cast)
        assigned = set(cast_assignments.keys())
        if assigned != required:
            missing = required - assigned
            extra = assigned - required
            msg = "Cast assignments must exactly match required cast."
            if missing:
                msg += f" Missing assignments for: {', '.join(sorted(missing))}."
            if extra:
                msg += f" Unexpected assignments for: {', '.join(sorted(extra))}."
            return {"error": msg}

        assigned_cast_ids = list(cast_assignments.values())
        # Validate each cast assignment maps correctly
        for role, cid in cast_assignments.items():
            if cid not in self.config.cast_members:
                return {"error": f"Unknown cast member '{cid}'."}

        # Check cast availability
        for cid in assigned_cast_ids:
            if cid not in self.config.cast_members:
                continue
            cm = self.config.cast_members[cid]
            # Must be available for ALL days of the shoot
            if start_day < cm.hidden_available_start or end_day > cm.hidden_available_end:
                # Find which day specifically is the problem
                conflict_day = start_day if start_day < cm.hidden_available_start else end_day
                return {"error": f"{cm.name} is unavailable on day {conflict_day} — prior commitment conflicts."}

        # Check location permit window
        if start_day < location.hidden_permit_start or end_day > location.hidden_permit_end:
            return {
                "error": f"Location {location.name} permit not valid for day {start_day} — "
                         f"permits run from day {location.hidden_permit_start} to day {location.hidden_permit_end}."
            }

        # Check day overlap
        occupied = self.config.occupied_days
        for d in range(start_day, end_day + 1):
            if d in occupied:
                existing_entry_id = occupied[d]
                return {"error": f"Day {d} is already occupied by schedule entry #{existing_entry_id}. "
                                 f"Remove that entry first or choose different days."}

        # Compute cost and check budget
        daily_cost = self._get_daily_cost(scene_id, assigned_cast_ids, location_id)
        total_cost = daily_cost * num_days
        if total_cost > self.config.remaining_budget:
            return {"error": f"Insufficient budget. Scene cost: ${total_cost:.2f}, remaining budget: ${self.config.remaining_budget:.2f}."}

        # All checks passed — create the entry
        entry_id = self.config.next_entry_id
        self.config.next_entry_id += 1

        all_dept_ids = sorted(COST_DEPT_MAP.keys())

        entry = ScheduleEntry(
            entry_id=entry_id,
            scene_id=scene_id,
            start_day=start_day,
            assigned_cast=sorted(assigned_cast_ids),
            assigned_depts=all_dept_ids,
            location_id=location_id,
            daily_cost=daily_cost,
        )
        self.config.schedule_entries.append(entry)

        # Mark days as occupied
        for d in range(start_day, end_day + 1):
            self.config.occupied_days[d] = entry_id

        # Charge costs
        self._charge_costs(scene_id, assigned_cast_ids, location_id, scene.duration_days)

        # Advance current_day if needed
        new_day = end_day + 1
        if new_day > self.config.current_day:
            self.config.current_day = new_day

        self.config.scenes_completed += 1

        # Recompute fatigue
        self._recompute_fatigue()

        return {
            "success": True,
            "entry_id": entry_id,
            "scene_id": scene_id,
            "start_day": start_day,
            "end_day": end_day,
            "duration_days": scene.duration_days,
            "assigned_cast": sorted(assigned_cast_ids),
            "assigned_depts": all_dept_ids,
            "location_id": location_id,
            "daily_cost": daily_cost,
            "total_cost": total_cost,
            "remaining_budget": self.config.remaining_budget,
            "current_day": self.config.current_day,
            "scenes_completed": self.config.scenes_completed,
        }

    @tool
    def remove_scene(self, entry_id: int) -> dict:
        """Remove a previously scheduled scene from the schedule.

        Refunds 80% of its cost. Recomputes crew fatigue.
        Fails if the scene's shooting days are in the past (before current_day).

        Args:
            entry_id: ID of the ScheduleEntry to remove.

        Returns:
            Dictionary with success message and refund amount, or error.
        """
        self._increment_calls()

        if not self._check_active():
            return {"error": "Episode is no longer active."}

        # Find the entry
        entry = None
        for e in self.config.schedule_entries:
            if e.entry_id == entry_id:
                entry = e
                break

        if entry is None:
            return {"error": f"No schedule entry with ID {entry_id}."}

        # Check if the scene's days are in the past
        scene = self.config.scenes.get(entry.scene_id)
        if scene:
            end_day = entry.start_day + _duration_to_days(scene.duration_days) - 1
            if end_day < self.config.current_day:
                return {"error": f"Cannot remove scene '{entry.scene_id}' — its shooting days ({entry.start_day}–{end_day}) "
                                 f"are in the past (current_day={self.config.current_day}). You can't unschedule what's been shot."}

        # Refund 80% of costs
        num_days = _duration_to_days(scene.duration_days) if scene else 1
        daily_cost = entry.daily_cost
        total_cost = daily_cost * num_days
        refund = total_cost * 0.8

        self.config.remaining_budget += refund

        # Refund per-department spending
        if scene:
            cast_ids = entry.assigned_cast
            cast_daily = sum(self.config.cast_members[cid].daily_rate for cid in cast_ids if cid in self.config.cast_members)
            self.config.budget_spent["cast"] -= cast_daily * num_days * 0.8
            for dept_id in COST_DEPT_MAP:
                dept = self.config.crew_departments[dept_id]
                self.config.budget_spent[dept_id] -= dept.base_daily_cost * num_days * 0.8
            loc = self.config.locations.get(entry.location_id)
            if loc:
                self.config.budget_spent["locations"] -= loc.daily_cost * num_days * 0.8

        # Remove entry
        self.config.schedule_entries = [e for e in self.config.schedule_entries if e.entry_id != entry_id]

        # Rebuild occupied days
        self.config.occupied_days = _get_occupied_days_from_entries(
            self.config.schedule_entries, self.config.scenes
        )

        self.config.scenes_completed -= 1

        # Recompute fatigue
        self._recompute_fatigue()

        # Update current_day if needed (recompute from schedule)
        if self.config.schedule_entries:
            max_end = 0
            for e in self.config.schedule_entries:
                s = self.config.scenes.get(e.scene_id)
                if s:
                    e_end = e.start_day + _duration_to_days(s.duration_days) - 1
                    max_end = max(max_end, e_end)
            # current_day should be max_end + 1, but not less than 1
            new_day = max_end + 1
            if new_day < self.config.current_day:
                self.config.current_day = new_day
        else:
            self.config.current_day = 1

        return {
            "success": True,
            "message": f"Removed scene '{entry.scene_id}' (entry #{entry_id}). Refunded ${refund:.2f} (80% of ${total_cost:.2f}).",
            "refund_amount": refund,
            "remaining_budget": self.config.remaining_budget,
            "scenes_completed": self.config.scenes_completed,
            "current_day": self.config.current_day,
        }

    @tool
    def view_schedule(self) -> dict:
        """Return the current schedule in chronological order with a calendar view.

        Returns:
            Dictionary with schedule entries, current_day, scenes_completed,
            and a calendar view showing occupied days.
        """
        self._increment_calls()

        # Sort entries by start_day
        sorted_entries = sorted(self.config.schedule_entries, key=lambda e: (e.start_day, e.entry_id))

        entries_list = []
        for entry in sorted_entries:
            scene = self.config.scenes.get(entry.scene_id)
            end_day = entry.start_day + (_duration_to_days(scene.duration_days) - 1) if scene else entry.start_day
            entries_list.append({
                "entry_id": entry.entry_id,
                "scene_id": entry.scene_id,
                "title": scene.title if scene else "Unknown",
                "start_day": entry.start_day,
                "end_day": end_day,
                "assigned_cast": list(entry.assigned_cast),
                "assigned_depts": list(entry.assigned_depts),
                "location_id": entry.location_id,
                "daily_cost": entry.daily_cost,
            })

        # Calendar view
        calendar = []
        for day in range(1, 31):
            if day in self.config.occupied_days:
                eid = self.config.occupied_days[day]
                entry_match = None
                for e in sorted_entries:
                    if e.entry_id == eid:
                        entry_match = e
                        break
                label = entry_match.scene_id if entry_match else f"entry_{eid}"
                calendar.append({"day": day, "status": "occupied", "entry_id": eid, "scene_id": label})
            else:
                calendar.append({"day": day, "status": "free"})

        return {
            "schedule": entries_list,
            "current_day": self.config.current_day,
            "scenes_completed": self.config.scenes_completed,
            "total_scenes": len(self.config.scenes),
            "calendar": calendar,
        }

    @tool
    def test_screening(self) -> dict:
        """Run a mid-production quality assessment.

        Costs $15,000. Requires at least 6 scheduled scenes.
        Returns a QualityBreakdown computed only from scenes scheduled so far.
        Post-production score is shown as 'N/A' until all 12 scenes are scheduled.

        Returns:
            Dictionary with the QualityBreakdown details.
        """
        self._increment_calls()

        if not self._check_active():
            return {"error": "Episode is no longer active."}

        if self.config.remaining_budget < 15000:
            return {"error": f"Insufficient budget for test screening. "
                             f"Cost: $15,000, remaining: ${self.config.remaining_budget:.2f}."}

        if self.config.scenes_completed < 6:
            return {"error": f"Too early for meaningful feedback. "
                             f"Need at least 6 scenes scheduled, currently have {self.config.scenes_completed}."}

        # Deduct cost
        self.config.remaining_budget -= 15000
        self.config.budget_spent["post_production"] += 15000

        # Compute partial quality
        qb = self._compute_quality(partial=True)

        result = {
            "acting_score": qb.acting_score,
            "cinematography_score": qb.cinematography_score,
            "sound_score": qb.sound_score,
            "production_design_score": qb.production_design_score,
            "post_production_score": "N/A" if qb.post_production_score is None else qb.post_production_score,
            "narrative_coherence_score": qb.narrative_coherence_score,
            "budget_efficiency_score": qb.budget_efficiency_score,
            "overall_score": qb.overall_score,
            "cost": 15000,
            "remaining_budget": self.config.remaining_budget,
            "scenes_scheduled": self.config.scenes_completed,
        }

        return result

    @tool
    def produce_film(self) -> dict:
        """Lock the schedule and compute the final film quality.

        Precondition: all 12 scenes must be scheduled and schedule must not be locked.
        Computes the full QualityBreakdown using all scheduled scenes.
        Sets film_produced=true, schedule_locked=true, is_active=false.

        Returns:
            Dictionary with the final QualityBreakdown and win/loss status.
        """
        self._increment_calls()

        if self.config.film_produced:
            return {"error": "Film has already been produced."}
        if self.config.schedule_locked:
            return {"error": "Schedule is locked."}
        if self.config.scenes_completed < 12:
            return {"error": f"Cannot produce film yet. Only {self.config.scenes_completed}/12 scenes scheduled."}

        # Lock everything
        self.config.schedule_locked = True
        self.config.film_produced = True
        self.config.is_active = False

        # Compute full quality
        qb = self._compute_quality(partial=False)

        self.config.final_quality_score = qb.overall_score

        won = qb.overall_score is not None and qb.overall_score >= self.config.target_quality

        return {
            "film_produced": True,
            "acting_score": qb.acting_score,
            "cinematography_score": qb.cinematography_score,
            "sound_score": qb.sound_score,
            "production_design_score": qb.production_design_score,
            "post_production_score": qb.post_production_score,
            "narrative_coherence_score": qb.narrative_coherence_score,
            "budget_efficiency_score": qb.budget_efficiency_score,
            "overall_score": qb.overall_score,
            "target_quality": self.config.target_quality,
            "result": "win" if won else "loss",
            "message": f"Film completed with quality score {qb.overall_score}/{self.config.target_quality}. "
                       f"{'Congratulations — you reached the target!' if won else 'Unfortunately, you did not reach the target.'}",
        }

    @tool
    def status(self) -> dict:
        """Return a read-only snapshot of the current production state.

        Returns:
            Dictionary with is_active, current_day, remaining_budget, scenes_completed,
            total_calls, call_limit, target_quality, film_produced, schedule_locked.
        """
        self._increment_calls()
        return {
            "is_active": self.config.is_active,
            "current_day": self.config.current_day,
            "remaining_budget": self.config.remaining_budget,
            "scenes_completed": self.config.scenes_completed,
            "total_calls": self.config.total_calls,
            "call_limit": self.config.call_limit,
            "target_quality": self.config.target_quality,
            "film_produced": self.config.film_produced,
            "schedule_locked": self.config.schedule_locked,
        }


TOOL_CLASS = FilmProductionSimulator
