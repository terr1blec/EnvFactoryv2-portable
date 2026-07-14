"""
WorkingTitle — Film Production Simulation Environment

A scheduling-and-budget simulation where the agent must discover hidden actor
availability windows, chemistry networks, crew fatigue decay, location permit
expiry, and post-production buffer pressure through iterative scheduling,
budget allocation, and test-screening probes.
"""

import math
from typing import Dict, List, Optional, Tuple

from pydantic import BaseModel, Field
from src.utils.decorator import tool


# =============================================================================
# DATABASE SCHEMA — Pydantic v2 Models
# =============================================================================

class Scene(BaseModel):
    """A scene from the screenplay that must be scheduled and shot."""
    scene_id: str = Field(..., description="Unique identifier, e.g., scene_01")
    title: str = Field(..., description="Short description of the scene")
    duration_days: float = Field(..., ge=0.5, le=1.5,
                                 description="Shooting days required (0.5, 1.0, or 1.5)")
    required_cast: List[str] = Field(..., description="cast_member IDs needed")
    requires_post_heavy: bool = Field(default=False,
                                      description="Whether scene requires significant VFX/post work")
    preferred_location_type: str = Field(..., pattern=r"^(indoor|outdoor)$",
                                         description="indoor or outdoor")
    story_order: int = Field(..., ge=1, le=12,
                             description="Position in the actual story (1–12)")


class CastMember(BaseModel):
    """An actor available for casting."""
    cast_id: str = Field(..., description="Unique identifier, e.g., cast_01")
    name: str = Field(..., description="Actor name")
    daily_rate: float = Field(..., ge=232, le=500,
                              description="Per-day actor fee in USD")
    tier: str = Field(..., pattern=r"^(lead|supporting|ensemble)$",
                      description="lead, supporting, or ensemble")
    strength: int = Field(..., ge=1, le=10,
                          description="Base acting quality contribution (1–10)")
    hidden_available_start: int = Field(default=1, ge=1, le=30,
                                        description="First available day (hidden)",
                                        exclude=True)
    hidden_available_end: int = Field(default=30, ge=1, le=30,
                                      description="Last available day (hidden)",
                                      exclude=True)
    hidden_chemistry_map: Dict[str, int] = Field(
        default={},
        description="Maps other cast_id -> bonus/penalty (-5 to +15) (hidden)",
        exclude=True
    )


class CrewDepartment(BaseModel):
    """A below-the-line department with a fatigue mechanic."""
    dept_id: str = Field(..., description="Unique identifier")
    name: str = Field(..., description="Display name")
    base_daily_cost: float = Field(..., ge=0,
                                   description="Fixed cost per shooting day")
    quality_multiplier: float = Field(default=1.0, ge=0,
                                      description="Quality contribution multiplier")
    fatigue_counter: int = Field(default=0, ge=0,
                                 description="Consecutive days worked without rest (hidden)",
                                 exclude=True)
    fatigue_threshold: int = Field(default=6, ge=1,
                                   description="Days after which fatigue penalties begin (hidden)",
                                   exclude=True)
    fatigue_penalty_per_day: float = Field(default=0.02, ge=0.0, le=1.0,
                                           description="Fraction quality reduced per day above threshold (hidden)",
                                           exclude=True)
    last_work_day: int = Field(default=0, ge=0,
                               description="Last calendar day this dept worked (hidden)",
                               exclude=True)


class Location(BaseModel):
    """A shooting location with a permit window."""
    location_id: str = Field(..., description="Unique identifier, e.g., loc_01")
    name: str = Field(..., description="Display name")
    type: str = Field(..., pattern=r"^(indoor|outdoor)$",
                      description="indoor or outdoor")
    daily_cost: float = Field(..., ge=0,
                              description="Per-day location fee")
    hidden_permit_start: int = Field(default=1, ge=1, le=30,
                                     description="First day permit is valid (hidden)",
                                     exclude=True)
    hidden_permit_end: int = Field(default=30, ge=1, le=30,
                                   description="Last day permit is valid (hidden)",
                                   exclude=True)


class ScheduleEntry(BaseModel):
    """A record of a scheduled scene shoot."""
    entry_id: int = Field(..., ge=1, description="Auto-incrementing identifier")
    scene_id: str = Field(..., description="Which scene is being shot")
    start_day: int = Field(..., ge=1, le=30,
                           description="First day of shooting this scene")
    assigned_cast: List[str] = Field(..., description="cast_id values assigned to roles")
    assigned_depts: List[str] = Field(..., description="dept_id values working this scene")
    location_id: str = Field(..., description="Where the scene is shot")
    daily_cost: float = Field(..., ge=0,
                              description="Total per-day cost")
    scene_quality_contribution: Optional[float] = Field(
        default=None,
        description="Quality points this scene contributed (computed after produce_film)"
    )


class QualityBreakdown(BaseModel):
    """Breakdown of the final quality score by category."""
    acting_score: Optional[int] = Field(default=None, ge=0, le=100,
                                        description="0–100 sub-score for acting")
    cinematography_score: Optional[int] = Field(default=None, ge=0, le=100,
                                                description="0–100 sub-score for cinematography")
    sound_score: Optional[int] = Field(default=None, ge=0, le=100,
                                       description="0–100 sub-score for sound")
    production_design_score: Optional[int] = Field(default=None, ge=0, le=100,
                                                   description="0–100 sub-score for production design")
    post_production_score: Optional[int] = Field(default=None, ge=0, le=100,
                                                 description="0–100 sub-score for post-production")
    narrative_coherence_score: Optional[int] = Field(default=None, ge=0, le=100,
                                                     description="0–100 based on shooting vs story order")
    budget_efficiency_score: Optional[int] = Field(default=None, ge=0, le=100,
                                                   description="0–100 based on department budget adequacy")
    overall_score: Optional[int] = Field(default=None, ge=0, le=100,
                                         description="Weighted average of all sub-scores")


class ProductionState(BaseModel):
    """Global episode state for the film production simulation."""
    # --- Episode control ---
    is_active: bool = Field(default=True,
                            description="False once the film is produced or call limit exceeded")
    current_day: int = Field(default=1, ge=1, le=30,
                             description="Current production day (1–30)")
    total_budget: float = Field(default=500000.0, ge=0,
                                description="Total production budget in USD")
    remaining_budget: float = Field(default=500000.0, ge=0,
                                    description="Remaining unspent budget")
    scenes_completed: int = Field(default=0, ge=0, le=12,
                                  description="Number of scenes scheduled")
    total_calls: int = Field(default=0, ge=0,
                             description="Cumulative tool call counter")
    call_limit: int = Field(default=200, ge=1,
                            description="Episode ends as a loss if reached")
    target_quality: int = Field(default=75, ge=0, le=100,
                                description="Quality threshold to meet or exceed")
    film_produced: bool = Field(default=False,
                                description="True after produce_film is called")
    final_quality_score: Optional[int] = Field(default=None,
                                               description="Final aggregate quality score")
    schedule_locked: bool = Field(default=False,
                                  description="True after produce_film; no further scheduling")

    # --- Script scenario 1 data ---
    scenes: Dict[str, Scene] = Field(
        default={
            "scene_01": Scene(scene_id="scene_01", title="Opening: City Street", duration_days=1.0,
                              required_cast=["cast_01", "cast_03"], requires_post_heavy=False,
                              preferred_location_type="outdoor", story_order=1),
            "scene_02": Scene(scene_id="scene_02", title="Apartment Argument", duration_days=1.5,
                              required_cast=["cast_01", "cast_02", "cast_04"], requires_post_heavy=False,
                              preferred_location_type="indoor", story_order=2),
            "scene_03": Scene(scene_id="scene_03", title="Rooftop Conversation", duration_days=1.0,
                              required_cast=["cast_01", "cast_03"], requires_post_heavy=False,
                              preferred_location_type="outdoor", story_order=5),
            "scene_04": Scene(scene_id="scene_04", title="Office Confrontation", duration_days=1.0,
                              required_cast=["cast_02", "cast_05"], requires_post_heavy=False,
                              preferred_location_type="indoor", story_order=3),
            "scene_05": Scene(scene_id="scene_05", title="Warehouse Chase", duration_days=1.5,
                              required_cast=["cast_03", "cast_06", "cast_07"], requires_post_heavy=True,
                              preferred_location_type="outdoor", story_order=7),
            "scene_06": Scene(scene_id="scene_06", title="Hospital Room", duration_days=1.0,
                              required_cast=["cast_01", "cast_04"], requires_post_heavy=False,
                              preferred_location_type="indoor", story_order=4),
            "scene_07": Scene(scene_id="scene_07", title="Car Drive Montage", duration_days=0.5,
                              required_cast=["cast_01", "cast_02"], requires_post_heavy=True,
                              preferred_location_type="outdoor", story_order=6),
            "scene_08": Scene(scene_id="scene_08", title="Cafe Meeting", duration_days=1.0,
                              required_cast=["cast_03", "cast_05"], requires_post_heavy=False,
                              preferred_location_type="indoor", story_order=8),
            "scene_09": Scene(scene_id="scene_09", title="Night Club Scene", duration_days=1.0,
                              required_cast=["cast_02", "cast_04", "cast_06"], requires_post_heavy=True,
                              preferred_location_type="indoor", story_order=9),
            "scene_10": Scene(scene_id="scene_10", title="Park Confrontation", duration_days=1.0,
                              required_cast=["cast_01", "cast_05", "cast_07"], requires_post_heavy=False,
                              preferred_location_type="outdoor", story_order=10),
            "scene_11": Scene(scene_id="scene_11", title="Dock Finale", duration_days=1.5,
                              required_cast=["cast_01", "cast_02", "cast_03", "cast_04"],
                              requires_post_heavy=True, preferred_location_type="outdoor", story_order=11),
            "scene_12": Scene(scene_id="scene_12", title="Epilogue: Rooftop", duration_days=1.0,
                              required_cast=["cast_01", "cast_03"], requires_post_heavy=False,
                              preferred_location_type="outdoor", story_order=12),
        },
        description="All 12 scenes keyed by scene_id"
    )

    cast_members: Dict[str, CastMember] = Field(
        default={
            "cast_01": CastMember(cast_id="cast_01", name="Jordan Hayes", daily_rate=450,
                                  tier="lead", strength=8, hidden_available_start=1, hidden_available_end=28,
                                  hidden_chemistry_map={"cast_03": 12, "cast_04": 5, "cast_05": -6}),
            "cast_02": CastMember(cast_id="cast_02", name="Morgan Chen", daily_rate=350,
                                  tier="lead", strength=7, hidden_available_start=1, hidden_available_end=28,
                                  hidden_chemistry_map={"cast_04": -8, "cast_06": 10}),
            "cast_03": CastMember(cast_id="cast_03", name="Sam Rivera", daily_rate=300,
                                  tier="supporting", strength=6, hidden_available_start=5, hidden_available_end=28,
                                  hidden_chemistry_map={"cast_01": 12, "cast_05": 8, "cast_06": -5}),
            "cast_04": CastMember(cast_id="cast_04", name="Taylor Kim", daily_rate=275,
                                  tier="supporting", strength=7, hidden_available_start=8, hidden_available_end=28,
                                  hidden_chemistry_map={"cast_01": 5, "cast_02": -8, "cast_06": 7}),
            "cast_05": CastMember(cast_id="cast_05", name="Alex Patel", daily_rate=250,
                                  tier="supporting", strength=5, hidden_available_start=1, hidden_available_end=22,
                                  hidden_chemistry_map={"cast_01": -6, "cast_03": 8}),
            "cast_06": CastMember(cast_id="cast_06", name="Jamie O'Brien", daily_rate=232,
                                  tier="ensemble", strength=4, hidden_available_start=3, hidden_available_end=28,
                                  hidden_chemistry_map={"cast_02": 10, "cast_03": -5, "cast_04": 7}),
            "cast_07": CastMember(cast_id="cast_07", name="Riley Santos", daily_rate=232,
                                  tier="ensemble", strength=4, hidden_available_start=10, hidden_available_end=28,
                                  hidden_chemistry_map={}),
        },
        description="All 7 cast members keyed by cast_id"
    )

    crew_departments: Dict[str, CrewDepartment] = Field(
        default={
            "camera": CrewDepartment(dept_id="camera", name="Camera Department", base_daily_cost=2200,
                                     quality_multiplier=1.0),
            "grip_electric": CrewDepartment(dept_id="grip_electric", name="Grip & Electric", base_daily_cost=1800,
                                            quality_multiplier=0.9),
            "art": CrewDepartment(dept_id="art", name="Art Department", base_daily_cost=1500,
                                  quality_multiplier=0.8),
            "sound": CrewDepartment(dept_id="sound", name="Sound Department", base_daily_cost=800,
                                    quality_multiplier=1.0),
            "costume": CrewDepartment(dept_id="costume", name="Costume Department", base_daily_cost=600,
                                      quality_multiplier=0.7),
        },
        description="All 5 crew departments keyed by dept_id"
    )

    locations: Dict[str, Location] = Field(
        default={
            "loc_01": Location(location_id="loc_01", name="Riverside Warehouse", type="indoor",
                               daily_cost=500, hidden_permit_start=1, hidden_permit_end=20),
            "loc_02": Location(location_id="loc_02", name="Downtown Loft", type="indoor",
                               daily_cost=700, hidden_permit_start=1, hidden_permit_end=30),
            "loc_03": Location(location_id="loc_03", name="City Park", type="outdoor",
                               daily_cost=400, hidden_permit_start=1, hidden_permit_end=15),
            "loc_04": Location(location_id="loc_04", name="Harbor Docks", type="outdoor",
                               daily_cost=900, hidden_permit_start=8, hidden_permit_end=28),
            "loc_05": Location(location_id="loc_05", name="Suburban House", type="indoor",
                               daily_cost=600, hidden_permit_start=1, hidden_permit_end=25),
        },
        description="All 5 locations keyed by location_id"
    )

    # --- Schedule ---
    schedule_entries: List[ScheduleEntry] = Field(
        default=[],
        description="All scheduled scene entries"
    )
    next_entry_id: int = Field(default=1, ge=1,
                               description="Auto-incrementing ID counter")

    # --- Budget tracking ---
    # All money starts unallocated (remaining_budget = $500k).
    # adjust_budget moves money from remaining_budget into department allocations.
    # schedule_scene deducts costs from remaining_budget and tracks in budget_spent.
    budget_allocations: Dict[str, float] = Field(
        default={
            "cast": 0.0,
            "camera": 0.0,
            "grip_electric": 0.0,
            "art": 0.0,
            "sound": 0.0,
            "costume": 0.0,
            "locations": 0.0,
            "post_production": 0.0,
        },
        description="Budget allocated to each department (moved from remaining_budget)"
    )
    budget_spent: Dict[str, float] = Field(
        default={
            "cast": 0.0,
            "camera": 0.0,
            "grip_electric": 0.0,
            "art": 0.0,
            "sound": 0.0,
            "costume": 0.0,
            "locations": 0.0,
            "post_production": 0.0,
        },
        description="Budget spent so far per department"
    )

    # --- Occupied days cache ---
    occupied_days: Dict[int, str] = Field(
        default={},
        description="Maps calendar day -> scene_id for quick overlap checks"
    )


# =============================================================================
# Constants
# =============================================================================

DEPARTMENT_IDS = ["camera", "grip_electric", "art", "sound", "costume"]
ALL_DEPARTMENT_IDS = ["cast", "camera", "grip_electric", "art", "sound",
                      "costume", "locations", "post_production"]

# Hidden minimum effective thresholds (as fraction of total_budget)
MIN_EFFECTIVE_THRESHOLDS = {
    "camera": 0.06,
    "grip_electric": 0.05,
    "art": 0.04,
    "sound": 0.02,
    "costume": 0.015,
    "post_production": 0.08,
}

BELOW_THRESHOLD_PENALTY = 0.5  # multiplier when below threshold

DATABASE_SCHEMA = [
    Scene,
    CastMember,
    CrewDepartment,
    Location,
    ScheduleEntry,
    QualityBreakdown,
    ProductionState,
]


# =============================================================================
# ENVIRONMENT CLASS
# =============================================================================

class WorkingTitle:
    """Film production scheduling-and-budget simulation environment."""

    def __init__(self, config: dict):
        self.config = ProductionState(**config)

    # ------------------------------------------------------------------
    # Helpers (no @tool decorator)
    # ------------------------------------------------------------------

    def _get_calendar_days(self, duration_days: float) -> int:
        """Return number of calendar days a scene with given duration occupies."""
        return int(math.ceil(duration_days))

    def _compute_daily_cost(self, assigned_cast: List[str],
                            location_id: str) -> Tuple[float, Dict[str, float]]:
        """Compute daily cost and breakdown per department.

        Returns:
            (total_daily_cost, cost_breakdown) where cost_breakdown maps
            dept/category -> amount.
        """
        breakdown = {}
        cast_total = sum(self.config.cast_members[cid].daily_rate for cid in assigned_cast)
        breakdown["cast"] = cast_total
        for dept_id in DEPARTMENT_IDS:
            dept = self.config.crew_departments[dept_id]
            breakdown[dept_id] = dept.base_daily_cost
        loc = self.config.locations[location_id]
        breakdown["locations"] = loc.daily_cost
        total = sum(breakdown.values())
        return total, breakdown

    def _compute_chemistry_bonus(self, assigned_cast: List[str]) -> int:
        """Compute total chemistry bonus/penalty for a cast combination."""
        total_bonus = 0
        for i, cid_a in enumerate(assigned_cast):
            cm_a = self.config.cast_members[cid_a]
            for cid_b in assigned_cast[i + 1:]:
                if cid_b in cm_a.hidden_chemistry_map:
                    total_bonus += cm_a.hidden_chemistry_map[cid_b]
                cm_b = self.config.cast_members[cid_b]
                if cid_a in cm_b.hidden_chemistry_map:
                    total_bonus += cm_b.hidden_chemistry_map[cid_a]
        return total_bonus

    def _compute_fatigue_penalty(self, dept: CrewDepartment) -> float:
        """Compute the fatigue penalty multiplier for a department.

        Returns a multiplier (e.g., 0.94 means 6% penalty applied).
        """
        if dept.fatigue_counter <= dept.fatigue_threshold:
            return 1.0
        excess = dept.fatigue_counter - dept.fatigue_threshold
        penalty = excess * dept.fatigue_penalty_per_day
        return max(0.0, 1.0 - penalty)

    def _check_budget_threshold(self, dept_id: str) -> float:
        """Check if a department's allocation is below the minimum threshold.

        Returns 1.0 if adequate, BELOW_THRESHOLD_PENALTY if below.
        """
        if dept_id not in MIN_EFFECTIVE_THRESHOLDS:
            return 1.0
        threshold_frac = MIN_EFFECTIVE_THRESHOLDS[dept_id]
        min_required = threshold_frac * self.config.total_budget
        allocation = self.config.budget_allocations.get(dept_id, 0.0)
        if allocation < min_required:
            return BELOW_THRESHOLD_PENALTY
        return 1.0

    def _recalc_crew_fatigue(self) -> None:
        """Recalculate fatigue counters from scratch based on schedule."""
        for dept in self.config.crew_departments.values():
            dept.fatigue_counter = 0
            dept.last_work_day = 0

        if not self.config.schedule_entries:
            return

        day_depts = {}
        for entry in self.config.schedule_entries:
            scene = self.config.scenes[entry.scene_id]
            num_days = self._get_calendar_days(scene.duration_days)
            for d in range(entry.start_day, entry.start_day + num_days):
                if d not in day_depts:
                    day_depts[d] = set()
                for did in entry.assigned_depts:
                    day_depts[d].add(did)

        sorted_days = sorted(day_depts.keys())
        dept_streaks: Dict[str, int] = {d: 0 for d in DEPARTMENT_IDS}
        dept_last_day: Dict[str, int] = {d: 0 for d in DEPARTMENT_IDS}

        for day in sorted_days:
            for did in DEPARTMENT_IDS:
                if did in day_depts[day]:
                    if day == dept_last_day[did] + 1:
                        dept_streaks[did] += 1
                    else:
                        dept_streaks[did] = 1
                    dept_last_day[did] = day

        for did in DEPARTMENT_IDS:
            dept = self.config.crew_departments[did]
            dept.fatigue_counter = dept_streaks[did]
            dept.last_work_day = dept_last_day[did]

    def _build_schedule_summary(self) -> dict:
        """Build a summary of all schedule entries with calendar view."""
        entries_sorted = sorted(self.config.schedule_entries,
                                key=lambda e: e.start_day)
        entries_data = []
        for entry in entries_sorted:
            scene = self.config.scenes[entry.scene_id]
            num_days = self._get_calendar_days(scene.duration_days)
            entries_data.append({
                "entry_id": entry.entry_id,
                "scene_id": entry.scene_id,
                "title": scene.title,
                "start_day": entry.start_day,
                "end_day": entry.start_day + num_days - 1,
                "duration_days": scene.duration_days,
                "assigned_cast": entry.assigned_cast,
                "assigned_depts": entry.assigned_depts,
                "location_id": entry.location_id,
                "daily_cost": entry.daily_cost,
                "scene_quality_contribution": entry.scene_quality_contribution,
            })

        calendar = {}
        for entry in self.config.schedule_entries:
            scene = self.config.scenes[entry.scene_id]
            num_days = self._get_calendar_days(scene.duration_days)
            for d in range(entry.start_day, entry.start_day + num_days):
                if d not in calendar:
                    calendar[d] = []
                calendar[d].append(entry.scene_id)

        return {
            "entries": entries_data,
            "current_day": self.config.current_day,
            "scenes_completed": self.config.scenes_completed,
            "calendar": {str(k): v for k, v in sorted(calendar.items())},
        }

    def _compute_quality(self, partial: bool = False) -> QualityBreakdown:
        """Compute the quality breakdown.

        If partial=True (for test_screening), only scheduled scenes are
        considered, and post_production_score is None unless all scenes
        are scheduled.
        """
        scheduled_ids = [e.scene_id for e in self.config.schedule_entries]

        # --- Acting Score ---
        if scheduled_ids:
            total_acting_raw = 0.0
            num_scenes = len(self.config.schedule_entries)
            for entry in self.config.schedule_entries:
                strength_sum = sum(
                    self.config.cast_members[cid].strength
                    for cid in entry.assigned_cast
                )
                chem_bonus = self._compute_chemistry_bonus(entry.assigned_cast)
                total_acting_raw += (strength_sum + chem_bonus)

            raw_avg = total_acting_raw / num_scenes if num_scenes > 0 else 0
            acting_score = min(100, max(0, int(raw_avg * 2.0)))
        else:
            acting_score = 0

        # --- Cinematography Score (Camera) ---
        camera_dept = self.config.crew_departments["camera"]
        cam_fatigue = self._compute_fatigue_penalty(camera_dept)
        cam_budget = self._check_budget_threshold("camera")
        cinematography_score = min(100, max(0, int(
            camera_dept.quality_multiplier * 100 * cam_fatigue * cam_budget
        )))

        # --- Sound Score ---
        sound_dept = self.config.crew_departments["sound"]
        snd_fatigue = self._compute_fatigue_penalty(sound_dept)
        snd_budget = self._check_budget_threshold("sound")
        sound_score = min(100, max(0, int(
            sound_dept.quality_multiplier * 100 * snd_fatigue * snd_budget
        )))

        # --- Production Design Score (Art) ---
        art_dept = self.config.crew_departments["art"]
        art_fatigue = self._compute_fatigue_penalty(art_dept)
        art_budget = self._check_budget_threshold("art")
        location_bonus = 1.0
        match_count = 0
        total_count = 0
        for entry in self.config.schedule_entries:
            scene = self.config.scenes[entry.scene_id]
            loc = self.config.locations[entry.location_id]
            total_count += 1
            if scene.preferred_location_type == loc.type:
                match_count += 1
        if total_count > 0 and match_count / total_count >= 0.5:
            location_bonus = 1.1
        prod_design_score = min(100, max(0, int(
            art_dept.quality_multiplier * 100 * art_fatigue * art_budget * location_bonus
        )))

        # --- Post-Production Score ---
        post_production_score: Optional[int] = None
        if not partial or len(scheduled_ids) >= 12:
            if self.config.schedule_entries:
                last_day = 0
                for entry in self.config.schedule_entries:
                    scene = self.config.scenes[entry.scene_id]
                    num_days = self._get_calendar_days(scene.duration_days)
                    end_day = entry.start_day + num_days - 1
                    if end_day > last_day:
                        last_day = end_day

                # Post-production buffer: days 26-30 per spec.
                # Scenes ending on day 25 or earlier incur no penalty.
                buffer_start = 26
                penalty = 0
                for entry in self.config.schedule_entries:
                    scene = self.config.scenes[entry.scene_id]
                    if scene.requires_post_heavy:
                        num_days = self._get_calendar_days(scene.duration_days)
                        end_day = entry.start_day + num_days - 1
                        if end_day >= buffer_start:
                            penalty += 10

                post_base = 100 - penalty
                pp_budget = self._check_budget_threshold("post_production")
                post_production_score = min(100, max(0, int(post_base * pp_budget)))
            else:
                post_production_score = 0

        # --- Narrative Coherence Score ---
        if self.config.schedule_entries:
            sorted_entries = sorted(self.config.schedule_entries,
                                    key=lambda e: e.start_day)
            total_deviation = 0.0
            scene_count = len(sorted_entries)
            for pos, entry in enumerate(sorted_entries, start=1):
                scene = self.config.scenes[entry.scene_id]
                deviation = abs(pos - scene.story_order)
                total_deviation += deviation
            avg_deviation = total_deviation / scene_count if scene_count > 0 else 0
            narrative_coherence_score = min(100, max(0, int(
                100 - (5.0 * avg_deviation)
            )))
        else:
            narrative_coherence_score = 0

        # --- Budget Efficiency Score ---
        mults = [self._check_budget_threshold(d)
                 for d in ["camera", "grip_electric", "art", "sound",
                           "costume", "post_production"]]
        avg_budget_mult = sum(mults) / len(mults)
        budget_efficiency_score = int(avg_budget_mult * 100)

        # --- Overall Score (Weighted Average) ---
        weights = {
            "acting": 0.20,
            "cinematography": 0.15,
            "sound": 0.10,
            "production_design": 0.15,
            "post_production": 0.15,
            "narrative_coherence": 0.10,
            "budget_efficiency": 0.15,
        }

        score_weights = [
            (acting_score, weights["acting"]),
            (cinematography_score, weights["cinematography"]),
            (sound_score, weights["sound"]),
            (prod_design_score, weights["production_design"]),
        ]
        if post_production_score is not None:
            score_weights.append((post_production_score, weights["post_production"]))
        score_weights.append((narrative_coherence_score, weights["narrative_coherence"]))
        score_weights.append((budget_efficiency_score, weights["budget_efficiency"]))

        total_w = sum(w for _, w in score_weights)
        if total_w > 0:
            weighted_sum = sum(s * w for s, w in score_weights)
            overall_score = min(100, max(0, int(round(weighted_sum / total_w))))
        else:
            overall_score = 0

        return QualityBreakdown(
            acting_score=acting_score,
            cinematography_score=cinematography_score,
            sound_score=sound_score,
            production_design_score=prod_design_score,
            post_production_score=post_production_score,
            narrative_coherence_score=narrative_coherence_score,
            budget_efficiency_score=budget_efficiency_score,
            overall_score=overall_score,
        )

    def _build_budget_topsheet(self) -> dict:
        """Build the budget topsheet view."""
        total_spent = sum(self.config.budget_spent.values())
        topsheet = {
            "total_budget": self.config.total_budget,
            "remaining_budget": round(self.config.total_budget - total_spent, 2),
            "departments": {},
        }
        for dept_id in ALL_DEPARTMENT_IDS:
            allocated = self.config.budget_allocations.get(dept_id, 0.0)
            spent = self.config.budget_spent.get(dept_id, 0.0)
            remaining = allocated - spent
            topsheet["departments"][dept_id] = {
                "allocated": round(allocated, 2),
                "spent": round(spent, 2),
                "remaining": round(remaining, 2),
            }
        return topsheet

    # ------------------------------------------------------------------
    # Agent Tools
    # ------------------------------------------------------------------

    @tool
    def view_script(self) -> dict:
        """Return the list of all Scene objects with visible fields.

        Returns:
            Dictionary containing the list of scenes with metadata.
        """
        # Validation: none required
        scenes_data = []
        for sid in sorted(self.config.scenes.keys()):
            scene = self.config.scenes[sid]
            scenes_data.append({
                "scene_id": scene.scene_id,
                "title": scene.title,
                "duration_days": scene.duration_days,
                "required_cast": scene.required_cast,
                "requires_post_heavy": scene.requires_post_heavy,
                "preferred_location_type": scene.preferred_location_type,
                "story_order": scene.story_order,
            })
        result = {"scenes": scenes_data}
        self._increment_calls()
        return result

    def _increment_calls(self) -> None:
        """Increment the call counter and deactivate if limit reached."""
        self.config.total_calls += 1
        if self.config.total_calls >= self.config.call_limit:
            self.config.is_active = False

    @tool
    def view_cast(self) -> dict:
        """Return the list of CastMember objects with visible fields only.

        Returns:
            Dictionary containing the list of cast members.
        """
        cast_data = []
        for cid in sorted(self.config.cast_members.keys()):
            cm = self.config.cast_members[cid]
            cast_data.append({
                "cast_id": cm.cast_id,
                "name": cm.name,
                "daily_rate": cm.daily_rate,
                "tier": cm.tier,
                "strength": cm.strength,
            })
        result = {"cast": cast_data}
        self._increment_calls()
        return result

    @tool
    def view_crew(self) -> dict:
        """Return the list of CrewDepartment objects with visible fields only.

        Returns:
            Dictionary containing the list of crew departments.
        """
        crew_data = []
        for did in sorted(self.config.crew_departments.keys()):
            dept = self.config.crew_departments[did]
            crew_data.append({
                "dept_id": dept.dept_id,
                "name": dept.name,
                "base_daily_cost": dept.base_daily_cost,
                "quality_multiplier": dept.quality_multiplier,
            })
        result = {"crew": crew_data}
        self._increment_calls()
        return result

    @tool
    def view_locations(self) -> dict:
        """Return the list of Location objects with visible fields only.

        Returns:
            Dictionary containing the list of locations.
        """
        loc_data = []
        for lid in sorted(self.config.locations.keys()):
            loc = self.config.locations[lid]
            loc_data.append({
                "location_id": loc.location_id,
                "name": loc.name,
                "type": loc.type,
                "daily_cost": loc.daily_cost,
            })
        result = {"locations": loc_data}
        self._increment_calls()
        return result

    @tool
    def view_budget(self) -> dict:
        """Return a budget topsheet.

        Shows total budget, remaining budget, and a breakdown per department
        of how much has been allocated, spent, and remains.

        Returns:
            Dictionary with budget overview and per-department details.
        """
        result = self._build_budget_topsheet()
        self._increment_calls()
        return result

    @tool
    def adjust_budget(self, department_id: str, amount: float) -> dict:
        """Move budget into or out of a department's allocation.

        A positive amount increases the target department's allocation (money
        moves from the unallocated remaining budget). A negative amount
        decreases it (money returns to the unallocated pool). Total budget
        (sum of all allocations + remaining_budget) is conserved.

        Args:
            department_id: One of: cast, camera, grip_electric, art, sound,
                           costume, locations, post_production.
            amount: Positive to increase allocation, negative to decrease.
                    Must not make the department's allocation negative and
                    must not drop post_production below 5% of total budget.

        Returns:
            Updated budget topsheet.

        Raises:
            ValueError: If constraints are violated.
        """
        if department_id not in self.config.budget_allocations:
            raise ValueError(
                f"Unknown department '{department_id}'. Must be one of: "
                f"{', '.join(sorted(self.config.budget_allocations.keys()))}."
            )

        if amount == 0:
            result = self._build_budget_topsheet()
            self._increment_calls()
            return result

        current = self.config.budget_allocations[department_id]
        new_allocation = current + amount
        if new_allocation < 0:
            raise ValueError(
                f"Cannot reduce '{department_id}' allocation: new allocation "
                f"${new_allocation:.2f} would be negative."
            )

        # Post-production minimum: 5% of total budget
        if department_id == "post_production":
            post_min = 0.05 * self.config.total_budget
            if new_allocation < post_min:
                raise ValueError(
                    f"Cannot set post_production to ${new_allocation:.2f}: "
                    f"minimum is ${post_min:.2f} (5% of total budget)."
                )

        # Check that remaining_budget is sufficient when increasing
        if amount > 0 and amount > self.config.remaining_budget:
            raise ValueError(
                f"Insufficient remaining budget (${self.config.remaining_budget:.2f}) "
                f"to increase '{department_id}' by ${amount:.2f}."
            )

        # Apply: adjusting a department allocation moves money to/from
        # remaining_budget (the unallocated pool), conserving total_budget.
        self.config.budget_allocations[department_id] = new_allocation
        self.config.remaining_budget -= amount

        result = self._build_budget_topsheet()
        self._increment_calls()
        return result

    @tool
    def schedule_scene(self, scene_id: str, start_day: int,
                       cast_assignments: Dict[str, str], location_id: str) -> dict:
        """Schedule a scene for shooting.

        Preconditions:
            - start_day >= current_day and <= 30
            - Scene not already scheduled
            - No overlap with existing schedule
            - All cast members available on all shoot days
            - Location permit covers the full shoot
            - Sufficient remaining budget

        Args:
            scene_id: Which scene to schedule (e.g., 'scene_01').
            start_day: The day shooting begins (>= current_day, <= 30).
            cast_assignments: Dict mapping required cast role IDs to cast
                              member IDs. Must cover all required cast.
            location_id: Which location to use (e.g., 'loc_01').

        Returns:
            Summary of the created ScheduleEntry.

        Raises:
            ValueError: If any precondition is violated.
        """
        if self.config.schedule_locked:
            raise ValueError("Schedule is locked. Cannot schedule new scenes.")

        # Validate scene
        if scene_id not in self.config.scenes:
            raise ValueError(f"Unknown scene '{scene_id}'.")
        scene = self.config.scenes[scene_id]

        # Not already scheduled
        if any(e.scene_id == scene_id for e in self.config.schedule_entries):
            raise ValueError(f"Scene '{scene_id}' is already scheduled.")

        # Validate location
        if location_id not in self.config.locations:
            raise ValueError(f"Unknown location '{location_id}'.")
        loc = self.config.locations[location_id]

        # Validate start_day
        if start_day < self.config.current_day:
            raise ValueError(
                f"start_day ({start_day}) must be >= current_day "
                f"({self.config.current_day})."
            )
        if start_day < 1 or start_day > 30:
            raise ValueError("start_day must be between 1 and 30.")

        # Validate cast_assignments covers all required cast
        required = set(scene.required_cast)
        assigned_keys = set(cast_assignments.keys())
        assigned_values = set(cast_assignments.values())
        if assigned_keys != required:
            missing = required - assigned_keys
            extra = assigned_keys - required
            parts = []
            if missing:
                parts.append(f"Missing roles: {sorted(missing)}")
            if extra:
                parts.append(f"Unexpected roles: {sorted(extra)}")
            raise ValueError(
                f"cast_assignments must exactly cover required cast "
                f"{sorted(required)}. {'; '.join(parts)}"
            )

        # Validate cast members exist
        for cid in assigned_values:
            if cid not in self.config.cast_members:
                raise ValueError(f"Unknown cast member '{cid}'.")

        # Calculate occupied days
        num_calendar_days = self._get_calendar_days(scene.duration_days)
        shoot_days = list(range(start_day, start_day + num_calendar_days))

        # Check cast availability
        assigned_cast_list = sorted(assigned_values)
        for cid in assigned_cast_list:
            cm = self.config.cast_members[cid]
            for d in shoot_days:
                if d < cm.hidden_available_start or d > cm.hidden_available_end:
                    raise ValueError(
                        f"{cm.name} is unavailable on day {d} — "
                        f"prior commitment conflicts."
                    )

        # Check location permit
        for d in shoot_days:
            if d < loc.hidden_permit_start or d > loc.hidden_permit_end:
                raise ValueError(
                    f"Location {loc.name} permit not valid for day {d} — "
                    f"permits run from day {loc.hidden_permit_start} to "
                    f"day {loc.hidden_permit_end}."
                )

        # Check no overlap
        for d in shoot_days:
            if d in self.config.occupied_days:
                conflicting = self.config.occupied_days[d]
                raise ValueError(
                    f"Day {d} is already occupied by scene '{conflicting}'."
                )

        # Compute cost
        daily_cost, cost_breakdown = self._compute_daily_cost(
            assigned_cast_list, location_id
        )
        total_cost = daily_cost * scene.duration_days

        # Check budget
        if total_cost > self.config.remaining_budget:
            raise ValueError(
                f"Insufficient budget. Scene costs ${total_cost:.2f} but "
                f"only ${self.config.remaining_budget:.2f} remaining."
            )

        # --- All checks passed ---

        # Deduct cost
        self.config.remaining_budget -= total_cost

        # Track per-department spending
        for dept_id, unit_cost in cost_breakdown.items():
            if dept_id in self.config.budget_spent:
                dept_spend = unit_cost * scene.duration_days
                self.config.budget_spent[dept_id] += dept_spend

        # Create entry
        entry = ScheduleEntry(
            entry_id=self.config.next_entry_id,
            scene_id=scene_id,
            start_day=start_day,
            assigned_cast=assigned_cast_list,
            assigned_depts=list(DEPARTMENT_IDS),
            location_id=location_id,
            daily_cost=daily_cost,
        )
        self.config.schedule_entries.append(entry)
        self.config.next_entry_id += 1

        # Mark occupied days
        for d in shoot_days:
            self.config.occupied_days[d] = scene_id

        self.config.scenes_completed += 1

        # Advance current_day
        new_day = start_day + num_calendar_days
        if new_day > self.config.current_day:
            self.config.current_day = new_day

        # Update crew fatigue
        for dept_id in DEPARTMENT_IDS:
            dept = self.config.crew_departments[dept_id]
            if dept.last_work_day > 0 and start_day > dept.last_work_day + 1:
                dept.fatigue_counter = 0
            dept.fatigue_counter += num_calendar_days
            dept.last_work_day = max(dept.last_work_day,
                                     start_day + num_calendar_days - 1)

        result = {
            "entry_id": entry.entry_id,
            "scene_id": scene_id,
            "title": scene.title,
            "start_day": start_day,
            "end_day": start_day + num_calendar_days - 1,
            "duration_days": scene.duration_days,
            "assigned_cast": assigned_cast_list,
            "location_id": location_id,
            "daily_cost": daily_cost,
            "total_cost": round(total_cost, 2),
            "remaining_budget": round(self.config.remaining_budget, 2),
        }
        self._increment_calls()
        return result

    @tool
    def remove_scene(self, entry_id: int) -> dict:
        """Remove a previously scheduled scene.

        Refunds 80% of its cost (20% rescheduling penalty). Resets crew
        fatigue counters appropriately.

        Args:
            entry_id: The entry_id of the ScheduleEntry to remove.

        Returns:
            Success message with refund amount.

        Raises:
            ValueError: If the entry does not exist or schedule is locked.
        """
        if self.config.schedule_locked:
            raise ValueError("Schedule is locked. Cannot remove scenes.")

        # Find entry
        entry = None
        for e in self.config.schedule_entries:
            if e.entry_id == entry_id:
                entry = e
                break
        if entry is None:
            raise ValueError(f"No schedule entry with entry_id={entry_id}.")

        scene = self.config.scenes[entry.scene_id]
        num_days = self._get_calendar_days(scene.duration_days)

        # Refund 80%
        total_original_cost = entry.daily_cost * scene.duration_days
        refund = total_original_cost * 0.8

        # Remove occupied days
        shoot_days = list(range(entry.start_day, entry.start_day + num_days))
        for d in shoot_days:
            if (d in self.config.occupied_days and
                    self.config.occupied_days[d] == entry.scene_id):
                del self.config.occupied_days[d]

        # Refund budget
        self.config.remaining_budget += refund

        # Restore department spending (80% refund)
        assigned_cast_list = entry.assigned_cast
        daily_cost, cost_breakdown = self._compute_daily_cost(
            assigned_cast_list, entry.location_id
        )
        for dept_id, unit_cost in cost_breakdown.items():
            if dept_id in self.config.budget_spent:
                refund_spend = unit_cost * scene.duration_days * 0.8
                self.config.budget_spent[dept_id] -= refund_spend
                if self.config.budget_spent[dept_id] < 0:
                    self.config.budget_spent[dept_id] = 0.0

        # Remove entry
        self.config.schedule_entries = [
            e for e in self.config.schedule_entries if e.entry_id != entry_id
        ]
        self.config.scenes_completed -= 1

        # Recalculate fatigue
        self._recalc_crew_fatigue()

        result = {
            "message": f"Removed scene '{entry.scene_id}' (entry {entry_id}).",
            "refund_amount": round(refund, 2),
            "remaining_budget": round(self.config.remaining_budget, 2),
        }
        self._increment_calls()
        return result

    @tool
    def view_schedule(self) -> dict:
        """Return a chronologically ordered view of the schedule.

        Returns:
            Dictionary with entries list, current_day, scenes_completed,
            and calendar view.
        """
        result = self._build_schedule_summary()
        self._increment_calls()
        return result

    @tool
    def test_screening(self) -> dict:
        """Run a mid-production quality assessment.

        Costs $15,000. Fails if budget insufficient or fewer than 6 scenes
        scheduled. Returns QualityBreakdown computed from scheduled scenes
        only. post_production_score is None until all 12 scenes scheduled.

        Returns:
            QualityBreakdown dictionary.

        Raises:
            ValueError: If insufficient budget or too few scenes.
        """
        if self.config.remaining_budget < 15000:
            raise ValueError(
                f"Insufficient budget. Need $15,000 but only "
                f"${self.config.remaining_budget:.2f} remaining."
            )
        if self.config.scenes_completed < 6:
            raise ValueError(
                f"Too early. Need at least 6 scenes scheduled "
                f"(currently {self.config.scenes_completed})."
            )

        self.config.remaining_budget -= 15000.0
        quality = self._compute_quality(partial=True)
        result = quality.model_dump()
        if self.config.scenes_completed < 12:
            result["post_production_score"] = None

        self._increment_calls()
        return result

    @tool
    def produce_film(self) -> dict:
        """Lock the schedule and compute final film quality.

        Precondition: All 12 scenes must be scheduled.

        Returns:
            Full QualityBreakdown.

        Raises:
            ValueError: If not all scenes scheduled or already produced.
        """
        if self.config.schedule_locked:
            raise ValueError("Film has already been produced.")
        if self.config.scenes_completed < 12:
            raise ValueError(
                f"Cannot produce: only {self.config.scenes_completed}/12 "
                f"scenes scheduled."
            )

        self.config.schedule_locked = True
        quality = self._compute_quality(partial=False)
        self.config.final_quality_score = quality.overall_score
        self.config.film_produced = True
        self.config.is_active = False

        result = quality.model_dump()
        self._increment_calls()
        return result

    @tool
    def status(self) -> dict:
        """Return a read-only snapshot of the current state.

        Returns:
            Dictionary with production status fields.
        """
        result = {
            "is_active": self.config.is_active,
            "current_day": self.config.current_day,
            "remaining_budget": round(self.config.remaining_budget, 2),
            "scenes_completed": self.config.scenes_completed,
            "total_calls": self.config.total_calls,
            "call_limit": self.config.call_limit,
            "target_quality": self.config.target_quality,
            "film_produced": self.config.film_produced,
            "final_quality_score": self.config.final_quality_score,
            "schedule_locked": self.config.schedule_locked,
        }
        self._increment_calls()
        return result


TOOL_CLASS = WorkingTitle
