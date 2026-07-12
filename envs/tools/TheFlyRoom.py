"""
TheFlyRoom — A Drosophila genetics breeding puzzle environment.

The agent infers hidden genotypes at three loci (eye color X-linked, wing shape
and body color autosomal linked) by running crosses, observing progeny
phenotypes, and managing vial resources.
"""

from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Tuple
from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Helper utilities used by the schema and the environment
# ---------------------------------------------------------------------------

def _sorted_alleles(alleles):
    """Return a canonically sorted tuple of allele strings."""
    return tuple(sorted(alleles))


def _genotype_key(sex, eye, wing, body):
    """Build a deterministic string key for a genotype.

    sex: 'female' or 'male'
    eye: iterable of 1 (male) or 2 (female) allele strings
    wing: iterable of 2 allele strings
    body: iterable of 2 allele strings
    """
    e = ",".join(_sorted_alleles(eye))
    w = ",".join(_sorted_alleles(wing))
    b = ",".join(_sorted_alleles(body))
    return f"{sex}:{e}|{w}|{b}"


def _phenotype_from_genotype(sex, eye_alleles, wing_alleles, body_alleles):
    """Map a full genotype to an observable phenotype+sex key."""
    eye_pheno = "Red" if any(a == "w+" for a in eye_alleles) else "White"
    wing_pheno = "Normal" if any(a == "vg+" for a in wing_alleles) else "Vestigial"
    body_pheno = "Gray" if any(a == "b+" for a in body_alleles) else "Black"
    sex_label = "female" if sex == "female" else "male"
    return f"{eye_pheno}_{wing_pheno}_{body_pheno}_{sex_label}"


def _sex_from_genotype_key(gk: str) -> str:
    """Extract sex from a genotype key string."""
    return gk.split(":")[0]


# ---------------------------------------------------------------------------
#  Database schema — Pydantic v2 models
# ---------------------------------------------------------------------------

class FounderVial(BaseModel):
    """A founder vial whose genotypes are hidden from the agent."""
    vial_id: str = Field(..., description="Unique identifier for the founder vial.")
    males_available: int = Field(default=15, ge=0, description="Number of adult males currently present.")
    females_available: int = Field(default=15, ge=0, description="Number of adult females currently present.")
    is_founder: bool = Field(default=True, description="Always True for founder vials.")
    is_exhausted: bool = Field(default=False, description="True when no flies remain or vial is depleted.")

    # Hidden genotype fields (never exposed to the agent; excluded from serialization)
    true_genotype_female: Dict[str, List[str]] = Field(
        default_factory=lambda: {"w": ["w+", "w+"], "vg": ["vg+", "vg+"], "b": ["b+", "b+"]},
        description="Hidden true genotype for females: dict of locus->allele list.",
        exclude=True
    )
    true_genotype_male: Dict[str, List[str]] = Field(
        default_factory=lambda: {"w": ["w+"], "vg": ["vg+", "vg+"], "b": ["b+", "b+"]},
        description="Hidden true genotype for males: dict of locus->allele list.",
        exclude=True
    )


class Vial(BaseModel):
    """A culture vial created by the agent (cross, flip, or derived)."""
    vial_id: str = Field(..., description="Unique identifier assigned when created.")
    parent_vial_ids: List[str] = Field(default_factory=list,
                                       description="Source vial IDs the parents were selected from.")
    day_created: int = Field(..., ge=0, description="Global day when this vial was created.")
    days_elapsed: int = Field(default=0, ge=0, description="Days of development completed so far.")
    stage: str = Field(default="eggs",
                       pattern="^(eggs|larvae|pupae|adults)$",
                       description="Developmental stage.")
    food_remaining: float = Field(default=1.0, ge=0.0, le=1.0,
                                  description="Fraction of food remaining (1.0 = full).")
    brood_size: int = Field(default=40, ge=0,
                            description="Target number of adult progeny for this cross.")

    # Observable adult counts
    total_adults: int = Field(default=0, ge=0, description="Number of living adult flies.")
    adult_males: int = Field(default=0, ge=0, description="Count of adult males.")
    adult_females: int = Field(default=0, ge=0, description="Count of adult females.")
    phenotype_counts: Dict[str, int] = Field(
        default_factory=dict,
        description="Maps phenotype+sex key -> count (only populated at adult stage)."
    )
    is_exhausted: bool = Field(default=False,
                               description="True when food depleted or all flies selected out.")

    # Internal pre-computed data (never exposed to agent via tools)
    genotype_counts: Dict[str, int] = Field(
        default_factory=dict,
        description="Internal: maps genotype_key -> expected count at adulthood."
    )


class TheFlyRoomState(BaseModel):
    """Top-level state model holding the complete environment."""
    day: int = Field(default=0, ge=0, description="Current simulated day.")
    is_active: bool = Field(default=True, description="Whether the episode is still in progress.")
    win_condition: str = Field(
        default="report_genotypes",
        pattern="^(report_genotypes|true_breeding_stock)$",
        description="Goal: report_genotypes or true_breeding_stock."
    )
    target_phenotype: Optional[str] = Field(
        default=None,
        description="If win_condition is true_breeding_stock, the required phenotype string."
    )
    total_calls: int = Field(default=0, ge=0, description="Total tool calls made so far.")
    call_limit: int = Field(default=200, ge=1, description="Maximum tool calls before loss.")
    next_vial_id: int = Field(default=1, ge=1, description="Counter for auto-generating vial IDs.")
    recombination_frequency: float = Field(
        default=18.5, ge=5.0, le=25.0,
        description="Hidden recombination frequency (cM) between b and vg on chr2."
    )

    # Vial collections
    founder_vials: Dict[str, FounderVial] = Field(
        default_factory=lambda: {"founder_01": FounderVial(vial_id="founder_01")},
        description="Founder vials with hidden genotypes, keyed by vial_id."
    )
    vials: Dict[str, Vial] = Field(
        default_factory=dict,
        description="Derived (non-founder) vials, keyed by vial_id."
    )

    # Holding pool: vial_id -> genotype_key -> count
    selected_flies: Dict[str, Dict[str, int]] = Field(
        default_factory=dict,
        description="Holding pool of flies selected via select(), awaiting cross()."
    )


DATABASE_SCHEMA = [FounderVial, Vial, TheFlyRoomState]


# ---------------------------------------------------------------------------
#  Environment class
# ---------------------------------------------------------------------------

class TheFlyRoom:
    """Drosophila genetics lab environment.

    The agent runs crosses, advances time, observes progeny, selects specific
    flies, and reports genotypes to solve the breeding puzzle.
    """

    # Stage transition thresholds (days) at 25°C
    STAGE_EGGS_TO_LARVAE = 1
    STAGE_LARVAE_TO_PUPAE = 5
    STAGE_PUPAE_TO_ADULTS = 9

    # Food consumption rates per fly per day
    FOOD_RATE_EARLY_LARVA = 0.001    # 1st/2nd instar
    FOOD_RATE_LATE_LARVA = 0.002     # 3rd instar
    FOOD_RATE_PUPA = 0.001
    FOOD_RATE_ADULT = 0.002

    def __init__(self, config: dict):
        """Initialise the environment; ALL state lives in self.config."""
        self.config = TheFlyRoomState(**config)

    # ------------------------------------------------------------------
    #  Internal helpers
    # ------------------------------------------------------------------

    def _lookup_vial(self, vial_id: str):
        """Return (is_founder, FounderVial or Vial) or raise KeyError."""
        if vial_id in self.config.founder_vials:
            return True, self.config.founder_vials[vial_id]
        if vial_id in self.config.vials:
            return False, self.config.vials[vial_id]
        raise KeyError(f"Vial '{vial_id}' not found.")

    def _next_vial_id(self) -> str:
        n = self.config.next_vial_id
        self.config.next_vial_id += 1
        return f"vial_{n:02d}"

    def _check_active(self) -> Optional[dict]:
        """Return an error dict if the episode is over, else None."""
        if not self.config.is_active:
            return {"result": "error", "message": "The episode has already ended."}
        if self.config.total_calls >= self.config.call_limit:
            self.config.is_active = False
            return {"result": "error", "message": "Call limit reached. Episode over."}
        return None

    def _increment_calls(self):
        self.config.total_calls += 1
        if self.config.total_calls >= self.config.call_limit:
            self.config.is_active = False

    def _check_vial_usable(self, vial_id: str) -> Optional[dict]:
        """Check that a vial exists, is not exhausted, and return error dict or None."""
        try:
            is_founder, vial = self._lookup_vial(vial_id)
        except KeyError:
            return {"result": "error", "message": f"Vial '{vial_id}' not found."}
        if is_founder:
            if vial.is_exhausted:
                return {"result": "error", "message": f"Founder vial '{vial_id}' is exhausted."}
        else:
            if vial.is_exhausted:
                return {"result": "error", "message": f"Vial '{vial_id}' is exhausted."}
        return None

    def _gamete_probs_female(self, eye_alleles, wing_alleles, body_alleles):
        """Return a list of (gamete_key, probability) for a female.

        Accounts for X-linkage (eye) and chr2 recombination (wing+body).
        """
        rf = self.config.recombination_frequency / 100.0
        eye_opts = list(eye_alleles)
        w_alleles = list(wing_alleles)
        b_alleles = list(body_alleles)
        homologs = [(w_alleles[0], b_alleles[0]), (w_alleles[1], b_alleles[1])]

        gametes = []
        for eye_a in eye_opts:
            for hw, hb in homologs:
                prob = 0.5 * (1.0 - rf) / 2.0
                gametes.append((f"{eye_a}|{hw},{hb}", prob))
            for i, (hw_i, hb_i) in enumerate(homologs):
                j = 1 - i
                hw_j, hb_j = homologs[j]
                prob = 0.5 * rf / 2.0
                gametes.append((f"{eye_a}|{hw_i},{hb_j}", prob))
        return gametes

    def _gamete_probs_male(self, eye_alleles, wing_alleles, body_alleles):
        """Return a list of (gamete_key, probability) for a male.

        Males are achiasmate (no crossing over on chr2).
        Produces X-bearing and Y-bearing sperm.
        """
        w_alleles = list(wing_alleles)
        b_alleles = list(body_alleles)
        homologs = [(w_alleles[0], b_alleles[0]), (w_alleles[1], b_alleles[1])]
        gametes = []
        eye_a = eye_alleles[0] if eye_alleles else "Y"
        for hw, hb in homologs:
            gametes.append((f"X:{eye_a}|{hw},{hb}", 0.5 / 2.0))
        for hw, hb in homologs:
            gametes.append((f"Y:Y|{hw},{hb}", 0.5 / 2.0))
        return gametes

    def _compute_offspring(self, female_genotype, male_genotype, brood_size):
        """Compute the expected genotype distribution for a cross.

        Returns a dict mapping genotype_key -> integer count (sum = brood_size).
        """
        f_eye = female_genotype["w"]
        f_wing = female_genotype["vg"]
        f_body = female_genotype["b"]
        m_eye = male_genotype["w"]
        m_wing = male_genotype["vg"]
        m_body = male_genotype["b"]

        f_gametes = self._gamete_probs_female(f_eye, f_wing, f_body)
        m_gametes = self._gamete_probs_male(m_eye, m_wing, m_body)

        progeny_probs = {}
        for f_gk, f_prob in f_gametes:
            for m_gk, m_prob in m_gametes:
                prob = f_prob * m_prob
                f_parts = f_gk.split("|")
                f_eye_a = f_parts[0]
                f_chr2 = f_parts[1].split(",")
                f_wing_a, f_body_a = f_chr2[0], f_chr2[1]
                m_parts = m_gk.split(":")
                m_type = m_parts[0]
                m_rest = m_parts[1].split("|")
                m_eye_a = m_rest[0]
                m_chr2 = m_rest[1].split(",")
                m_wing_a, m_body_a = m_chr2[0], m_chr2[1]
                if m_type == "X":
                    sex = "female"
                    eye = _sorted_alleles([f_eye_a, m_eye_a])
                else:
                    sex = "male"
                    eye = (f_eye_a,)
                wing = _sorted_alleles([f_wing_a, m_wing_a])
                body = _sorted_alleles([f_body_a, m_body_a])
                gk = _genotype_key(sex, eye, wing, body)
                progeny_probs[gk] = progeny_probs.get(gk, 0.0) + prob

        sorted_keys = sorted(progeny_probs.keys())
        raw_counts = {k: progeny_probs[k] * brood_size for k in sorted_keys}
        integer_counts = {}
        total_int = 0
        remainders = []
        for k in sorted_keys:
            v = raw_counts[k]
            int_part = int(v)
            frac_part = v - int_part
            integer_counts[k] = int_part
            total_int += int_part
            remainders.append((frac_part, k))
        diff = brood_size - total_int
        if diff > 0:
            remainders.sort(key=lambda x: (-x[0], x[1]))
            for i in range(diff):
                k = remainders[i % len(remainders)][1]
                integer_counts[k] = integer_counts.get(k, 0) + 1
        elif diff < 0:
            remainders.sort(key=lambda x: (x[0], x[1]))
            for i in range(-diff):
                k = remainders[i % len(remainders)][1]
                if integer_counts.get(k, 0) > 0:
                    integer_counts[k] = integer_counts[k] - 1
        return integer_counts

    def _get_founder_genotype_for_sex(self, founder, sex: str) -> dict:
        if sex == "female":
            return dict(founder.true_genotype_female)
        else:
            return dict(founder.true_genotype_male)

    def _genotype_to_phenotype_counts(self, genotype_counts: Dict[str, int]) -> Dict[str, int]:
        pheno = {}
        for gk, count in genotype_counts.items():
            if count <= 0:
                continue
            sex = _sex_from_genotype_key(gk)
            parts = gk.split(":")
            alleles = parts[1].split("|")
            eye_alleles = alleles[0].split(",")
            wing_alleles = alleles[1].split(",")
            body_alleles = alleles[2].split(",")
            pk = _phenotype_from_genotype(sex, eye_alleles, wing_alleles, body_alleles)
            pheno[pk] = pheno.get(pk, 0) + count
        return pheno

    def _count_sex_from_genotype_counts(self, genotype_counts: Dict[str, int]) -> Tuple[int, int]:
        females = sum(c for gk, c in genotype_counts.items() if gk.startswith("female:"))
        males = sum(c for gk, c in genotype_counts.items() if gk.startswith("male:"))
        return females, males

    def _select_from_genotype_pool(self, genotype_counts: Dict[str, int],
                                   phenotype_sex_counts: Dict[str, int]):
        remaining = dict(genotype_counts)
        selected = {}
        pheno_map = {}
        for gk in sorted(remaining):
            sex = _sex_from_genotype_key(gk)
            parts = gk.split(":")
            alleles = parts[1].split("|")
            eye_alleles = alleles[0].split(",")
            wing_alleles = alleles[1].split(",")
            body_alleles = alleles[2].split(",")
            pk = _phenotype_from_genotype(sex, eye_alleles, wing_alleles, body_alleles)
            if pk not in pheno_map:
                pheno_map[pk] = []
            pheno_map[pk].append(gk)
        for pk, requested in sorted(phenotype_sex_counts.items()):
            if requested <= 0:
                continue
            if pk not in pheno_map:
                raise ValueError(
                    f"Phenotype '{pk}' not present in vial. Available: {sorted(pheno_map.keys())}"
                )
            total_avail = sum(remaining.get(gk, 0) for gk in pheno_map[pk])
            if requested > total_avail:
                raise ValueError(
                    f"Insufficient flies of phenotype '{pk}'. "
                    f"Requested {requested}, available {total_avail}."
                )
            to_take = requested
            for gk in pheno_map[pk]:
                if to_take <= 0:
                    break
                avail = remaining.get(gk, 0)
                take = min(avail, to_take)
                if take > 0:
                    remaining[gk] = avail - take
                    selected[gk] = selected.get(gk, 0) + take
                    to_take -= take
        remaining = {k: v for k, v in remaining.items() if v > 0}
        return remaining, selected

    def _degrade_food(self, vial: Vial, days: int) -> List[str]:
        """Simulate food consumption over a number of days."""
        warnings = []
        for _ in range(days):
            if vial.food_remaining <= 0:
                break
            gen_total = sum(vial.genotype_counts.values()) if vial.genotype_counts else 0
            total_developing = gen_total if gen_total > 0 else (
                vial.brood_size if vial.stage != "adults" else 0
            )
            adult_count = vial.total_adults
            if vial.stage == "eggs":
                consumption = 0.0
            elif vial.stage == "larvae":
                rate = self.FOOD_RATE_EARLY_LARVA if vial.days_elapsed < 3 else self.FOOD_RATE_LATE_LARVA
                consumption = total_developing * rate
            elif vial.stage == "pupae":
                consumption = total_developing * self.FOOD_RATE_PUPA
            elif vial.stage == "adults":
                consumption = adult_count * self.FOOD_RATE_ADULT
            else:
                consumption = 0.0
            vial.food_remaining = max(0.0, vial.food_remaining - consumption)
            if vial.food_remaining <= 0.0 and total_developing > 0 and vial.stage != "adults":
                warnings.append(
                    f"Food exhausted in {vial.vial_id}. All larvae and pupae have died. "
                    f"{vial.total_adults} adults had already eclosed and survived."
                )
                vial.genotype_counts = {}
                vial.phenotype_counts = {}
                vial.total_adults = 0
                vial.adult_males = 0
                vial.adult_females = 0
                vial.is_exhausted = True
                break
            elif vial.food_remaining <= 0.0 and vial.stage == "adults":
                if vial.total_adults == 0:
                    vial.is_exhausted = True
                break
        return warnings

    # ------------------------------------------------------------------
    #  Tools — ALL validation runs before self._increment_calls()
    # ------------------------------------------------------------------

    @tool
    def cross(self, vial_id: str, female_count: int, male_count: int, brood_size: int = 40) -> dict:
        """Create a new cross vial from selected parent flies.

        Args:
            vial_id: Source vial containing adult flies to use as parents.
            female_count: Number of female parents to take.
            male_count: Number of male parents to take.
            brood_size: Target adult progeny count (4–120).

        Returns:
            Dictionary with the new vial_id, parent vial, stage, day_created, and brood_size.
        """
        err = self._check_active()
        if err:
            return err

        # ---- validation before call counting ----
        err2 = self._check_vial_usable(vial_id)
        if err2:
            return err2
        try:
            is_founder, vial = self._lookup_vial(vial_id)
        except KeyError:
            return {"result": "error", "message": f"Vial '{vial_id}' not found."}
        if not is_founder and vial.stage != "adults":
            return {
                "result": "error",
                "message": (
                    f"Cannot cross: flies in vial {vial_id} have not yet reached adulthood. "
                    f"Current stage: {vial.stage}. Wait for them to mature "
                    f"(advance_time to at least day_created+9)."
                )
            }
        if brood_size < 4 or brood_size > 120:
            return {"result": "error", "message": "brood_size must be between 4 and 120."}
        if female_count <= 0 or male_count <= 0:
            return {"result": "error", "message": "female_count and male_count must be positive integers."}

        # Check parent availability before counting the call
        pool = self.config.selected_flies.get(vial_id, {})
        pool_females = sum(c for gk, c in pool.items() if gk.startswith("female:"))
        pool_males = sum(c for gk, c in pool.items() if gk.startswith("male:"))

        using_pool = False
        using_founder_direct = False

        if pool_females >= female_count and pool_males >= male_count:
            using_pool = True
        elif is_founder and pool_females == 0 and pool_males == 0:
            if female_count > vial.females_available:
                return {
                    "result": "error",
                    "message": f"Insufficient females in {vial_id}. Available: {vial.females_available}, requested: {female_count}."
                }
            if male_count > vial.males_available:
                return {
                    "result": "error",
                    "message": f"Insufficient males in {vial_id}. Available: {vial.males_available}, requested: {male_count}."
                }
            using_founder_direct = True
        elif pool_females > 0 or pool_males > 0:
            return {
                "result": "error",
                "message": (
                    f"Insufficient selected flies for vial '{vial_id}'. "
                    f"Available in holding pool: {pool_females} females, {pool_males} males. "
                    f"Requested: {female_count} females, {male_count} males. "
                    f"Use select() to add more flies."
                )
            }
        else:
            return {
                "result": "error",
                "message": (
                    f"No selected flies available for vial '{vial_id}'. "
                    f"Use select() first to choose parent flies by phenotype, "
                    f"or use a founder vial directly."
                )
            }

        # ---- all validation passed; now count the call and mutate state ----
        self._increment_calls()

        selected_female_genotypes = {}
        selected_male_genotypes = {}

        if using_pool:
            to_take_f = female_count
            to_take_m = male_count
            for gk in sorted(pool.keys()):
                avail = pool[gk]
                if avail <= 0:
                    continue
                sex = _sex_from_genotype_key(gk)
                if sex == "female" and to_take_f > 0:
                    take = min(avail, to_take_f)
                    selected_female_genotypes[gk] = take
                    to_take_f -= take
                    pool[gk] = avail - take
                elif sex == "male" and to_take_m > 0:
                    take = min(avail, to_take_m)
                    selected_male_genotypes[gk] = take
                    to_take_m -= take
                    pool[gk] = avail - take
            self.config.selected_flies[vial_id] = {k: v for k, v in pool.items() if v > 0}
        elif using_founder_direct:
            vial.females_available -= female_count
            vial.males_available -= male_count
            if vial.females_available == 0 and vial.males_available == 0:
                vial.is_exhausted = True
            f_geno = self._get_founder_genotype_for_sex(vial, "female")
            m_geno = self._get_founder_genotype_for_sex(vial, "male")
            f_key = _genotype_key("female", f_geno["w"], f_geno["vg"], f_geno["b"])
            m_key = _genotype_key("male", m_geno["w"], m_geno["vg"], m_geno["b"])
            selected_female_genotypes = {f_key: female_count}
            selected_male_genotypes = {m_key: male_count}

        # Compute offspring distribution
        total_offspring_float = {}
        total_parent_pairs = sum(selected_female_genotypes.values()) * sum(selected_male_genotypes.values())

        for f_gk, f_cnt in selected_female_genotypes.items():
            for m_gk, m_cnt in selected_male_genotypes.items():
                if f_cnt <= 0 or m_cnt <= 0:
                    continue
                f_parts = f_gk.split(":")
                f_alleles = f_parts[1].split("|")
                f_geno = {
                    "w": f_alleles[0].split(","),
                    "vg": f_alleles[1].split(","),
                    "b": f_alleles[2].split(","),
                }
                m_parts = m_gk.split(":")
                m_alleles = m_parts[1].split("|")
                m_geno = {
                    "w": m_alleles[0].split(","),
                    "vg": m_alleles[1].split(","),
                    "b": m_alleles[2].split(","),
                }
                pair_fraction = (f_cnt * m_cnt) / total_parent_pairs
                theoretical_size = 10000
                offspring = self._compute_offspring(f_geno, m_geno, theoretical_size)
                for gk, c in offspring.items():
                    expected_float = c / theoretical_size * pair_fraction * brood_size
                    total_offspring_float[gk] = total_offspring_float.get(gk, 0.0) + expected_float

        sorted_keys = sorted(total_offspring_float.keys())
        integer_counts = {}
        total_assigned = 0
        remainders = []
        for k in sorted_keys:
            v = total_offspring_float[k]
            int_part = int(v)
            frac_part = v - int_part
            integer_counts[k] = int_part
            total_assigned += int_part
            remainders.append((frac_part, k))
        diff = brood_size - total_assigned
        if diff > 0:
            remainders.sort(key=lambda x: (-x[0], x[1]))
            for i in range(diff):
                k = remainders[i % len(remainders)][1]
                integer_counts[k] = integer_counts.get(k, 0) + 1
        elif diff < 0:
            remainders.sort(key=lambda x: (x[0], x[1]))
            for i in range(-diff):
                k = remainders[i % len(remainders)][1]
                if integer_counts.get(k, 0) > 0:
                    integer_counts[k] = integer_counts[k] - 1

        new_id = self._next_vial_id()
        new_vial = Vial(
            vial_id=new_id,
            parent_vial_ids=[vial_id],
            day_created=self.config.day,
            days_elapsed=0,
            stage="eggs",
            food_remaining=1.0,
            brood_size=brood_size,
            genotype_counts=integer_counts,
        )
        self.config.vials[new_id] = new_vial

        return {
            "result": "success",
            "vial_id": new_id,
            "parent_vial": vial_id,
            "stage": "eggs",
            "day_created": self.config.day,
            "brood_size": brood_size,
        }

    @tool
    def advance_time(self, days: int = 1) -> dict:
        """Advance the simulation by the given number of days.

        Args:
            days: Number of days to advance (1–30).

        Returns:
            Dictionary with the new day and a list of vial updates.
        """
        err = self._check_active()
        if err:
            return err
        if days < 1 or days > 30:
            return {"result": "error", "message": "days must be between 1 and 30."}
        self._increment_calls()

        warnings = []
        vial_updates = []
        for _ in range(days):
            self.config.day += 1
            for vid, vial in list(self.config.vials.items()):
                if vial.is_exhausted:
                    continue
                vial.days_elapsed += 1
                old_stage = vial.stage
                if vial.stage == "eggs" and vial.days_elapsed >= self.STAGE_EGGS_TO_LARVAE:
                    vial.stage = "larvae"
                if vial.stage == "larvae" and vial.days_elapsed >= self.STAGE_LARVAE_TO_PUPAE:
                    vial.stage = "pupae"
                if vial.stage == "pupae" and vial.days_elapsed >= self.STAGE_PUPAE_TO_ADULTS:
                    vial.stage = "adults"
                    if vial.genotype_counts:
                        vial.phenotype_counts = self._genotype_to_phenotype_counts(vial.genotype_counts)
                        fem, mal = self._count_sex_from_genotype_counts(vial.genotype_counts)
                        vial.adult_females = fem
                        vial.adult_males = mal
                        vial.total_adults = fem + mal
                food_warnings = self._degrade_food(vial, 1)
                warnings.extend(food_warnings)
                if old_stage != vial.stage or vial.food_remaining <= 0 or vial.is_exhausted:
                    vial_updates.append({
                        "vial_id": vid,
                        "stage": vial.stage,
                        "days_elapsed": vial.days_elapsed,
                        "food_remaining": round(vial.food_remaining, 4),
                        "adult_counts": {
                            "males": vial.adult_males,
                            "females": vial.adult_females,
                        },
                    })
        result = {
            "result": "success",
            "day": self.config.day,
            "vial_updates": vial_updates,
        }
        if warnings:
            result["warnings"] = warnings
        return result

    @tool
    def observe(self, vial_id: str) -> dict:
        """Observe the current state of a vial.

        Args:
            vial_id: Identifier of the vial to observe.

        Returns:
            Dictionary with vial state information.
        """
        err = self._check_active()
        if err:
            return err
        try:
            is_founder, vial = self._lookup_vial(vial_id)
        except KeyError:
            return {"result": "error", "message": f"Vial '{vial_id}' not found."}
        self._increment_calls()

        if is_founder:
            f_geno = {"w": vial.true_genotype_female["w"], "vg": vial.true_genotype_female["vg"],
                      "b": vial.true_genotype_female["b"]}
            m_geno = {"w": vial.true_genotype_male["w"], "vg": vial.true_genotype_male["vg"],
                      "b": vial.true_genotype_male["b"]}
            f_pheno = _phenotype_from_genotype("female", f_geno["w"], f_geno["vg"], f_geno["b"])
            m_pheno = _phenotype_from_genotype("male", m_geno["w"], m_geno["vg"], m_geno["b"])
            return {
                "result": "success", "vial_id": vial_id, "stage": "adults",
                "day": self.config.day, "food_remaining": 1.0,
                "adult_males": vial.males_available, "adult_females": vial.females_available,
                "is_founder": True,
                "founder_phenotypes": {"female": f_pheno, "male": m_pheno},
                "message": "Founder vial showing the observable phenotypes of its flies.",
            }
        if vial.stage != "adults":
            return {
                "result": "success", "vial_id": vial_id, "stage": vial.stage,
                "day": self.config.day, "days_elapsed": vial.days_elapsed,
                "food_remaining": round(vial.food_remaining, 4),
                "message": f"Flies are still in {vial.stage} stage. Adult phenotypes not yet observable.",
            }
        return {
            "result": "success", "vial_id": vial_id, "stage": "adults",
            "day": self.config.day, "days_elapsed": vial.days_elapsed,
            "food_remaining": round(vial.food_remaining, 4),
            "adult_males": vial.adult_males, "adult_females": vial.adult_females,
            "total_adults": vial.total_adults,
            "phenotype_counts": dict(sorted(vial.phenotype_counts.items())),
        }

    @tool
    def select(self, vial_id: str, phenotype_sex_counts: dict) -> dict:
        """Select specific adult flies from a vial by phenotype.

        Args:
            vial_id: Source vial containing adult flies.
            phenotype_sex_counts: Dict mapping phenotype+sex keys to counts,
                e.g. {"Red_Normal_Gray_female": 5, "White_Vestigial_Black_male": 3}.

        Returns:
            Dictionary with selected counts and remaining flies in the vial.
        """
        err = self._check_active()
        if err:
            return err
        if not phenotype_sex_counts:
            return {"result": "error", "message": "phenotype_sex_counts must contain at least one entry."}
        try:
            is_founder, vial = self._lookup_vial(vial_id)
        except KeyError:
            return {"result": "error", "message": f"Vial '{vial_id}' not found."}
        if vial.is_exhausted:
            return {"result": "error", "message": f"Vial '{vial_id}' is exhausted."}

        # ---- founder-branch validation before call counting ----
        if is_founder:
            requested_females = sum(
                c for pk, c in phenotype_sex_counts.items() if pk.endswith("_female")
            )
            requested_males = sum(
                c for pk, c in phenotype_sex_counts.items() if pk.endswith("_male")
            )
            if requested_females > vial.females_available:
                return {
                    "result": "error",
                    "message": f"Insufficient females in {vial_id}. Available: {vial.females_available}, requested: {requested_females}."
                }
            if requested_males > vial.males_available:
                return {
                    "result": "error",
                    "message": f"Insufficient males in {vial_id}. Available: {vial.males_available}, requested: {requested_males}."
                }
            self._increment_calls()

            vial.females_available -= requested_females
            vial.males_available -= requested_males
            if vial.females_available == 0 and vial.males_available == 0:
                vial.is_exhausted = True
            pool = self.config.selected_flies.get(vial_id, {})
            f_geno = self._get_founder_genotype_for_sex(vial, "female")
            m_geno = self._get_founder_genotype_for_sex(vial, "male")
            f_key = _genotype_key("female", f_geno["w"], f_geno["vg"], f_geno["b"])
            m_key = _genotype_key("male", m_geno["w"], m_geno["vg"], m_geno["b"])
            if requested_females > 0:
                pool[f_key] = pool.get(f_key, 0) + requested_females
            if requested_males > 0:
                pool[m_key] = pool.get(m_key, 0) + requested_males
            self.config.selected_flies[vial_id] = pool
            return {
                "result": "success", "vial_id": vial_id,
                "selected": dict(phenotype_sex_counts),
                "remaining_in_founder": {
                    "females": vial.females_available,
                    "males": vial.males_available,
                },
            }

        # ---- regular vial: validation before call counting ----
        if vial.stage != "adults":
            return {
                "result": "error",
                "message": f"Cannot select: flies in vial {vial_id} are at stage '{vial.stage}'. Wait for them to reach adulthood."
            }
        for pk in phenotype_sex_counts:
            if pk not in vial.phenotype_counts:
                return {
                    "result": "error",
                    "message": f"Phenotype '{pk}' not found in vial {vial_id}. Available: {sorted(vial.phenotype_counts.keys())}"
                }
            if phenotype_sex_counts[pk] > vial.phenotype_counts[pk]:
                return {
                    "result": "error",
                    "message": f"Insufficient flies of phenotype '{pk}' in vial {vial_id}. Requested: {phenotype_sex_counts[pk]}, available: {vial.phenotype_counts[pk]}."
                }
        self._increment_calls()

        try:
            remaining_geno, selected_geno = self._select_from_genotype_pool(
                vial.genotype_counts, phenotype_sex_counts
            )
        except ValueError as e:
            return {"result": "error", "message": str(e)}
        vial.genotype_counts = remaining_geno
        vial.phenotype_counts = self._genotype_to_phenotype_counts(remaining_geno)
        fem, mal = self._count_sex_from_genotype_counts(remaining_geno)
        vial.adult_females = fem
        vial.adult_males = mal
        vial.total_adults = fem + mal
        if vial.total_adults == 0:
            vial.is_exhausted = True
        pool = self.config.selected_flies.get(vial_id, {})
        for gk, cnt in selected_geno.items():
            pool[gk] = pool.get(gk, 0) + cnt
        self.config.selected_flies[vial_id] = pool
        remaining_pheno = self._genotype_to_phenotype_counts(remaining_geno)
        return {
            "result": "success", "vial_id": vial_id,
            "selected": dict(phenotype_sex_counts),
            "remaining_in_vial": dict(sorted(remaining_pheno.items())),
        }

    @tool
    def flip_vial(self, vial_id: str) -> dict:
        """Transfer all living adults from a vial to a fresh vial with new food.

        Args:
            vial_id: Identifier of the vial to flip.

        Returns:
            Dictionary with old and new vial IDs and transfer details.
        """
        err = self._check_active()
        if err:
            return err
        try:
            is_founder, vial = self._lookup_vial(vial_id)
        except KeyError:
            return {"result": "error", "message": f"Vial '{vial_id}' not found."}
        if vial.is_exhausted:
            return {"result": "error", "message": f"Vial '{vial_id}' is already exhausted."}
        if is_founder:
            return {"result": "error", "message": "Cannot flip a founder vial."}
        if vial.stage != "adults" or vial.total_adults == 0:
            return {"result": "error", "message": "No adults to transfer."}
        self._increment_calls()

        new_id = self._next_vial_id()
        new_vial = Vial(
            vial_id=new_id, parent_vial_ids=[vial_id],
            day_created=vial.day_created, days_elapsed=vial.days_elapsed,
            stage="adults", food_remaining=1.0, brood_size=vial.brood_size,
            total_adults=vial.total_adults,
            adult_males=vial.adult_males, adult_females=vial.adult_females,
            phenotype_counts=dict(vial.phenotype_counts),
            genotype_counts=dict(vial.genotype_counts),
        )
        self.config.vials[new_id] = new_vial
        vial.is_exhausted = True
        vial.total_adults = 0
        vial.adult_males = 0
        vial.adult_females = 0
        vial.phenotype_counts = {}
        return {
            "result": "success", "old_vial_id": vial_id, "new_vial_id": new_id,
            "adults_transferred": new_vial.total_adults,
            "food_remaining_in_original": round(vial.food_remaining, 4),
        }

    @tool
    def report_genotypes(self, founder_vial_id: str, genotype_dict: dict) -> dict:
        """Submit a guess for a founder vial's hidden genotype.

        Args:
            founder_vial_id: The founder vial to report on.
            genotype_dict: Dict with 'female' and 'male' keys, each containing
                a sub-dict with 'w', 'vg', 'b' keys mapping to allele lists.
                E.g. {"female": {"w": ["w+", "w+"], "vg": ["vg+", "vg+"], "b": ["b+", "b+"]},
                      "male":   {"w": ["w+"],       "vg": ["vg+", "vg+"], "b": ["b+", "b+"]}}

        Returns:
            Dictionary indicating whether the guess was correct.
        """
        err = self._check_active()
        if err:
            return err
        if founder_vial_id not in self.config.founder_vials:
            return {"result": "error", "message": f"'{founder_vial_id}' is not a founder vial."}

        founder = self.config.founder_vials[founder_vial_id]
        required_sexes = {"female", "male"}
        if set(genotype_dict.keys()) != required_sexes:
            return {
                "result": "error",
                "message": f"genotype_dict must contain keys 'female' and 'male', each with sub-dicts for 'w', 'vg', 'b'. Got keys: {sorted(genotype_dict.keys())}."
            }
        required_loci = {"w", "vg", "b"}
        for sex in ("female", "male"):
            sex_dict = genotype_dict.get(sex, {})
            if not isinstance(sex_dict, dict):
                return {"result": "error", "message": f"Entry for '{sex}' must be a dict."}
            if set(sex_dict.keys()) != required_loci:
                return {
                    "result": "error",
                    "message": f"For '{sex}', must contain exactly loci {sorted(required_loci)}. Got {sorted(sex_dict.keys())}."
                }
            for locus in required_loci:
                alleles = sex_dict[locus]
                if not isinstance(alleles, list):
                    return {"result": "error", "message": f"For '{sex}'/'{locus}', provide a list of alleles."}
                if locus == "w":
                    expected_len = 2 if sex == "female" else 1
                    if len(alleles) != expected_len:
                        return {
                            "result": "error",
                            "message": f"For '{sex}'/'w': expected {expected_len} allele(s) (X-linked: females have 2, males have 1). Got {len(alleles)}."
                        }
                else:
                    if len(alleles) != 2:
                        return {
                            "result": "error",
                            "message": f"For '{sex}'/'{locus}': expected 2 alleles (autosomal locus). Got {len(alleles)}."
                        }
        self._increment_calls()

        # Check win_condition: only allow report_genotypes when that is the goal
        if self.config.win_condition == "true_breeding_stock":
            return {
                "result": "error",
                "message": (
                    f"The current objective is to breed a true-breeding stock "
                    f"(target: {self.config.target_phenotype}). "
                    f"Use crosses to produce a homozygous population, then "
                    f"report your results through the appropriate channel."
                )
            }

        true_f = founder.true_genotype_female
        true_m = founder.true_genotype_male
        expected_f = {"w": sorted(true_f["w"]), "vg": sorted(true_f["vg"]), "b": sorted(true_f["b"])}
        expected_m = {"w": sorted(true_m["w"]), "vg": sorted(true_m["vg"]), "b": sorted(true_m["b"])}
        guess_f = {"w": sorted(genotype_dict["female"]["w"]), "vg": sorted(genotype_dict["female"]["vg"]),
                   "b": sorted(genotype_dict["female"]["b"])}
        guess_m = {"w": sorted(genotype_dict["male"]["w"]), "vg": sorted(genotype_dict["male"]["vg"]),
                   "b": sorted(genotype_dict["male"]["b"])}
        correct = (guess_f == expected_f and guess_m == expected_m)
        if correct:
            self.config.is_active = False
            return {
                "result": "correct",
                "message": "Founder genotype confirmed! You have successfully deduced the genetic makeup of the founder stock.",
                "is_active": False,
            }
        else:
            return {
                "result": "incorrect",
                "message": "The reported genotype does not match. Review your observations and try again.",
            }

    @tool
    def status(self) -> dict:
        """Return a snapshot of the overall environment state.

        Returns:
            Dictionary with day, is_active, call counts, vial summaries,
            founder vial info, and win condition details.
        """
        err = self._check_active()
        if err:
            return err
        self._increment_calls()

        vial_list = []
        for vid, vial in self.config.vials.items():
            vial_list.append({
                "vial_id": vid, "stage": vial.stage, "days_elapsed": vial.days_elapsed,
                "adult_count": vial.total_adults, "is_exhausted": vial.is_exhausted,
            })
        founder_list = []
        for fid, fv in self.config.founder_vials.items():
            founder_list.append({
                "vial_id": fid, "males": fv.males_available, "females": fv.females_available,
                "is_exhausted": fv.is_exhausted,
            })
        return {
            "result": "success", "day": self.config.day, "is_active": self.config.is_active,
            "total_calls": self.config.total_calls, "call_limit": self.config.call_limit,
            "vials": vial_list, "founder_vials": founder_list,
            "win_condition": self.config.win_condition, "target_phenotype": self.config.target_phenotype,
        }


TOOL_CLASS = TheFlyRoom
