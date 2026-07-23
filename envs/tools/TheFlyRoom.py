"""
TheFlyRoom — Drosophila melanogaster genetics lab environment.

Three loci:
  - w (eye color, X-linked): w+ = Red (dominant), w = White (recessive)
  - vg (wing shape, chr2 autosomal): vg+ = Normal (dominant), vg = Vestigial (recessive)
  - b  (body color, chr2 autosomal):  b+  = Gray (dominant),   b  = Black (recessive)

The agent infers hidden founder genotypes through breeding experiments.
"""

from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Tuple

from src.utils.decorator import tool

# =============================================================================
# Helper functions – deterministic, no randomness
# =============================================================================

def _eye_phenotype(alleles: List[str]) -> str:
    """Return eye-colour phenotype given the X-linked allele(s)."""
    return "Red" if "w+" in alleles else "White"


def _wing_phenotype(alleles: List[str]) -> str:
    """Return wing-shape phenotype given the vg alleles."""
    return "Normal" if "vg+" in alleles else "Vestigial"


def _body_phenotype(alleles: List[str]) -> str:
    """Return body-colour phenotype given the b alleles."""
    return "Gray" if "b+" in alleles else "Black"


def _phenotype_key(gen: dict) -> str:
    """Build phenotype+sex key, e.g. 'Red_Normal_Gray_female'."""
    eye = _eye_phenotype(gen["w"])
    wing = _wing_phenotype(gen["vg"])
    body = _body_phenotype(gen["b"])
    return f"{eye}_{wing}_{body}_{gen['sex']}"


def _genotype_key(gen: dict) -> str:
    """Deterministic unique string for one genotype+sex."""
    w_part = "/".join(sorted(gen["w"]))
    vg_part = "/".join(sorted(gen["vg"]))
    b_part = "/".join(sorted(gen["b"]))
    return f"w:{w_part}|vg:{vg_part}|b:{b_part}|sex:{gen['sex']}"


def _parse_genotype_key(key: str) -> dict:
    """Inverse of _genotype_key."""
    parts = key.split("|")
    w_str = parts[0][2:]
    vg_str = parts[1][3:]
    b_str = parts[2][2:]
    sex_str = parts[3][4:]
    return {
        "w": sorted(w_str.split("/")),
        "vg": sorted(vg_str.split("/")),
        "b": sorted(b_str.split("/")),
        "sex": sex_str,
    }


def _chr2_phase(vg: List[str], b: List[str]) -> str:
    """Return 'cis', 'trans' or 'homozygous' for the chr2 loci."""
    if vg[0] == vg[1] or b[0] == b[1]:
        return "homozygous"
    # cis: dominant alleles on same chromosome
    if (vg[0] == "vg+" and b[0] == "b+") or (vg[0] == "vg" and b[0] == "b"):
        return "cis"
    return "trans"


def _female_gametes(gen: dict, rf: float) -> List[Tuple[dict, float]]:
    """All possible female haploid gametes with probabilities.

    Eye: picks one X (each allele equally likely).
    Chr2: crossing over in females – parental and recombinant chromosomes.
    """
    rf_prob = rf / 100.0
    results: List[Tuple[dict, float]] = []

    for w_allele in gen["w"]:
        w_prob = 0.5  # each of the two X's equally likely

        vg = gen["vg"]
        b = gen["b"]

        # The two homologous chr2 chromosomes: (vg[i], b[i])
        chroms = [(vg[0], b[0]), (vg[1], b[1])]

        if vg[0] == vg[1] and b[0] == b[1]:
            # Both loci homozygous – only one type of chr2 gamete
            results.append((
                {"w": [w_allele], "vg": [vg[0]], "b": [b[0]]},
                w_prob * 1.0,
            ))
        else:
            # Parental types: intact chromosomes
            for i in range(2):
                results.append((
                    {"w": [w_allele], "vg": [chroms[i][0]], "b": [chroms[i][1]]},
                    w_prob * (1.0 - rf_prob) * 0.5,
                ))
            # Recombinant types: cross-over between vg and b
            results.append((
                {"w": [w_allele], "vg": [chroms[0][0]], "b": [chroms[1][1]]},
                w_prob * rf_prob * 0.5,
            ))
            results.append((
                {"w": [w_allele], "vg": [chroms[1][0]], "b": [chroms[0][1]]},
                w_prob * rf_prob * 0.5,
            ))

    return results


def _male_gametes(gen: dict) -> List[Tuple[dict, float]]:
    """All possible male haploid gametes with probabilities.

    Males are achiasmate – no crossing over on chr2.
    Sex chromosomes: X (carries w allele) or Y.
    """
    results: List[Tuple[dict, float]] = []

    # X gamete (produces female offspring)
    results.append((
        {"w": [gen["w"][0]], "vg": [gen["vg"][0]], "b": [gen["b"][0]], "sex_factor": "X"},
        0.5 * 0.5,
    ))
    results.append((
        {"w": [gen["w"][0]], "vg": [gen["vg"][1]], "b": [gen["b"][1]], "sex_factor": "X"},
        0.5 * 0.5,
    ))
    # Y gamete (produces male offspring) – no w allele on Y
    results.append((
        {"w": [], "vg": [gen["vg"][0]], "b": [gen["b"][0]], "sex_factor": "Y"},
        0.5 * 0.5,
    ))
    results.append((
        {"w": [], "vg": [gen["vg"][1]], "b": [gen["b"][1]], "sex_factor": "Y"},
        0.5 * 0.5,
    ))

    return results


def _combine_gametes(
    female_gen: dict,
    male_gen: dict,
    rf: float,
    brood_size: int,
) -> Dict[str, int]:
    """Deterministically compute offspring genotype counts.

    Returns a dict mapping genotype_key -> count.
    The sum of counts always equals brood_size.
    """
    f_gametes = _female_gametes(female_gen, rf)
    m_gametes = _male_gametes(male_gen)

    # Build probability map: genotype_key -> probability
    prob_map: Dict[str, float] = {}

    for fg, fp in f_gametes:
        for mg, mp in m_gametes:
            # Determine sex and eye alleles
            if mg.get("sex_factor") == "Y":
                # Male offspring: gets X from mother, Y from father
                eye = fg["w"]  # one allele from mother
                sex = "male"
            else:
                # Female offspring: gets X from both parents
                eye = sorted(fg["w"] + mg["w"])
                sex = "female"

            # Chr2: one chromosome from each parent
            vg = sorted([fg["vg"][0], mg["vg"][0]])
            b = sorted([fg["b"][0], mg["b"][0]])

            child = {"w": eye, "vg": vg, "b": b, "sex": sex}
            key = _genotype_key(child)
            prob_map[key] = prob_map.get(key, 0.0) + fp * mp

    # Convert probabilities to integer counts summing to brood_size
    total_prob = sum(prob_map.values())
    raw: Dict[str, float] = {k: v / total_prob * brood_size for k, v in prob_map.items()}

    # Round down and distribute remainder
    counts: Dict[str, int] = {k: int(v) for k, v in raw.items()}
    remainder = brood_size - sum(counts.values())

    # Sort keys by fractional part descending for fair distribution
    if remainder > 0:
        keys_sorted = sorted(raw.keys(), key=lambda k: raw[k] - int(raw[k]), reverse=True)
        for i in range(remainder):
            counts[keys_sorted[i]] += 1

    return counts


def _phenotype_from_genotype_key(gk: str) -> str:
    """Return the phenotype+sex key for a genotype key."""
    gen = _parse_genotype_key(gk)
    return _phenotype_key(gen)


def _aggregate_phenotypes(genotype_counts: Dict[str, int]) -> Dict[str, int]:
    """Convert internal genotype counts to observable phenotype counts."""
    phen: Dict[str, int] = {}
    for gk, cnt in genotype_counts.items():
        pk = _phenotype_from_genotype_key(gk)
        phen[pk] = phen.get(pk, 0) + cnt
    return phen


def _select_from_genotype_pool(
    pool: Dict[str, int],
    phenotype_sex_counts: Dict[str, int],
) -> Tuple[Dict[str, int], Dict[str, int], Optional[str]]:
    """Remove flies matching given phenotype+sex keys from a genotype pool.

    Returns (remaining_pool, taken_genotypes, error_string).
    On error the pool is unchanged and error is non-None.
    """
    # Build a reverse map: phenotype_key -> list of genotype_keys that produce it
    phen_to_gen: Dict[str, List[str]] = {}
    for gk in pool:
        pk = _phenotype_from_genotype_key(gk)
        phen_to_gen.setdefault(pk, []).append(gk)

    # Validate all requested keys exist
    for pk in phenotype_sex_counts:
        if pk not in phen_to_gen:
            available = sorted(phen_to_gen.keys())
            return pool, {}, (
                f"Phenotype+sex key '{pk}' not found in vial. "
                f"Available keys: {available}"
            )

    # Validate counts
    available_phen_counts = _aggregate_phenotypes(pool)
    for pk, req in phenotype_sex_counts.items():
        avail = available_phen_counts.get(pk, 0)
        if req > avail:
            return pool, {}, (
                f"Insufficient flies of type '{pk}'. Requested {req}, available {avail}."
            )

    # Perform selection: proportionally take from each contributing genotype
    taken: Dict[str, int] = {}
    remaining = dict(pool)

    for pk, req_count in phenotype_sex_counts.items():
        gen_keys = phen_to_gen[pk]
        # Compute total available for this phenotype
        total_avail = sum(pool.get(gk, 0) for gk in gen_keys)

        to_take: Dict[str, int] = {}
        for gk in gen_keys:
            avail = pool.get(gk, 0)
            # Proportional allocation
            raw = req_count * avail / total_avail
            to_take[gk] = int(raw)

        # Distribute remaining
        taken_so_far = sum(to_take.values())
        leftover = req_count - taken_so_far
        if leftover > 0:
            fracs = {gk: (req_count * pool.get(gk, 0) / total_avail) - int(
                req_count * pool.get(gk, 0) / total_avail) for gk in gen_keys}
            for gk in sorted(fracs, key=lambda k: fracs[k], reverse=True):
                if leftover <= 0:
                    break
                to_take[gk] = to_take.get(gk, 0) + 1
                leftover -= 1

        for gk, take_cnt in to_take.items():
            if take_cnt > 0:
                taken[gk] = taken.get(gk, 0) + take_cnt
                remaining[gk] = remaining.get(gk, 0) - take_cnt
                if remaining[gk] <= 0:
                    del remaining[gk]

    return remaining, taken, None


# =============================================================================
# Pydantic Models
# =============================================================================

class Vial(BaseModel):
    """A single culture vessel (founder vial or cross vial)."""
    vial_id: str = Field(..., description="Unique identifier")
    parent_vial_ids: List[str] = Field(
        default_factory=list,
        description="Source vials for the parents",
    )
    day_created: int = Field(
        default=0,
        description="Day on which this vial was created",
    )
    days_elapsed: int = Field(
        default=0,
        description="Days of development completed so far",
    )
    stage: str = Field(
        default="eggs",
        description="Developmental stage: eggs, larvae, pupae, adults",
    )
    food_remaining: float = Field(
        default=1.0,
        ge=0.0,
        description="Fraction of food remaining (1.0 = full)",
    )
    total_eggs: int = Field(
        default=0,
        ge=0,
        description="Total fertilised eggs laid in this vial",
    )
    total_adults: int = Field(
        default=0,
        ge=0,
        description="Number of living adult flies",
    )
    adult_males: int = Field(default=0, ge=0, description="Adult male count")
    adult_females: int = Field(default=0, ge=0, description="Adult female count")
    phenotype_counts: Dict[str, int] = Field(
        default_factory=dict,
        description="Observable phenotype+sex → count (populated at adulthood)",
    )
    is_exhausted: bool = Field(
        default=False,
        description="True when food depleted or all flies selected out",
    )
    food_exhaustion_reported: bool = Field(
        default=False,
        description="Whether food exhaustion has already been reported",
    )
    is_founder: bool = Field(
        default=False,
        description="True for initial unknown-genotype vials",
    )
    # Internal (never exposed to agent)
    genotype_counts: Dict[str, int] = Field(
        default_factory=dict,
        description="Internal: genotype_key → count (hidden from agent)",
    )
    # For founder vials only: the true genotypes per sex
    true_genotype: Optional[Dict[str, Dict[str, List[str]]]] = Field(
        default=None,
        description="Hidden founder genotypes per sex: {female: ..., male: ...}",
    )


class TheFlyRoomState(BaseModel):
    """Complete environment state, singleton."""
    day: int = Field(default=0, ge=0, description="Current simulated day")
    is_active: bool = Field(
        default=True,
        description="Whether the episode is still in progress",
    )
    win_condition: str = Field(
        default="report_genotypes",
        description="report_genotypes or true_breeding_stock",
    )
    target_phenotype: Optional[str] = Field(
        default=None,
        description="Required phenotype for true_breeding_stock win condition",
    )
    total_calls: int = Field(default=0, ge=0, description="Tool calls made so far")
    call_limit: int = Field(default=200, ge=1, description="Max tool calls before loss")
    temperature: float = Field(
        default=25.0,
        description="Incubation temperature °C (fixed at 25.0)",
    )
    recombination_frequency: float = Field(
        default=18.5,
        ge=0.0,
        le=50.0,
        description="Recombination frequency between vg and b in centimorgans",
    )
    next_vial_id: int = Field(default=1, ge=1, description="Auto-increment counter")
    vials: Dict[str, Vial] = Field(
        default_factory=dict,
        description="All vials keyed by vial_id",
    )
    # Holding pool for selected flies: vial_id -> {genotype_key: count}
    selected_pool: Dict[str, Dict[str, int]] = Field(
        default_factory=dict,
        description="Flies selected from each vial, awaiting cross",
    )


DATABASE_SCHEMA = [Vial, TheFlyRoomState]


# =============================================================================
# Environment Class
# =============================================================================

class TheFlyRoom:
    """Drosophila genetics lab – infer hidden genotypes through breeding."""

    def __init__(self, config: dict):
        self.config = TheFlyRoomState(**config)

        # Initialise founder vials if provided in config
        founder_configs = config.get("founder_vials", [])
        if not founder_configs:
            # Default: Episode 1 – all wild-type homozygous
            founder_configs = [
                {
                    "vial_id": "founder_01",
                    "genotype": {
                        "female": {
                            "w": ["w+", "w+"],
                            "vg": ["vg+", "vg+"],
                            "b": ["b+", "b+"],
                        },
                        "male": {
                            "w": ["w+"],
                            "vg": ["vg+", "vg+"],
                            "b": ["b+", "b+"],
                        },
                    },
                }
            ]

        for fc in founder_configs:
            vial_id = fc.get("vial_id", "founder_01")
            gt = fc["genotype"]
            rf = self.config.recombination_frequency

            # Build genotype counts for founder flies
            g_counts: Dict[str, int] = {}
            # Females
            f_gen = {"w": sorted(gt["female"]["w"]), "vg": sorted(gt["female"]["vg"]),
                     "b": sorted(gt["female"]["b"]), "sex": "female"}
            g_counts[_genotype_key(f_gen)] = 15
            # Males
            m_gen = {"w": sorted(gt["male"]["w"]), "vg": sorted(gt["male"]["vg"]),
                     "b": sorted(gt["male"]["b"]), "sex": "male"}
            g_counts[_genotype_key(m_gen)] = 15

            founder_vial = Vial(
                vial_id=vial_id,
                stage="adults",
                total_adults=30,
                adult_males=15,
                adult_females=15,
                phenotype_counts=_aggregate_phenotypes(g_counts),
                day_created=0,
                days_elapsed=0,
                total_eggs=0,
                genotype_counts=g_counts,
                is_founder=True,
                true_genotype=gt,
            )
            self.config.vials[vial_id] = founder_vial

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _next_id(self) -> str:
        n = self.config.next_vial_id
        self.config.next_vial_id = n + 1
        return f"vial_{n:02d}"

    def _count_call(self) -> None:
        self.config.total_calls += 1
        if self.config.total_calls >= self.config.call_limit:
            self.config.is_active = False

    def _get_vial(self, vial_id: str) -> Optional[Vial]:
        return self.config.vials.get(vial_id)

    def _consume_food_one_day(self, vial: Vial) -> Optional[str]:
        """Consume food for one day at current stage rates.
        Returns warning message if food exhausted, None otherwise.
        
        Consumption rates (per fly per day):
          Egg:     0.0
          Larva:   0.006 (weighted avg of 1st/2nd=0.001, 3rd=0.010)
          Pupa:    0.001
          Adult:   0.002
        """
        if vial.food_remaining <= 0 or vial.is_exhausted:
            return None

        # Adult consumption
        adult_cons = vial.total_adults * 0.002

        # Immature consumption (only pre-adult stages)
        if vial.stage in ("eggs", "larvae", "pupae"):
            immatures = vial.total_eggs
        else:
            immatures = 0

        if vial.stage == "larvae":
            immature_cons = immatures * 0.006
        elif vial.stage == "pupae":
            immature_cons = immatures * 0.001
        else:
            immature_cons = 0.0

        daily_cons = adult_cons + immature_cons
        vial.food_remaining = max(0.0, vial.food_remaining - daily_cons)

        if vial.food_remaining <= 0 and immatures > 0:
            # All immature flies die; surviving adults remain
            # Remove immature flies from genotype_counts
            # Since all immatures die, we keep only the adult fraction
            total_pop = vial.total_adults + vial.total_eggs
            if total_pop > 0 and vial.total_eggs > 0:
                new_gc: Dict[str, int] = {}
                for gk, cnt in vial.genotype_counts.items():
                    adult_fraction = vial.total_adults / total_pop
                    adult_cnt = int(cnt * adult_fraction)
                    if adult_cnt > 0:
                        new_gc[gk] = new_gc.get(gk, 0) + adult_cnt
                vial.genotype_counts = new_gc

            vial.total_eggs = 0
            vial.phenotype_counts = _aggregate_phenotypes(vial.genotype_counts)

            if vial.total_adults == 0:
                vial.is_exhausted = True

            if not vial.food_exhaustion_reported:
                vial.food_exhaustion_reported = True
                return (
                    f"Food exhausted in {vial.vial_id}. "
                    f"All larvae and pupae have died."
                )

        return None

    def _advance_one_day(self, vial: Vial) -> Optional[dict]:
        """Advance a single vial by one day.
        Returns update dict if stage changed, else None."""
        if vial.is_exhausted:
            return None

        old_stage = vial.stage

        # Increment days elapsed
        vial.days_elapsed += 1

        # Stage transitions
        if vial.stage == "eggs" and vial.days_elapsed >= 1:
            vial.stage = "larvae"

        if vial.stage == "larvae" and vial.days_elapsed >= 5:
            vial.stage = "pupae"

        if vial.stage == "pupae" and vial.days_elapsed >= 9:
            vial.stage = "adults"
            # Populate phenotype counts from genotype_counts
            vial.phenotype_counts = _aggregate_phenotypes(vial.genotype_counts)
            total_adults = sum(vial.genotype_counts.values())
            vial.total_adults = total_adults
            males = 0
            females = 0
            for gk, cnt in vial.genotype_counts.items():
                gen = _parse_genotype_key(gk)
                if gen["sex"] == "male":
                    males += cnt
                else:
                    females += cnt
            vial.adult_males = males
            vial.adult_females = females

        # Only report update on actual change: stage transition,
        # or food exhaustion newly reported
        if old_stage != vial.stage or vial.food_exhaustion_reported:
            # Clear the flag so it's only reported once
            was_exhausted = vial.food_exhaustion_reported
            if was_exhausted and old_stage == vial.stage:
                vial.food_exhaustion_reported = False  # consumed for reporting
            return {
                "vial_id": vial.vial_id,
                "stage": vial.stage,
                "days_elapsed": vial.days_elapsed,
                "food_remaining": round(vial.food_remaining, 4),
                "adult_counts": {
                    "males": vial.adult_males,
                    "females": vial.adult_females,
                },
            }
        return None

    def _resolve_parent_genotypes(
        self,
        vial_id: str,
        female_count: int,
        male_count: int,
    ) -> Tuple[Optional[dict], Optional[dict], Optional[str]]:
        """Get the exact genotype dicts for selected parents.

        Returns (female_genotype, male_genotype, error).
        On error both genotypes are None.
        """
        pool = self.config.selected_pool.get(vial_id, {})
        if not pool:
            # No selected flies – try using the vial itself (founder vial)
            vial = self._get_vial(vial_id)
            if vial is None:
                return None, None, f"Vial '{vial_id}' not found."
            if vial.is_exhausted:
                return None, None, f"Vial '{vial_id}' is exhausted."
            if vial.stage != "adults":
                return None, None, (
                    f"Cannot cross: flies in vial {vial_id} have not yet "
                    f"reached adulthood. Current stage: {vial.stage}. "
                    f"Wait for them to mature (advance_time to at least "
                    f"day_created+9)."
                )

            # Use the vial's current population
            pool = dict(vial.genotype_counts)

        # Separate into female and male genotypes
        female_genotypes: Dict[str, int] = {}
        male_genotypes: Dict[str, int] = {}
        for gk, cnt in pool.items():
            gen = _parse_genotype_key(gk)
            if gen["sex"] == "female":
                female_genotypes[gk] = cnt
            else:
                male_genotypes[gk] = cnt

        total_females = sum(female_genotypes.values())
        total_males = sum(male_genotypes.values())

        if female_count > total_females:
            return None, None, (
                f"Insufficient females in {vial_id}. "
                f"Available: {total_females}, requested: {female_count}."
            )
        if male_count > total_males:
            return None, None, (
                f"Insufficient males in {vial_id}. "
                f"Available: {total_males}, requested: {male_count}."
            )

        # Select the required number of females, preserving genotype proportions
        female_taken: Dict[str, int] = {}
        remaining_f = dict(female_genotypes)
        if female_count > 0:
            to_take_f, err = _proportional_select(
                female_genotypes, female_count
            )
            if err:
                return None, None, err
            female_taken = to_take_f

        male_taken: Dict[str, int] = {}
        remaining_m = dict(male_genotypes)
        if male_count > 0:
            to_take_m, err = _proportional_select(
                male_genotypes, male_count
            )
            if err:
                return None, None, err
            male_taken = to_take_m

        # Build composite parent genotypes (representative for gamete computation)
        # We need to handle multiple genotypes proportionally.
        # For simplicity and determinism, we compute offspring for each
        # female_genotype × male_genotype combination, weighted by their counts.
        # Return the taken dicts so caller can compute weighted offspring.
        return (female_taken, male_taken, None)

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------

    @tool
    def cross(
        self,
        vial_id: str,
        female_count: int,
        male_count: int,
        brood_size: int = 40,
    ) -> dict:
        """Create a new vial by crossing selected parents.

        Selected flies must first be removed from the source vial via
        `select`. Alternatively, if no `select` was called, the vial's
        whole adult population is used.  Parents are removed from the
        source vial / holding pool.  Offspring genotype distribution is
        computed deterministically from the hidden parental genotypes,
        the recombination frequency, and brood_size.

        Note: every call counts toward the 200-call episode limit,
        including calls that fail due to precondition violations.

        Args:
            vial_id: Source vial containing adult flies to use as parents.
            female_count: Number of female flies to take.
            male_count: Number of male flies to take.
            brood_size: Target adult progeny count (4–120). Default 40.

        Returns:
            Dict with new vial_id, parent vial, stage, day_created,
            brood_size.
        """
        self._count_call()
        if not self.config.is_active:
            return {"error": "Episode has ended."}

        # Validate brood_size
        if not (4 <= brood_size <= 120):
            return {"error": f"brood_size must be between 4 and 120, got {brood_size}."}

        # Resolve parent genotypes
        result = self._resolve_parent_genotypes(
            vial_id, female_count, male_count
        )
        if result[2] is not None:
            return {"error": result[2]}

        female_taken, male_taken = result[0], result[1]

        if not female_taken or not male_taken:
            return {"error": "Both female and male parents are required for a cross."}
        pool = self.config.selected_pool.get(vial_id, {})
        vial = self._get_vial(vial_id)
        if vial is None:
            return {"error": f"Vial '{vial_id}' not found."}

        if pool:
            # Reduce from holding pool
            for gk, cnt in female_taken.items():
                pool[gk] = pool.get(gk, 0) - cnt
                if pool[gk] <= 0:
                    del pool[gk]
            for gk, cnt in male_taken.items():
                pool[gk] = pool.get(gk, 0) - cnt
                if pool[gk] <= 0:
                    del pool[gk]
            if not pool:
                self.config.selected_pool.pop(vial_id, None)
        else:
            # Reduce from vial directly
            for gk, cnt in female_taken.items():
                vial.genotype_counts[gk] = vial.genotype_counts.get(gk, 0) - cnt
                if vial.genotype_counts[gk] <= 0:
                    del vial.genotype_counts[gk]
            for gk, cnt in male_taken.items():
                vial.genotype_counts[gk] = vial.genotype_counts.get(gk, 0) - cnt
                if vial.genotype_counts[gk] <= 0:
                    del vial.genotype_counts[gk]
            # Update adult counts
            vial.adult_females = sum(
                c for gk, c in vial.genotype_counts.items()
                if _parse_genotype_key(gk)["sex"] == "female"
            )
            vial.adult_males = sum(
                c for gk, c in vial.genotype_counts.items()
                if _parse_genotype_key(gk)["sex"] == "male"
            )
            vial.total_adults = vial.adult_females + vial.adult_males
            vial.phenotype_counts = _aggregate_phenotypes(vial.genotype_counts)
            if vial.total_adults == 0:
                vial.is_exhausted = True

        # Compute offspring genotype distribution
        # We need to combine each female genotype × each male genotype
        rf = self.config.recombination_frequency
        offspring_counts: Dict[str, int] = {}
        total_parent_combos = 0

        for fgk, fcnt in female_taken.items():
            fgen = _parse_genotype_key(fgk)
            for mgk, mcnt in male_taken.items():
                mgen = _parse_genotype_key(mgk)
                weight = fcnt * mcnt
                total_parent_combos += weight

                # Compute offspring for this pair
                combo_counts = _combine_gametes(fgen, mgen, rf, brood_size)
                # Scale by weight
                for ok, oc in combo_counts.items():
                    scaled = oc * weight
                    offspring_counts[ok] = offspring_counts.get(ok, 0) + scaled

        # Normalize to brood_size
        if total_parent_combos > 0:
            total_offspring = sum(offspring_counts.values())
            if total_offspring > 0:
                scale = brood_size / total_offspring
                raw = {k: v * scale for k, v in offspring_counts.items()}
                final_counts: Dict[str, int] = {k: int(v) for k, v in raw.items()}
                remainder = brood_size - sum(final_counts.values())
                if remainder > 0:
                    for k in sorted(raw.keys(), key=lambda x: raw[x] - int(raw[x]), reverse=True):
                        if remainder <= 0:
                            break
                        final_counts[k] = final_counts.get(k, 0) + 1
                        remainder -= 1
            else:
                final_counts = {}
        else:
            final_counts = {}

        # Create new vial
        new_id = self._next_id()
        new_vial = Vial(
            vial_id=new_id,
            parent_vial_ids=[vial_id],
            day_created=self.config.day,
            days_elapsed=0,
            stage="eggs",
            food_remaining=1.0,
            total_eggs=brood_size,
            genotype_counts=final_counts,
            is_founder=False,
        )
        self.config.vials[new_id] = new_vial

        # Warn if brood_size > female_count * 30
        warning = None
        if female_count > 0 and brood_size > female_count * 30:
            warning = (
                f"Warning: brood_size ({brood_size}) exceeds "
                f"{female_count} females × 30. Some eggs may fail to hatch."
            )

        result_dict = {
            "vial_id": new_id,
            "parent_vial": vial_id,
            "stage": "eggs",
            "day_created": self.config.day,
            "brood_size": brood_size,
        }
        if warning:
            result_dict["warning"] = warning

        return result_dict

    @tool
    def advance_time(self, days: int = 1) -> dict:
        """Advance the simulation by a number of days.

        Increments the global day counter one day at a time, so that
        stage transitions and food consumption are handled correctly
        for each intermediate day.  When a vial reaches adulthood,
        phenotype counts become visible.

        Note: every call counts toward the 200-call episode limit,
        including calls that fail due to precondition violations.

        Args:
            days: Number of days to advance (1–30). Default 1.

        Returns:
            Dict with new day and vial update information.
        """
        self._count_call()
        if not (1 <= days <= 30):
            return {"error": f"days must be between 1 and 30, got {days}."}

        vial_updates = []
        food_warnings = []

        for _ in range(days):
            self.config.day += 1

            for vial in self.config.vials.values():
                if vial.is_exhausted:
                    continue

                # Consume food for this day (at current stage)
                warn = self._consume_food_one_day(vial)
                if warn:
                    food_warnings.append(warn)

                # Advance one day and check stage transitions
                update = self._advance_one_day(vial)
                if update:
                    vial_updates.append(update)

        result = {
            "day": self.config.day,
            "vial_updates": vial_updates,
        }
        if food_warnings:
            result["warnings"] = food_warnings

        return result

    @tool
    def observe(self, vial_id: str) -> dict:
        """Observe the current state of a vial.

        If the vial has reached adulthood, full phenotype counts are
        returned.  Otherwise only stage information is provided.

        Note: every call counts toward the 200-call episode limit,
        including calls that fail due to precondition violations.

        Args:
            vial_id: The vial to observe.

        Returns:
            Dict with vial state information.
        """
        self._count_call()
        vial = self._get_vial(vial_id)
        if vial is None:
            return {"error": f"Vial '{vial_id}' not found."}

        base = {
            "vial_id": vial_id,
            "stage": vial.stage,
            "day": self.config.day,
            "days_elapsed": vial.days_elapsed,
            "food_remaining": round(vial.food_remaining, 4),
        }

        if vial.stage == "adults":
            base["adult_males"] = vial.adult_males
            base["adult_females"] = vial.adult_females
            base["phenotype_counts"] = dict(vial.phenotype_counts)
            if vial.is_exhausted:
                base["message"] = "This vial is exhausted."
        else:
            base["message"] = (
                f"Flies are still in {vial.stage} stage. "
                "Adult phenotypes not yet observable."
            )

        if vial.is_exhausted and vial.stage != "adults":
            base["message"] = "This vial is exhausted."

        return base

    @tool
    def select(
        self,
        vial_id: str,
        phenotype_sex_counts: dict,
    ) -> dict:
        """Select specific flies from a vial for subsequent crossing.

        Removes flies matching the given phenotype+sex keys from the
        source vial and places them into a holding pool associated with
        that vial.  The next `cross` from the same vial_id will use
        these selected flies as parents.

        Note: every call counts toward the 200-call episode limit,
        including calls that fail due to precondition violations.

        Args:
            vial_id: Source vial containing adult flies.
            phenotype_sex_counts: Mapping of phenotype+sex keys to
                counts, e.g. {"Red_Normal_Gray_female": 5}.

        Returns:
            Dict with selected counts and remaining counts in vial.
        """
        self._count_call()
        vial = self._get_vial(vial_id)
        if vial is None:
            return {"error": f"Vial '{vial_id}' not found."}
        if vial.is_exhausted:
            return {"error": f"Vial '{vial_id}' is exhausted."}
        if vial.stage != "adults":
            return {"error": (
                f"Cannot select: flies in vial {vial_id} are not yet adult. "
                f"Current stage: {vial.stage}."
            )}

        if not phenotype_sex_counts:
            return {"error": "phenotype_sex_counts must contain at least one entry."}

        # Perform the selection from the vial's genotype pool
        remaining, taken, err = _select_from_genotype_pool(
            vial.genotype_counts, phenotype_sex_counts
        )
        if err is not None:
            return {"error": err}

        # Update vial state
        vial.genotype_counts = remaining
        vial.phenotype_counts = _aggregate_phenotypes(remaining)
        vial.adult_females = sum(
            c for gk, c in remaining.items()
            if _parse_genotype_key(gk)["sex"] == "female"
        )
        vial.adult_males = sum(
            c for gk, c in remaining.items()
            if _parse_genotype_key(gk)["sex"] == "male"
        )
        vial.total_adults = vial.adult_females + vial.adult_males

        # Update founder vial available counts
        if vial.is_founder:
            # For founder vials, we track males_available / females_available
            # via vial.adult_males / adult_females; these were just updated.
            pass

        if vial.total_adults == 0:
            vial.is_exhausted = True

        # Add taken flies to holding pool
        if vial_id not in self.config.selected_pool:
            self.config.selected_pool[vial_id] = {}
        pool = self.config.selected_pool[vial_id]
        for gk, cnt in taken.items():
            pool[gk] = pool.get(gk, 0) + cnt

        return {
            "vial_id": vial_id,
            "selected": phenotype_sex_counts,
            "remaining_in_vial": dict(vial.phenotype_counts),
        }

    @tool
    def flip_vial(self, vial_id: str) -> dict:
        """Transfer all living adults to a fresh vial with new food.

        The original vial is marked exhausted; the new vial retains the
        same adult population and phenotype counts.

        Note: every call counts toward the 200-call episode limit,
        including calls that fail due to precondition violations.

        Args:
            vial_id: The vial to flip.

        Returns:
            Dict with old/new vial IDs and number of adults transferred.
        """
        self._count_call()
        vial = self._get_vial(vial_id)
        if vial is None:
            return {"error": f"Vial '{vial_id}' not found."}
        if vial.is_exhausted:
            return {"error": f"Vial '{vial_id}' is exhausted."}
        if vial.stage != "adults" or vial.total_adults == 0:
            return {"error": "No adults to transfer."}

        # Create new vial with same adult data but fresh food
        new_id = self._next_id()
        new_vial = Vial(
            vial_id=new_id,
            parent_vial_ids=[vial_id],
            day_created=vial.day_created,
            days_elapsed=vial.days_elapsed,
            stage="adults",
            food_remaining=1.0,
            total_eggs=0,
            total_adults=vial.total_adults,
            adult_males=vial.adult_males,
            adult_females=vial.adult_females,
            phenotype_counts=dict(vial.phenotype_counts),
            genotype_counts=dict(vial.genotype_counts),
            is_founder=False,
        )
        self.config.vials[new_id] = new_vial

        # Mark old vial exhausted
        vial.is_exhausted = True

        return {
            "old_vial_id": vial_id,
            "new_vial_id": new_id,
            "adults_transferred": vial.total_adults,
            "food_remaining_in_original": round(vial.food_remaining, 4),
        }

    @tool
    def report_genotypes(
        self,
        founder_vial_id: str,
        genotype_dict: dict,
    ) -> dict:
        """Report the hypothesised genotype of a founder vial.

        The genotype_dict should contain top-level "female" and "male" keys,
        each mapping locus symbols to allele lists::
            {"female": {"w": ["w+", "w+"], "vg": ["vg+", "vg+"], "b": ["b+", "b+"]},
             "male": {"w": ["w+"], "vg": ["vg+", "vg+"], "b": ["b+", "b+"]}}
        For X-linked w, males have one allele, females two.

        Note: every call counts toward the 200-call episode limit,
        including calls that fail due to precondition violations.

        Args:
            founder_vial_id: The founder vial whose genotype is reported.
            genotype_dict: Guessed genotype per sex.

        Returns:
            Dict with result and message.
        """
        self._count_call()
        if not self.config.is_active:
            return {"error": "Episode has ended."}

        vial = self._get_vial(founder_vial_id)
        if vial is None:
            return {"error": f"Vial '{founder_vial_id}' not found."}
        if not vial.is_founder:
            return {
                "result": "error",
                "message": "That vial is not a founder vial.",
            }

        true_gt = vial.true_genotype
        if true_gt is None:
            return {"error": "Founder vial has no true genotype data."}

        # Validate the guess format per sex
        for sex in ("female", "male"):
            if sex in genotype_dict:
                guessed = genotype_dict[sex]
                if not isinstance(guessed, dict) or not set(guessed.keys()).issuperset({"w", "vg", "b"}):
                    return {
                        "result": "error",
                        "message": (
                            f"genotype_dict[{sex!r}] must contain keys for all three loci: "
                            f"w, vg, b. Got: {list(guessed.keys()) if isinstance(guessed, dict) else type(guessed).__name__}"
                        ),
                    }

        # Compare for each sex present in the founder vial
        for sex in ("female", "male"):
            if sex not in true_gt:
                continue
            true_alleles = true_gt[sex]
            if sex not in genotype_dict:
                # If the guess doesn't include this sex, it's wrong
                return {
                    "result": "incorrect",
                    "message": (
                        "The reported genotype does not match. "
                        "Review your observations and try again."
                    ),
                }
            guessed_alleles = genotype_dict[sex]

            for locus in ("w", "vg", "b"):
                true_locus = sorted(true_alleles.get(locus, []))
                guessed_locus = sorted(guessed_alleles[locus])
                if true_locus != guessed_locus:
                    return {
                        "result": "incorrect",
                        "message": (
                            "The reported genotype does not match. "
                            "Review your observations and try again."
                        ),
                    }

        # All correct – win!
        self.config.is_active = False
        return {
            "result": "correct",
            "message": (
                "Founder genotype confirmed! You have successfully "
                "deduced the genetic makeup of the founder stock."
            ),
            "is_active": False,
        }

    @tool
    def status(self) -> dict:
        """Return a snapshot of the overall environment state.

        No side effects.

        Note: every call counts toward the 200-call episode limit,
        including calls that fail due to precondition violations.

        Args: None

        Returns:
            Dict with day, is_active, total_calls, call_limit, vials
            list, founder_vials list, and win condition info.
        """
        self._count_call()
        vials_info = []
        founder_info = []

        for vial in self.config.vials.values():
            info = {
                "vial_id": vial.vial_id,
                "stage": vial.stage,
                "days_elapsed": vial.days_elapsed,
                "adult_count": vial.total_adults,
            }
            vials_info.append(info)
            if vial.is_founder:
                founder_info.append({
                    "vial_id": vial.vial_id,
                    "males": vial.adult_males,
                    "females": vial.adult_females,
                })

        return {
            "day": self.config.day,
            "is_active": self.config.is_active,
            "total_calls": self.config.total_calls,
            "call_limit": self.config.call_limit,
            "vials": vials_info,
            "founder_vials": founder_info,
            "win_condition": self.config.win_condition,
            "target_phenotype": self.config.target_phenotype,
        }


def _proportional_select(
    pool: Dict[str, int],
    count: int,
) -> Tuple[Dict[str, int], Optional[str]]:
    """Select `count` items from a pool, maintaining proportions.

    Returns (selected, error).
    """
    total = sum(pool.values())
    if count > total:
        return {}, f"Requested {count} but only {total} available."

    selected: Dict[str, int] = {}
    remaining_to_take = count

    # First pass: floor division
    fracs: Dict[str, float] = {}
    for k, v in pool.items():
        raw = count * v / total
        selected[k] = int(raw)
        fracs[k] = raw - int(raw)
        remaining_to_take -= selected[k]

    # Second pass: distribute remainder by largest fractional part
    if remaining_to_take > 0:
        for k in sorted(fracs, key=lambda x: fracs[x], reverse=True):
            if remaining_to_take <= 0:
                break
            selected[k] = selected.get(k, 0) + 1
            remaining_to_take -= 1

    return selected, None


TOOL_CLASS = TheFlyRoom
