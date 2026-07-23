"""
SilverScreen — Film Studio Simulation

A film production studio simulation where the assistant manages Silver Screen Studios
for 8 seasons, producing films, hiring talent, allocating budgets, and releasing films.
"""

from __future__ import annotations

import math
import random
from typing import Dict, List, Optional

from pydantic import BaseModel, Field
from src.utils.decorator import tool


# ══════════════════════════════════════════════════════════════════
# Database Schema — Pydantic v2 Models
# ══════════════════════════════════════════════════════════════════

VALID_GENRES = ["Action", "Comedy", "Drama", "Horror", "SciFi", "Romance", "Thriller", "Animation"]
VALID_ROLES = ["director", "lead_actor", "supporting_actor"]
VALID_WINDOWS = ["Spring", "Summer", "Fall", "Winter"]
VALID_TALENT_TYPES = ["actor", "director", None]

# Genre base appeal (hidden from user, used internally)
GENRE_BASE_APPEAL = {
    "Action": 1.10,
    "Comedy": 0.95,
    "Drama": 0.90,
    "Horror": 0.85,
    "SciFi": 1.00,
    "Romance": 0.90,
    "Thriller": 1.00,
    "Animation": 1.05,
}

# Genre popularity cycle: season -> (hot_genre, cold_genre)
GENRE_CYCLE = {
    1: ("Action", "Romance"),
    2: ("Comedy", "Horror"),
    3: ("Drama", "Action"),
    4: ("SciFi", "Comedy"),
    5: ("Romance", "Drama"),
    6: ("Horror", "SciFi"),
    7: ("Thriller", "Animation"),
    8: ("Animation", "Thriller"),
}


def _clamp(value: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, value))


def _genre_cycle_multiplier(season: int, genre: str) -> float:
    """Return the genre popularity multiplier for a given season and genre."""
    if season < 1 or season > 8:
        return 1.0
    hot, cold = GENRE_CYCLE[season]
    if genre == hot:
        return 1.4
    if genre == cold:
        return 0.6
    return 1.0


def _marketing_multiplier(mkt_pct: float) -> float:
    """S-curve marketing multiplier."""
    return 0.2 + 0.8 / (1.0 + math.exp(-12.0 * (mkt_pct - 0.12)))


class TalentModel(BaseModel):
    """A single talent (actor or director) in the simulation."""
    name: str = Field(..., description="Unique public name")
    role: str = Field(..., description="'actor' or 'director'")
    tier: str = Field(..., description="'A-list', 'B-list', 'C-list', or 'Rising'")
    base_fee: float = Field(..., ge=0, description="Cost to hire in budget units")
    tier_label: str = Field("", description="Qualitative hint about talent's strengths")
    star_power: float = Field(0.0, ge=0, le=100, description="Hidden commercial drawing power")
    artistic_rating: float = Field(0.0, ge=0, le=100, description="Hidden critical respect")
    genre_affinities: List[str] = Field(default_factory=list, description="Hidden genre affinities (1-3)")
    genre_negatives: List[str] = Field(default_factory=list, description="Hidden genres where talent performs poorly")
    fatigue: float = Field(0.0, ge=0, le=100, description="Hidden fatigue level")
    available: bool = Field(True, description="Whether talent is free to hire currently")
    available_from_season: int = Field(0, description="Season from which talent becomes available again")


class FilmModel(BaseModel):
    """A film project, from development through release."""
    film_id: str = Field(..., description="Unique identifier, e.g., 'film_001'")
    season_produced: int = Field(0, description="Season in which the film was released")
    title: str = Field("", description="Film title (auto-generated)")
    genre: str = Field("", description="Genre of the film")
    director: Optional[str] = Field(None, description="Hired director name")
    lead_actor: Optional[str] = Field(None, description="Hired lead actor name")
    supporting_actor: Optional[str] = Field(None, description="Optional supporting actor name")
    budget_allocations: Dict[str, float] = Field(default_factory=lambda: {"atl": 0.0, "btl": 0.0, "post": 0.0, "marketing": 0.0})
    total_budget: float = Field(0.0, ge=0, description="Total production budget (sum of allocations)")
    release_window: Optional[str] = Field(None, description="Release window, one of Spring/Summer/Fall/Winter")
    quality_score: float = Field(50.0, ge=0, le=100, description="Hidden baseline quality")
    critic_score: float = Field(0.0, ge=0, le=100, description="Hidden critic score until get_film_results()")
    audience_score: float = Field(0.0, ge=0, le=100, description="Hidden audience score until get_film_results()")
    box_office: float = Field(0.0, ge=0, description="Hidden box office revenue until get_film_results()")
    awards_eligible: bool = Field(False, description="Whether film is eligible for awards")
    award_won: bool = Field(False, description="Whether the film won an award")
    status: str = Field("in_development", description="'in_development', 'in_production', 'released', or 'cancelled'")
    budget_allocated: bool = Field(False, description="Whether budget has been allocated for this film")


class AudienceTrendModel(BaseModel):
    """Audience genre popularity trend state."""
    current_cycle_position: int = Field(1, ge=1, le=8, description="Current position in the genre cycle (1-8)")


class SilverScreenScenario(BaseModel):
    """Top-level scenario model holding the complete simulation state."""
    # Studio state
    studio_name: str = Field("Silver Screen Studios", description="Studio name (always fixed)")
    season: int = Field(1, ge=1, le=8, description="Current production season (1-8)")
    budget: float = Field(100.0, ge=0, description="Available production funds in units ($10M per unit)")
    total_revenue: float = Field(0.0, ge=0, description="Cumulative box office revenue across all films")
    reputation: float = Field(30.0, ge=0, le=100, description="Hidden studio reputation (0-100)")
    films_produced: int = Field(0, ge=0, description="Count of films released")
    cumulative_critic_avg: float = Field(0.0, ge=0, le=100, description="Average critic score across all films")
    awards_won: int = Field(0, ge=0, description="Count of awards won")
    bankrupt: bool = Field(False, description="Whether the studio is bankrupt")
    completed: bool = Field(False, description="Whether all 8 seasons are complete")
    film_counter: int = Field(0, ge=0, description="Counter for generating film IDs")

    # Current film in development
    current_film: Optional[FilmModel] = Field(None, description="Currently active film project")

    # Released films
    released_films: List[FilmModel] = Field(default_factory=list, description="All released films")

    # Talent pool
    all_talent: Dict[str, TalentModel] = Field(default_factory=dict, description="Master list of all talent by name")

    # Chemistry matrix: actor_name -> {director_name: bonus}
    chemistry_matrix: Dict[str, Dict[str, float]] = Field(default_factory=dict, description="Asymmetric actor-director chemistry bonuses")

    # Audience trend
    audience_trend: AudienceTrendModel = Field(default_factory=AudienceTrendModel, description="Audience genre popularity cycle")

    # Notes
    notes: List[str] = Field(default_factory=list, description="Free-text notes recorded by the assistant")

    # Deterministic RNG seed
    rng_seed: int = Field(42, description="Seed for deterministic random number generation")
    rng_call_count: int = Field(0, ge=0, description="Count of RNG calls for determinism")


# ══════════════════════════════════════════════════════════════════
# Reference Data — Talent Rosters
# ══════════════════════════════════════════════════════════════════

ACTORS_DATA = [
    {"name": "Marcus Chen", "tier": "A-list", "base_fee": 22, "star_power": 88, "artistic_rating": 72,
     "genre_affinities": ["Action", "Thriller"], "genre_negatives": [],
     "tier_label": "Electric screen presence in high-octane roles"},
    {"name": "Sofia Velez", "tier": "A-list", "base_fee": 20, "star_power": 82, "artistic_rating": 90,
     "genre_affinities": ["Drama", "Romance"], "genre_negatives": [],
     "tier_label": "Award-winning depth in character-driven stories"},
    {"name": "James Okafor", "tier": "A-list", "base_fee": 18, "star_power": 78, "artistic_rating": 68,
     "genre_affinities": ["Action", "SciFi"], "genre_negatives": [],
     "tier_label": "Commanding physical performances in spectacles"},
    {"name": "Elena Rossi", "tier": "A-list", "base_fee": 19, "star_power": 80, "artistic_rating": 85,
     "genre_affinities": ["Drama", "Romance"], "genre_negatives": [],
     "tier_label": "Devastating emotional range in intimate dramas"},
    {"name": "Kenji Tanaka", "tier": "B-list", "base_fee": 12, "star_power": 60, "artistic_rating": 75,
     "genre_affinities": ["Thriller", "Drama"], "genre_negatives": [],
     "tier_label": "Intense, brooding presence in psychological roles"},
    {"name": "Priya Sharma", "tier": "B-list", "base_fee": 11, "star_power": 58, "artistic_rating": 82,
     "genre_affinities": ["Comedy", "Drama"], "genre_negatives": [],
     "tier_label": "Sharp comic timing with surprising dramatic depth"},
    {"name": "Liam Gallagher", "tier": "B-list", "base_fee": 10, "star_power": 65, "artistic_rating": 45,
     "genre_affinities": ["Action", "SciFi"], "genre_negatives": [],
     "tier_label": "Reliable action star with natural charisma"},
    {"name": "Amara Obi", "tier": "B-list", "base_fee": 9, "star_power": 52, "artistic_rating": 78,
     "genre_affinities": ["Horror", "Thriller"], "genre_negatives": [],
     "tier_label": "Chilling performances that haunt audiences"},
    {"name": "Diego Fernandez", "tier": "B-list", "base_fee": 8, "star_power": 48, "artistic_rating": 55,
     "genre_affinities": ["Comedy", "Romance"], "genre_negatives": [],
     "tier_label": "Warm, charming presence in lighthearted fare"},
    {"name": "Yuki Sato", "tier": "C-list", "base_fee": 5, "star_power": 30, "artistic_rating": 62,
     "genre_affinities": ["Horror", "Animation"], "genre_negatives": [],
     "tier_label": "Versatile voice and physical performer"},
    {"name": "Zara Patel", "tier": "C-list", "base_fee": 4, "star_power": 28, "artistic_rating": 70,
     "genre_affinities": ["Drama", "Comedy"], "genre_negatives": [],
     "tier_label": "Promising newcomer with natural authenticity"},
    {"name": "Tom Erikson", "tier": "C-list", "base_fee": 3, "star_power": 25, "artistic_rating": 40,
     "genre_affinities": ["Action", "SciFi"], "genre_negatives": [],
     "tier_label": "Solid supporting actor with action background"},
    {"name": "Maya Johansson", "tier": "C-list", "base_fee": 4, "star_power": 22, "artistic_rating": 58,
     "genre_affinities": ["Romance", "Comedy"], "genre_negatives": [],
     "tier_label": "Bright young talent with romantic lead potential"},
    {"name": "Samir Khalil", "tier": "C-list", "base_fee": 3, "star_power": 20, "artistic_rating": 45,
     "genre_affinities": ["Thriller", "Animation"], "genre_negatives": [],
     "tier_label": "Character actor with surprising range"},
    {"name": "Alex Dumont", "tier": "C-list", "base_fee": 3, "star_power": 18, "artistic_rating": 30,
     "genre_affinities": ["Action"], "genre_negatives": ["Romance"],
     "tier_label": "Dependable character actor in utility roles"},
    {"name": "Nina Petrov", "tier": "Rising", "base_fee": 2, "star_power": 18, "artistic_rating": 60,
     "genre_affinities": ["Drama"], "genre_negatives": [],
     "tier_label": "Raw talent waiting for the right breakout role"},
    {"name": "Oliver Hughes", "tier": "Rising", "base_fee": 1, "star_power": 15, "artistic_rating": 35,
     "genre_affinities": ["Comedy"], "genre_negatives": [],
     "tier_label": "Up-and-coming comedian with natural timing"},
    {"name": "Ruby Torres", "tier": "Rising", "base_fee": 2, "star_power": 20, "artistic_rating": 55,
     "genre_affinities": ["Horror"], "genre_negatives": [],
     "tier_label": "Fearless newcomer drawn to challenging genre work"},
    {"name": "Chen Wei", "tier": "Rising", "base_fee": 1, "star_power": 12, "artistic_rating": 50,
     "genre_affinities": ["Action", "SciFi"], "genre_negatives": [],
     "tier_label": "Stunt-trained actor with martial arts expertise"},
    {"name": "Isabel Cruz", "tier": "Rising", "base_fee": 2, "star_power": 16, "artistic_rating": 65,
     "genre_affinities": ["Drama", "Romance"], "genre_negatives": [],
     "tier_label": "Theatre-trained actress with classical foundation"},
]

DIRECTORS_DATA = [
    {"name": "Catherine Moreau", "tier": "A-list", "base_fee": 18, "star_power": 72, "artistic_rating": 92,
     "genre_affinities": ["Drama", "Romance"], "genre_negatives": [],
     "tier_label": "Acclaimed auteur of emotionally rich cinema"},
    {"name": "David Kim", "tier": "A-list", "base_fee": 16, "star_power": 78, "artistic_rating": 80,
     "genre_affinities": ["Action", "SciFi"], "genre_negatives": [],
     "tier_label": "Visionary director of breathtaking set pieces"},
    {"name": "Rachel Torres", "tier": "A-list", "base_fee": 15, "star_power": 70, "artistic_rating": 85,
     "genre_affinities": ["Horror", "Thriller"], "genre_negatives": [],
     "tier_label": "Master of tension and atmospheric storytelling"},
    {"name": "Olu Adebayo", "tier": "B-list", "base_fee": 9, "star_power": 45, "artistic_rating": 72,
     "genre_affinities": ["Drama", "Comedy"], "genre_negatives": [],
     "tier_label": "Rising director with a keen eye for authentic stories"},
    {"name": "Ingrid Larsen", "tier": "B-list", "base_fee": 8, "star_power": 42, "artistic_rating": 68,
     "genre_affinities": ["Action", "SciFi"], "genre_negatives": [],
     "tier_label": "Genre director with surprising narrative ambition"},
    {"name": "Marco Bellini", "tier": "B-list", "base_fee": 7, "star_power": 38, "artistic_rating": 60,
     "genre_affinities": ["Comedy", "Romance"], "genre_negatives": [],
     "tier_label": "Ensures every scene sparkles with wit and warmth"},
    {"name": "Suki Hayashi", "tier": "C-list", "base_fee": 4, "star_power": 25, "artistic_rating": 55,
     "genre_affinities": ["Horror", "Animation"], "genre_negatives": [],
     "tier_label": "Visual stylist with a gift for unsettling imagery"},
    {"name": "Brett Morrison", "tier": "C-list", "base_fee": 3, "star_power": 22, "artistic_rating": 35,
     "genre_affinities": ["Action", "Thriller"], "genre_negatives": [],
     "tier_label": "Experienced second-unit director stepping up"},
    {"name": "Amina Diallo", "tier": "Rising", "base_fee": 2, "star_power": 15, "artistic_rating": 70,
     "genre_affinities": ["Drama", "Romance"], "genre_negatives": [],
     "tier_label": "Sundance-winning short filmmaker with promise"},
    {"name": "Leo Park", "tier": "Rising", "base_fee": 1, "star_power": 18, "artistic_rating": 45,
     "genre_affinities": ["SciFi", "Action"], "genre_negatives": [],
     "tier_label": "Music video veteran with bold visual instincts"},
]

# Map tier to reputation threshold
TIER_REPUTATION_THRESHOLDS = {
    "A-list": 51,
    "B-list": 21,
    "C-list": 0,
    "Rising": 0,
}

# Map tier to human-readable label
REPUTATION_LABELS = {
    (0, 20): "struggling — few top talents are willing to work with you",
    (21, 50): "a rising player in the industry",
    (51, 80): "a respected studio with growing influence",
    (81, 100): "a premier destination for the industry's biggest names",
}

DATABASE_SCHEMA = [TalentModel, FilmModel, AudienceTrendModel, SilverScreenScenario]


# ══════════════════════════════════════════════════════════════════
# Environment Class
# ══════════════════════════════════════════════════════════════════

class SilverScreen:
    """Film Studio Simulation — manage Silver Screen Studios for 8 seasons."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = SilverScreenScenario(**config)

        # Initialize talent pool if empty (first-time setup)
        if not self.config.all_talent:
            self._init_talent_pool()
            self._init_chemistry_matrix()

    # ── Private Helpers ───────────────────────────────────────────

    def _rng(self) -> random.Random:
        """Return a deterministic RNG seeded from self.config."""
        seed = self.config.rng_seed + self.config.rng_call_count
        self.config.rng_call_count += 1
        return random.Random(seed)

    def _init_talent_pool(self) -> None:
        """Populate the master talent list from reference data."""
        for d in ACTORS_DATA:
            t = TalentModel(
                name=d["name"],
                role="actor",
                tier=d["tier"],
                base_fee=float(d["base_fee"]),
                tier_label=d["tier_label"],
                star_power=float(d["star_power"]),
                artistic_rating=float(d["artistic_rating"]),
                genre_affinities=list(d["genre_affinities"]),
                genre_negatives=list(d.get("genre_negatives", [])),
                fatigue=0.0,
                available=True,
                available_from_season=0,
            )
            self.config.all_talent[t.name] = t

        for d in DIRECTORS_DATA:
            t = TalentModel(
                name=d["name"],
                role="director",
                tier=d["tier"],
                base_fee=float(d["base_fee"]),
                tier_label=d["tier_label"],
                star_power=float(d["star_power"]),
                artistic_rating=float(d["artistic_rating"]),
                genre_affinities=list(d["genre_affinities"]),
                genre_negatives=list(d.get("genre_negatives", [])),
                fatigue=0.0,
                available=True,
                available_from_season=0,
            )
            self.config.all_talent[t.name] = t

    def _init_chemistry_matrix(self) -> None:
        """Precompute the asymmetric actor-director chemistry matrix.

        Chemistry for actor A and director D: base_chemistry = random(5, 15)
        seeded by the pair, then scaled by min(actor_star_power/100, director_artistic_rating/100).
        The matrix stores both directions: A→D and D→A, but the applied bonus
        is max(actor_bonus, director_bonus) where each is computed separately.
        """
        actors = [t for t in self.config.all_talent.values() if t.role == "actor"]
        directors = [t for t in self.config.all_talent.values() if t.role == "director"]

        for actor in actors:
            self.config.chemistry_matrix[actor.name] = {}
            for director in directors:
                pair_seed = sum(ord(c) for c in actor.name + "|" + director.name) % (2**31)
                rng = random.Random(pair_seed)
                base_chem = rng.uniform(5.0, 15.0)

                # Actor -> Director bonus: scaled by min(actor's star_power, director's artistic)
                scale_a = min(actor.star_power / 100.0, director.artistic_rating / 100.0)
                bonus_a_to_d = base_chem * scale_a

                # Director -> Actor bonus: scaled by min(director's star_power, actor's artistic)
                scale_d = min(director.star_power / 100.0, actor.artistic_rating / 100.0)
                bonus_d_to_a = base_chem * scale_d

                # Store as tuple/list of [bonus_from_actor, bonus_from_director]
                # The applied bonus = max of the two
                self.config.chemistry_matrix[actor.name][director.name] = max(bonus_a_to_d, bonus_d_to_a)

    def _get_reputation_label(self) -> str:
        """Return a qualitative label for the studio's current reputation."""
        rep = self.config.reputation
        if rep <= 20:
            return f"Your studio is struggling — few top talents are willing to work with you (Reputation: {rep:.0f})"
        elif rep <= 50:
            return f"Your studio is seen as a rising player in the industry (Reputation: {rep:.0f})"
        elif rep <= 80:
            return f"Your studio is a respected studio with growing influence (Reputation: {rep:.0f})"
        else:
            return f"Your studio is a premier destination for the industry's biggest names (Reputation: {rep:.0f})"

    def _get_accessible_tiers(self) -> List[str]:
        """Return list of tier names accessible given current reputation."""
        rep = self.config.reputation
        accessible = ["Rising", "C-list"]
        if rep >= 21:
            accessible.append("B-list")
        if rep >= 51:
            accessible.append("A-list")
        return accessible

    def _get_talent(self, name: str) -> Optional[TalentModel]:
        """Look up a talent by name."""
        return self.config.all_talent.get(name)

    def _talent_is_available(self, talent: TalentModel) -> bool:
        """Check if a talent is currently available, considering reputation and cooldown."""
        accessible_tiers = self._get_accessible_tiers()
        if talent.tier not in accessible_tiers:
            return False
        if not talent.available:
            return False
        if talent.available_from_season > self.config.season:
            return False
        return True

    def _get_available_talent_list(self, talent_type: Optional[str] = None) -> List[dict]:
        """Return list of available talent summaries."""
        result = []
        for t in self.config.all_talent.values():
            if talent_type and t.role != talent_type:
                continue
            if not self._talent_is_available(t):
                continue
            result.append({
                "name": t.name,
                "role": t.role,
                "tier": t.tier,
                "base_fee": t.base_fee,
                "tier_label": t.tier_label,
                "available": True,
            })
        # Sort deterministically by name
        result.sort(key=lambda x: x["name"])
        return result

    def _compute_quality_score(self, film: FilmModel) -> float:
        """Compute the hidden quality_score for a film based on budget, talent, chemistry, genre fit."""
        total = film.total_budget
        if total <= 0:
            return 50.0

        # ── 1. Budget allocation penalty ──
        atl_ratio = film.budget_allocations["atl"] / total
        btl_ratio = film.budget_allocations["btl"] / total
        post_ratio = film.budget_allocations["post"] / total
        mkt_ratio = film.budget_allocations["marketing"] / total

        # Genre-specific optimal adjustments
        genre = film.genre
        opt_atl = 0.25
        opt_btl = 0.50
        opt_post = 0.125
        opt_mkt = 0.125

        if genre == "Animation":
            opt_post = 0.175
            # Shift ATL/BTL slightly to accommodate
            opt_atl = 0.24
            opt_btl = 0.46
            opt_mkt = 0.125
        elif genre == "Action":
            opt_btl = 0.55
            opt_atl = 0.22
            opt_post = 0.115
            opt_mkt = 0.115
        elif genre == "Drama":
            opt_atl = 0.30
            opt_btl = 0.45
            opt_post = 0.125
            opt_mkt = 0.125

        # Compute deviation penalty using quadratic penalty
        penalty = 0.0
        penalty += (abs(atl_ratio - opt_atl) * 100) ** 1.5 * 0.08
        penalty += (abs(btl_ratio - opt_btl) * 100) ** 1.5 * 0.08
        penalty += (abs(post_ratio - opt_post) * 100) ** 1.5 * 0.10
        penalty += (abs(mkt_ratio - opt_mkt) * 100) ** 1.5 * 0.06

        budget_bonus = max(0, 25 - penalty)

        # ── 2. Talent quality contribution ──
        talents_used = []
        director = None
        if film.director:
            d = self._get_talent(film.director)
            if d:
                director = d
                talents_used.append(d)
        if film.lead_actor:
            a = self._get_talent(film.lead_actor)
            if a:
                talents_used.append(a)
        if film.supporting_actor:
            a = self._get_talent(film.supporting_actor)
            if a:
                talents_used.append(a)

        if talents_used:
            avg_effective_power = 0.0
            avg_effective_artistic = 0.0
            for t in talents_used:
                fatigue_penalty = 0.8 if t.fatigue > 60 else 1.0
                avg_effective_power += t.star_power * fatigue_penalty
                avg_effective_artistic += t.artistic_rating * fatigue_penalty
            avg_effective_power /= len(talents_used)
            avg_effective_artistic /= len(talents_used)
            talent_quality = (avg_effective_power * 0.3 + avg_effective_artistic * 0.7) * 0.3
        else:
            talent_quality = 0.0

        # ── 3. Chemistry bonus ──
        chemistry_bonus = 0.0
        if director and film.lead_actor:
            bonus = self.config.chemistry_matrix.get(film.lead_actor, {}).get(director.name, 0.0)
            chemistry_bonus = bonus * 0.5  # Scale to reasonable range

        # ── 4. Genre affinity bonuses ──
        genre_fit_bonus = 0.0
        for t in talents_used:
            if t.role == "actor":
                if genre in t.genre_affinities:
                    genre_fit_bonus += 5.0
                elif genre in t.genre_negatives:
                    genre_fit_bonus -= 3.0
            elif t.role == "director":
                if genre in t.genre_affinities:
                    genre_fit_bonus += 3.0
                elif genre in t.genre_negatives:
                    genre_fit_bonus -= 2.0

        # ── 5. Base quality ──
        # Also factor in total budget size (more budget = slightly better baseline)
        budget_size_bonus = (total / 80.0) * 5.0

        quality = 50.0 + budget_bonus + talent_quality + chemistry_bonus + genre_fit_bonus + budget_size_bonus
        return _clamp(quality, 10, 95)

    def _compute_critic_score(self, film: FilmModel) -> float:
        """Compute critic score from quality and talent artistic ratings."""
        quality = film.quality_score

        talents_used = []
        if film.director:
            d = self._get_talent(film.director)
            if d:
                talents_used.append(d)
        if film.lead_actor:
            a = self._get_talent(film.lead_actor)
            if a:
                talents_used.append(a)
        if film.supporting_actor:
            a = self._get_talent(film.supporting_actor)
            if a:
                talents_used.append(a)

        if talents_used:
            avg_artistic = sum(
                t.artistic_rating * (0.8 if t.fatigue > 60 else 1.0)
                for t in talents_used
            ) / len(talents_used)
            artistic_factor = avg_artistic / 100.0
        else:
            artistic_factor = 0.5

        # Base appeal of genre
        genre_appeal = GENRE_BASE_APPEAL.get(film.genre, 1.0)

        score = quality * (0.5 + 0.5 * artistic_factor) * genre_appeal
        return _clamp(score)

    def _compute_audience_score(self, film: FilmModel) -> float:
        """Compute audience score from quality, star power, genre cycle, and marketing."""
        quality = film.quality_score
        total = film.total_budget

        talents_used = []
        if film.director:
            d = self._get_talent(film.director)
            if d:
                talents_used.append(d)
        if film.lead_actor:
            a = self._get_talent(film.lead_actor)
            if a:
                talents_used.append(a)
        if film.supporting_actor:
            a = self._get_talent(film.supporting_actor)
            if a:
                talents_used.append(a)

        if talents_used:
            avg_star_power = sum(
                t.star_power * (0.8 if t.fatigue > 60 else 1.0)
                for t in talents_used
            ) / len(talents_used)
            star_factor = avg_star_power / 100.0
        else:
            star_factor = 0.4

        # Genre cycle multiplier
        cycle_mult = _genre_cycle_multiplier(self.config.season, film.genre)

        # Marketing multiplier
        mkt_pct = film.budget_allocations["marketing"] / total if total > 0 else 0.0
        mkt_mult = _marketing_multiplier(mkt_pct)

        score = quality * (0.4 + 0.6 * star_factor) * cycle_mult * mkt_mult
        return _clamp(score)

    def _compute_box_office(self, film: FilmModel) -> float:
        """Compute box office revenue from audience score and multipliers."""
        audience = film.audience_score
        total = film.total_budget

        # Genre cycle multiplier
        cycle_mult = _genre_cycle_multiplier(self.config.season, film.genre)

        # Marketing multiplier
        mkt_pct = film.budget_allocations["marketing"] / total if total > 0 else 0.0
        mkt_mult = _marketing_multiplier(mkt_pct)

        # Awards multiplier
        awards_mult = 1.3 if film.award_won else 1.0

        # Convert audience score (0-100) to revenue units
        # Base: each point of audience score = 0.5 budget units, scaled by multipliers
        revenue = audience * 0.5 * cycle_mult * mkt_mult * awards_mult

        # Also add a base floor based on budget invested
        base_floor = total * 0.3
        revenue = max(revenue, base_floor)

        return round(revenue, 1)

    def _update_reputation(self, critic_score: float, audience_score: float) -> None:
        """Update studio reputation after a film release."""
        delta = (critic_score * 0.4 + audience_score * 0.6 - 50) * 0.3
        self.config.reputation = _clamp(self.config.reputation + delta, 0, 100)

    def _make_talent_unavailable(self, talent_name: str) -> None:
        """Put a talent on cooldown for 2 seasons."""
        talent = self._get_talent(talent_name)
        if talent:
            talent.available = False
            talent.available_from_season = self.config.season + 2
            talent.fatigue = _clamp(talent.fatigue + 15, 0, 100)

    def _make_talent_available(self, talent_name: str) -> None:
        """Make a talent available again."""
        talent = self._get_talent(talent_name)
        if talent:
            talent.available = True
            talent.available_from_season = 0

    def _get_draft_hint(self, film: FilmModel) -> str:
        """Generate a qualitative hint about the film's quality based on budget balance."""
        total = film.total_budget
        if total <= 0:
            return "The project is still in its earliest stages."

        atl_ratio = film.budget_allocations["atl"] / total
        btl_ratio = film.budget_allocations["btl"] / total
        post_ratio = film.budget_allocations["post"] / total
        mkt_ratio = film.budget_allocations["marketing"] / total

        hints = []

        # Check budget balance
        if atl_ratio > 0.40:
            hints.append("The lavish cast is let down by threadbare production values")
        elif atl_ratio < 0.10:
            hints.append("The production may lack the star power to draw audiences")

        if btl_ratio < 0.35:
            hints.append("there are concerns the production values may not match the script's ambition")
        elif btl_ratio > 0.65:
            hints.append("the production feels over-engineered for the story being told")

        if post_ratio < 0.08:
            hints.append("the rushed post-production schedule is raising eyebrows")
        elif post_ratio > 0.25:
            hints.append("the extensive post-production work suggests reshoots or VFX-heavy fixes")

        if mkt_ratio < 0.05:
            hints.append("the marketing campaign feels too restrained")
        elif mkt_ratio > 0.25:
            hints.append("the marketing blitz feels excessive for the scale of the film")

        # Check chemistry hint
        if film.director and film.lead_actor:
            bonus = self.config.chemistry_matrix.get(film.lead_actor, {}).get(film.director, 0.0)
            if bonus > 8:
                hints.append(f"{film.lead_actor} and {film.director} seem to bring out the best in each other")
            elif bonus < 3:
                hints.append(f"{film.lead_actor} and {film.director} have an awkward working relationship")

        if not hints:
            return "Early buzz suggests a solid genre picture with good production balance."
        return ", and ".join(hints) + "."

    def _get_awards_consensus(self, film: FilmModel) -> str:
        """Generate a critical consensus string for the film."""
        critic = film.critic_score
        audience = film.audience_score

        if critic >= 85:
            consensus = "Critics are raving about this film, calling it a masterpiece of modern cinema."
        elif critic >= 75:
            consensus = "Critics praise the film as a well-crafted, engaging piece of entertainment."
        elif critic >= 60:
            consensus = "Critics gave mixed-to-positive reviews, noting solid craftsmanship but few surprises."
        elif critic >= 40:
            consensus = "Critics were divided, with some praising ambition and others noting execution flaws."
        else:
            consensus = "Critics panned the film, citing fundamental problems with the script and direction."

        if audience >= 80:
            consensus += " Audiences loved it, making it a crowd-pleasing hit."
        elif audience >= 60:
            consensus += " Audiences responded positively."
        elif audience >= 40:
            consensus += " Audience reactions were mixed."
        else:
            consensus += " Audiences stayed away in droves."

        return consensus

    def _get_release_announcement(self, film: FilmModel) -> str:
        """Generate a narrative release announcement."""
        critic = film.critic_score
        audience = film.audience_score

        if critic >= 80 and audience >= 80:
            reception = "a massive critical and commercial success"
        elif critic >= 70:
            reception = "well-received by critics"
        elif audience >= 70:
            reception = "a hit with audiences"
        elif critic >= 50 or audience >= 50:
            reception = "a modest performer"
        else:
            reception = "a disappointment"

        award_str = ""
        if film.award_won:
            award_str = f" The film has won an award!"

        return f"{film.title} has been released to {reception}.{award_str}"

    # ── Tools ─────────────────────────────────────────────────────

    @tool
    def get_studio_status(self) -> dict:
        """Return current studio state: season, budget, reputation, films_produced, cumulative revenue, critic avg, awards, and status.

        Returns:
            Dictionary with studio status information.
        """
        if self.config.bankrupt:
            status = "bankrupt"
        elif self.config.completed:
            status = "completed"
        elif self.config.season > 8:
            status = "completed"
        else:
            status = "active"

        return {
            "studio_name": self.config.studio_name,
            "season": self.config.season,
            "budget": round(self.config.budget, 1),
            "reputation_label": self._get_reputation_label(),
            "films_produced": self.config.films_produced,
            "cumulative_revenue": round(self.config.total_revenue, 1),
            "cumulative_critic_avg": round(self.config.cumulative_critic_avg, 1),
            "awards_won": self.config.awards_won,
            "status": status,
        }

    @tool
    def query_available_talent(self, talent_type: Optional[str] = None) -> dict:
        """List all available talent whose tier is accessible given current studio reputation.

        Args:
            talent_type: Optional filter: "actor", "director", or None for all.

        Returns:
            Dictionary with list of available talent, each with name, role, tier, base_fee, tier_label.
        """
        if talent_type is not None and talent_type not in ("actor", "director"):
            return {"result": "Invalid talent type."}

        talent_list = self._get_available_talent_list(talent_type)
        return {"available_talent": talent_list}

    @tool
    def inspect_talent(self, name: str) -> dict:
        """Return detailed visible information for a specific talent.

        Args:
            name: Exact talent name.

        Returns:
            Dictionary with talent details and fatigue hint if applicable.
        """
        talent = self._get_talent(name)
        if talent is None:
            return {"result": "No talent found with that name."}

        fatigue_hint = None
        if talent.fatigue > 60:
            fatigue_hint = f"{talent.name} is running on fumes — they have been overworked recently."
        elif talent.fatigue > 40:
            fatigue_hint = f"{talent.name} has been working consistently lately — they might be running on fumes."
        elif talent.fatigue > 20:
            fatigue_hint = f"{talent.name} seems a bit tired but still professional."

        return {
            "name": talent.name,
            "role": talent.role,
            "tier": talent.tier,
            "base_fee": talent.base_fee,
            "tier_label": talent.tier_label,
            "fatigue_hint": fatigue_hint,
            "available": talent.available,
        }

    @tool
    def develop_film(self, genre: str) -> dict:
        """Start a new film project. Deducts 5 units development cost from studio budget.

        Args:
            genre: One of Action, Comedy, Drama, Horror, SciFi, Romance, Thriller, Animation.

        Returns:
            Dictionary with film_id and status if successful, or error message.
        """
        if genre not in VALID_GENRES:
            return {"result": "Unknown genre."}

        if self.config.current_film is not None:
            return {"result": "A film is already in development. Complete or cancel it first."}

        if self.config.budget < 5.0:
            return {"result": "Studio budget insufficient for development costs."}

        # Deduct development cost
        self.config.budget -= 5.0

        # Generate film ID
        self.config.film_counter += 1
        film_id = f"film_{self.config.film_counter:03d}"

        film = FilmModel(
            film_id=film_id,
            genre=genre,
            title=f"Untitled {genre} Project",
            status="in_development",
            season_produced=0,
        )
        self.config.current_film = film

        return {"film_id": film_id, "status": "in_development"}

    @tool
    def cancel_film(self) -> dict:
        """Cancel the current in-development film. No budget refunded.

        Returns:
            Dictionary with result message.
        """
        if self.config.current_film is None:
            return {"result": "No film project to cancel."}

        self.config.current_film.status = "cancelled"
        self.config.current_film = None
        return {"result": "Film project cancelled."}

    @tool
    def hire_talent(self, film_id: str, role: str, talent_name: str) -> dict:
        """Hire a named talent for the specified role for the film.

        Args:
            film_id: ID of the film in development.
            role: 'director', 'lead_actor', or 'supporting_actor'.
            talent_name: Exact talent name.

        Returns:
            Dictionary with result message.
        """
        if role not in VALID_ROLES:
            return {"result": f"Invalid role '{role}'. Must be one of: director, lead_actor, supporting_actor."}

        # Check film
        film = self.config.current_film
        if film is None or film.film_id != film_id or film.status != "in_development":
            return {"result": "Film not found or not in development."}

        # Check talent exists
        talent = self._get_talent(talent_name)
        if talent is None:
            return {"result": f"Talent '{talent_name}' not found."}

        # Check talent is available
        if not self._talent_is_available(talent):
            return {"result": f"{talent_name} is not currently available."}

        # Check talent role matches requested role
        if role == "director" and talent.role != "director":
            return {"result": f"{talent_name} is not a director."}
        if role in ("lead_actor", "supporting_actor") and talent.role != "actor":
            return {"result": f"{talent_name} is not an actor."}

        # Check supporting actor requires lead actor
        if role == "supporting_actor" and film.lead_actor is None:
            return {"result": "You must hire a lead actor before a supporting actor."}

        # Check if same talent already hired for this role
        if role == "director" and film.director == talent_name:
            return {"result": f"{talent_name} is already hired for this role."}
        if role == "lead_actor" and film.lead_actor == talent_name:
            return {"result": f"{talent_name} is already hired for this role."}
        if role == "supporting_actor" and film.supporting_actor == talent_name:
            return {"result": f"{talent_name} is already hired for this role."}

        # Compute refund FIRST (before budget check, so budget check accounts for refund)
        refund = 0.0
        if role == "director" and film.director is not None:
            old_talent = self._get_talent(film.director)
            if old_talent:
                refund = old_talent.base_fee
        elif role == "lead_actor" and film.lead_actor is not None:
            old_talent = self._get_talent(film.lead_actor)
            if old_talent:
                refund = old_talent.base_fee
        elif role == "supporting_actor" and film.supporting_actor is not None:
            old_talent = self._get_talent(film.supporting_actor)
            if old_talent:
                refund = old_talent.base_fee

        # Check budget (accounting for refund)
        if self.config.budget + refund < talent.base_fee:
            return {"result": f"Insufficient budget to hire {talent_name}."}

        # Handle replacement: refund old talent and make them available
        if refund > 0:
            old_name = None
            if role == "director":
                old_name = film.director
            elif role == "lead_actor":
                old_name = film.lead_actor
            elif role == "supporting_actor":
                old_name = film.supporting_actor
            if old_name:
                old_talent = self._get_talent(old_name)
                if old_talent:
                    old_talent.available = True
                    old_talent.available_from_season = 0

        # Deduct fee (minus refund)
        self.config.budget -= talent.base_fee
        if refund > 0:
            self.config.budget += refund

        # Assign talent to film
        if role == "director":
            film.director = talent_name
        elif role == "lead_actor":
            film.lead_actor = talent_name
        elif role == "supporting_actor":
            film.supporting_actor = talent_name

        # Update film title if director is set
        if film.director and film.genre:
            film.title = f"{film.genre} Film — A {film.director} Film"

        # Make talent unavailable
        self._make_talent_unavailable(talent_name)

        msg = f"{talent_name} hired as {role}."
        if refund > 0:
            old_name = ""
            if role == "director":
                old_name = film.director  # Already replaced
            msg += f" Previous hire refunded ({refund:.0f} units)."
        return {"result": msg}

    @tool
    def allocate_budget(self, film_id: str, atl: float, btl: float, post: float, marketing: float) -> dict:
        """Allocate the film's total production budget across four categories.

        The sum becomes the film's total budget, deducted from studio budget.

        Args:
            film_id: Film ID.
            atl: Above-the-Line spend.
            btl: Below-the-Line spend.
            post: Post-Production spend.
            marketing: Marketing & Distribution spend.

        Returns:
            Dictionary with result message.
        """
        # Check film
        film = self.config.current_film
        if film is None or film.film_id != film_id:
            return {"result": "Film not found."}
        if film.status not in ("in_development", "in_production"):
            return {"result": "Film not found."}

        if film.budget_allocated:
            return {"result": "Budget already allocated for this film."}

        # Validate values
        if atl < 0 or btl < 0 or post < 0 or marketing < 0:
            return {"result": "Allocation values must be non-negative."}

        total = atl + btl + post + marketing
        if total < 10 or total > 80:
            return {"result": "Total budget must be between 10 and 80."}

        if self.config.budget < total:
            return {"result": "Studio budget insufficient."}

        # Deduct from budget
        self.config.budget -= total

        # Set allocations
        film.budget_allocations = {"atl": atl, "btl": btl, "post": post, "marketing": marketing}
        film.total_budget = total
        film.budget_allocated = True
        film.status = "in_production"

        return {"result": f"Budget allocated: {total:.0f} units ({atl:.0f} ATL, {btl:.0f} BTL, {post:.0f} Post, {marketing:.0f} Marketing)."}

    @tool
    def set_release_window(self, film_id: str, window: str) -> dict:
        """Set the release window for the film. Only callable after budget is allocated.

        Args:
            film_id: Film ID.
            window: One of Spring, Summer, Fall, Winter.

        Returns:
            Dictionary with result message.
        """
        if window not in VALID_WINDOWS:
            return {"result": "Unknown release window."}

        film = self.config.current_film
        if film is None or film.film_id != film_id:
            return {"result": "Film not found."}
        if not film.budget_allocated:
            return {"result": "Budget must be allocated before setting a release window."}

        film.release_window = window
        return {"result": f"Release window set to {window}."}

    @tool
    def get_film_draft(self, film_id: str) -> dict:
        """Return a qualitative pre-release assessment of the film.

        Args:
            film_id: Film ID.

        Returns:
            Dictionary with film draft information and quality hint.
        """
        # Check in current film or released films
        film = None
        if self.config.current_film and self.config.current_film.film_id == film_id:
            film = self.config.current_film
        else:
            for f in self.config.released_films:
                if f.film_id == film_id:
                    film = f
                    break

        if film is None:
            return {"result": "Film not found."}

        if film.status == "cancelled":
            return {"result": "Film not found."}

        hint = self._get_draft_hint(film) if film.budget_allocated else "The project is still in development with no budget allocated yet."

        return {
            "film_id": film.film_id,
            "title": film.title,
            "genre": film.genre,
            "director": film.director,
            "lead_actor": film.lead_actor,
            "supporting_actor": film.supporting_actor,
            "total_budget": film.total_budget,
            "budget_allocations": film.budget_allocations,
            "release_window": film.release_window,
            "status": film.status,
            "quality_hint": hint,
        }

    @tool
    def release_film(self, film_id: str) -> dict:
        """Finalise and release the film. Computes hidden scores and updates studio state.

        Args:
            film_id: Film ID.

        Returns:
            Dictionary with release announcement.
        """
        film = self.config.current_film
        if film is None or film.film_id != film_id:
            return {"result": "Film not found."}

        if film.status == "released":
            return {"result": "This film has already been released."}

        if film.status not in ("in_development", "in_production"):
            return {"result": "Film not found."}

        # Check prerequisites
        if film.director is None or film.lead_actor is None:
            return {"result": "Film is not ready for release. Ensure you have hired a director and lead actor, allocated budget, and set a release window."}
        if not film.budget_allocated:
            return {"result": "Film is not ready for release. Ensure you have hired a director and lead actor, allocated budget, and set a release window."}
        if film.release_window is None:
            return {"result": "Film is not ready for release. Ensure you have hired a director and lead actor, allocated budget, and set a release window."}

        # Compute quality score
        film.quality_score = self._compute_quality_score(film)

        # Compute critic and audience scores
        film.critic_score = self._compute_critic_score(film)
        film.audience_score = self._compute_audience_score(film)

        # Awards eligibility
        film.awards_eligible = (
            film.release_window in ("Fall", "Winter") and film.critic_score >= 70
        )

        # Award roll
        film.award_won = False
        if film.awards_eligible:
            rng = self._rng()
            if film.critic_score >= 85:
                win_chance = 0.50
            else:
                win_chance = 0.30
            film.award_won = rng.random() < win_chance

        # Compute box office
        film.box_office = self._compute_box_office(film)

        # Update studio state
        film.season_produced = self.config.season
        film.status = "released"

        self.config.budget += film.box_office
        self.config.total_revenue += film.box_office
        self.config.films_produced += 1

        # Update cumulative critic avg
        total_films = self.config.films_produced
        old_avg = self.config.cumulative_critic_avg
        self.config.cumulative_critic_avg = (old_avg * (total_films - 1) + film.critic_score) / total_films

        # Awards
        if film.award_won:
            self.config.awards_won += 1

        # Update reputation
        self._update_reputation(film.critic_score, film.audience_score)

        # Move film to released list
        self.config.released_films.append(film)
        self.config.current_film = None

        # Talent cooldown is already applied during hire_talent
        # But we also add fatigue for supporting actor if any
        # Actually fatigue is already added in _make_talent_unavailable

        announcement = self._get_release_announcement(film)
        return {"result": announcement}

    @tool
    def get_film_results(self, film_id: str) -> dict:
        """Return full post-release results for a film.

        Args:
            film_id: Film ID.

        Returns:
            Dictionary with box_office, critic_score, audience_score, award_won, and critical consensus.
        """
        film = None
        for f in self.config.released_films:
            if f.film_id == film_id:
                film = f
                break

        if film is None:
            # Check if it's the current film (not yet released)
            if self.config.current_film and self.config.current_film.film_id == film_id:
                return {"result": "This film has not been released yet."}
            return {"result": "Film not found."}

        if film.status != "released":
            return {"result": "This film has not been released yet."}

        return {
            "film_id": film.film_id,
            "title": film.title,
            "genre": film.genre,
            "season_produced": film.season_produced,
            "release_window": film.release_window,
            "box_office": film.box_office,
            "critic_score": round(film.critic_score, 1),
            "audience_score": round(film.audience_score, 1),
            "award_won": film.award_won,
            "critical_consensus": self._get_awards_consensus(film),
        }

    @tool
    def get_audience_forecast(self) -> dict:
        """Return qualitative audience insights for the next season.

        Returns:
            Dictionary with genre trend narrative.
        """
        next_season = self.config.season + 1
        if next_season > 8:
            return {"result": "The simulation has ended. No further audience forecasts available."}

        if next_season in GENRE_CYCLE:
            hot, cold = GENRE_CYCLE[next_season]
            return {
                "result": (
                    f"Audiences are craving {hot.lower()} experiences — {hot} is trending. "
                    f"{cold} seems to be cooling off."
                )
            }
        return {"result": "Audience trends are uncertain for this season."}

    @tool
    def advance_season(self, count: int = 1) -> dict:
        """Advance the simulation by count seasons (1-3).

        Args:
            count: Number of seasons to advance (1-3).

        Returns:
            Dictionary with new_season, new_talent, genre narrative, and warnings.
        """
        if count < 1 or count > 3:
            return {"result": "Can only advance 1-3 seasons at a time."}

        warnings = []

        for _ in range(count):
            # Advance season
            self.config.season += 1

            # Check if completed
            if self.config.season > 8:
                self.config.completed = True
                break

            # Holding costs if film in development
            if self.config.current_film is not None:
                self.config.budget -= 2.0
                if self.config.budget < 0:
                    self.config.budget = 0
                    warnings.append("Warning: Budget dropped to zero due to holding costs.")

            # Check bankruptcy
            if self.config.budget < 5.0:
                self.config.bankrupt = True
                warnings.append("Studio budget has fallen below 5 units. The studio is bankrupt.")
                break

            # Reduce fatigue for all talent by 5 per season (only if not used)
            for talent in self.config.all_talent.values():
                if talent.fatigue > 0:
                    talent.fatigue = _clamp(talent.fatigue - 5, 0, 100)

            # Update talent availability from cooldown
            for talent in self.config.all_talent.values():
                if not talent.available and talent.available_from_season <= self.config.season:
                    talent.available = True
                    talent.available_from_season = 0

        # Get newly available talent
        newly_available = []
        for talent in self.config.all_talent.values():
            if talent.available and talent.available_from_season <= self.config.season:
                if talent.available_from_season > 0 and talent.available_from_season <= self.config.season:
                    newly_available.append(talent.name)

        # Genre trend narrative
        current_season = self.config.season
        if current_season <= 8 and current_season in GENRE_CYCLE:
            hot, cold = GENRE_CYCLE[current_season]
            genre_narrative = (
                f"This season, {hot} films are drawing the biggest audiences. "
                f"{cold} films are struggling to find an audience."
            )
        else:
            genre_narrative = "The season's trends are unclear."

        # Check bankruptcy
        if self.config.budget < 5.0:
            self.config.bankrupt = True
            if "Studio budget has fallen below 5 units" not in str(warnings):
                warnings.append("Studio budget has fallen below 5 units. The studio is bankrupt.")

        result = {
            "new_season": self.config.season,
            "newly_available_talent": newly_available,
            "genre_trend_narrative": genre_narrative,
            "budget": round(self.config.budget, 1),
        }
        if warnings:
            result["warnings"] = warnings

        if self.config.bankrupt:
            result["status"] = "bankrupt"
        elif self.config.completed:
            result["status"] = "completed"

        return result

    @tool
    def get_performance_history(self) -> dict:
        """Return a table of all released films and cumulative totals.

        Returns:
            Dictionary with films list and cumulative totals.
        """
        films_data = []
        for film in self.config.released_films:
            films_data.append({
                "film_id": film.film_id,
                "title": film.title,
                "genre": film.genre,
                "release_window": film.release_window,
                "box_office": film.box_office,
                "critic_score": round(film.critic_score, 1),
                "audience_score": round(film.audience_score, 1),
                "award_won": film.award_won,
                "season_produced": film.season_produced,
            })

        # Sort by season_produced then film_id for determinism
        films_data.sort(key=lambda x: (x["season_produced"], x["film_id"]))

        # Calculate critic average from all films
        if films_data:
            critic_avg = sum(f["critic_score"] for f in films_data) / len(films_data)
        else:
            critic_avg = 0.0

        return {
            "films": films_data,
            "cumulative": {
                "total_films": self.config.films_produced,
                "total_revenue": round(self.config.total_revenue, 1),
                "average_critic_score": round(critic_avg, 1),
                "awards_won": self.config.awards_won,
                "current_budget": round(self.config.budget, 1),
                "current_season": self.config.season,
            },
        }

    @tool
    def record_note(self, text: str) -> dict:
        """Record a free-text note. Never interpreted by environment.

        Args:
            text: Any free-text note.

        Returns:
            Dictionary with confirmation.
        """
        self.config.notes.append(text)
        return {"result": "Note recorded."}


TOOL_CLASS = SilverScreen
