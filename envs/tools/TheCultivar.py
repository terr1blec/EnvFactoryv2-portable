from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Tuple
import re
import math

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------

# Genetics system:
#   Flower color (recessive epistasis, 9:3:4):
#     A_B_ = Blue
#     A_bb = Red
#     aa__ = White  (aa is recessive epistatic)
#   Stem height (duplicate recessive epistasis, 9:6:1):
#     C_D_ = Tall
#     C_dd = Medium
#     ccD_ = Medium
#     ccdd = Short
#   Linkage: Gene A and Gene D are linked at 20 cM.
#   Disease resistance: 6 independent additive R/r loci.
#     Score = count_of_uppercase_R / 12, range [0, 1].

class Individual(BaseModel):
    """A single plant individual."""
    haplotype1: str = Field(..., pattern=r'^[AaDd]{2}$',
                            description="Linked haplotype (A and D genes), e.g. 'AD'")
    haplotype2: str = Field(..., pattern=r'^[AaDd]{2}$',
                            description="Linked haplotype (A and D genes), e.g. 'ad'")
    B_alleles: str = Field(default='Bb', pattern=r'^[Bb]{2}$',
                           description="B gene genotype (BB, Bb, or bb)")
    C_alleles: str = Field(default='Cc', pattern=r'^[Cc]{2}$',
                           description="C gene genotype (CC, Cc, or cc)")
    R_count: int = Field(default=6, ge=0, le=12,
                         description="Number of uppercase R alleles across 6 resistance loci (0-12)")
    flower_color: str = Field(..., description="Flower color (Blue, Red, White)")
    stem_height: str = Field(..., description="Stem height (Tall, Medium, Short)")
    disease_resistance: float = Field(default=0.0, ge=0.0, le=1.0,
                                      description="Disease resistance score (0-1)")
    generation: int = Field(default=1, ge=1, description="Generation number")

    @property
    def phenotype(self) -> str:
        """Combined phenotype string."""
        return f"{self.flower_color}, {self.stem_height}"

class Cross(BaseModel):
    """A recorded cross between two parents and its offspring."""
    parent1_id: str = Field(..., description="ID of first parent")
    parent2_id: str = Field(..., description="ID of second parent")
    cross_type: str = Field(default="standard", description="Cross type: 'standard', 'testcross', 'self'")
    offspring: List[Individual] = Field(default_factory=list, description="Offspring individuals")
    completed: bool = Field(default=False, description="Whether offspring have been grown")
    generation: int = Field(default=2, description="Generation of offspring")

class LabScenario(BaseModel):
    """Top-level scenario model holding the full lab state."""
    current_time: str = Field(default="2024-01-01T00:00:00Z", description="Current simulation time")
    budget: float = Field(default=200.0, ge=0, description="Remaining lab budget in credits")
    seed_bank: Dict[str, str] = Field(default={
        # Format: "AD_B_C_RRRRRR" where AD=linked haplotype, B/C=single allele, RRRRRR=6 resistance alleles
        "R":  "AD_b_C_RRRRRR",   # AA DD bb CC 12R -> Red (A_bb), Tall (C_D_)
        "W":  "ad_b_c_rrrrrr",   # aa dd bb cc 0R -> White (aa__), Short (ccdd)
        "P":  "AD_B_C_RRRRRR",   # AA DD BB CC 6R -> Blue (A_B_), Tall (C_D_)
        "RP": "Ad_B_C_RRRRRR",   # AA dd BB CC 6R -> Blue (A_B_), Medium (C_dd)
        "RW": "aD_b_C_RRRRRR",   # aa DD bb CC 6R -> White (aa__), Tall (C_D_)
        "PW": "Ad_B_c_RRRRRR",   # AA dd BB cc 6R -> Blue (A_B_), Short (ccdd)
        "TT-1": "ad_b_c_rrrrrr", # Fully recessive tester: White, Short, 0R
    }, description="True-breeding seed bank lines, keyed by line ID, valued by homozygous genotype string")
    crosses: Dict[str, Cross] = Field(default={}, description="Recorded crosses")
    next_cross_id: int = Field(default=1, ge=1, description="Counter for cross IDs")
    grow_count: int = Field(default=0, ge=0, description="Number of grow operations")
    stress_remaining: int = Field(default=0, ge=0, le=3, description="Generations of seasonal stress remaining (0=none)")

    @staticmethod
    def _det_hash(s: str) -> int:
        """Deterministic hash not affected by PYTHONHASHSEED."""
        h = 0
        for ch in s:
            h = (h * 31 + ord(ch)) & 0x7FFFFFFF
        return h

    @staticmethod
    def _compute_flower_color(h1: str, h2: str, B: str) -> str:
        """Recessive epistasis: A_B_=Blue, A_bb=Red, aa__=White."""
        has_A = h1[0] == 'A' or h2[0] == 'A'
        has_B = 'B' in B  # B_ if at least one B allele
        if not has_A:
            return "White"
        elif has_B:
            return "Blue"
        else:
            return "Red"

    @staticmethod
    def _compute_stem_height(h1: str, h2: str, C: str) -> str:
        """Duplicate recessive epistasis: C_D_=Tall, C_dd=Medium, ccD_=Medium, ccdd=Short."""
        has_C = 'C' in C
        has_D = h1[1] == 'D' or h2[1] == 'D'
        if has_C and has_D:
            return "Tall"
        elif has_C and not has_D:
            return "Medium"
        elif not has_C and has_D:
            return "Medium"
        else:
            return "Short"

    @staticmethod
    def _compute_resistance(R_count: int) -> float:
        """Resistance score = R_count / 12, range [0, 1]."""
        return min(1.0, R_count / 12.0)

    @staticmethod
    def _parse_seed_entry(entry: str) -> dict:
        """Parse a seed bank entry string into components.
        Format: "AD_B_C_RRRRRR" where AD is 2-char haplotype,
        B and C are single alleles (uppercase = dominant),
        RRRRRR is 6 chars each R or r.
        """
        parts = entry.split('_')
        hap = parts[0]       # e.g. "AD"
        B = parts[1]         # e.g. "B"
        C = parts[2]         # e.g. "C"
        Rs = parts[3]        # e.g. "RRRRRR"
        R_count = sum(1 for ch in Rs if ch == 'R')
        return {"haplotype": hap, "B": B, "C": C, "R_count": R_count, "R_alleles": Rs}

    @staticmethod
    def _build_gamete_AD(hap1: str, hap2: str, r: float) -> str:
        """Produce a single gamete for the linked A-D region.

        A and D are linked at 20 cM.
        r in [0,1) determines the outcome.
        """
        if hap1 == hap2:
            return hap1
        # 0-0.4: hap1 parental, 0.4-0.8: hap2 parental
        # 0.8-0.9: recombinant (A from 1, D from 2)
        # 0.9-1.0: recombinant (A from 2, D from 1)
        if r < 0.4:
            return hap1
        elif r < 0.8:
            return hap2
        elif r < 0.9:
            return hap2[0] + hap1[1]
        else:
            return hap1[0] + hap2[1]

    @staticmethod
    def _inherit_unlinked(alleles: str, r: float) -> str:
        """Inherit an unlinked pair of alleles (e.g. 'Bb').

        Returns two-char genotype for offspring: picks one allele from parent.
        r in [0,1).
        """
        if alleles[0] == alleles[1]:
            return alleles  # homozygous -> pass same
        # 50% chance of each
        if r < 0.5:
            return alleles[0] + alleles[0]
        else:
            return alleles[1] + alleles[1]

DATABASE_SCHEMA = [Individual, Cross, LabScenario]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class CultivarLab:
    """A plant genetics research laboratory where scientists study Chromablooms."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = LabScenario(**config)

    # -- helpers ----------------------------------------------------------

    def _resolve_parent(self, parent_id: str) -> dict:
        """Resolve a parent ID to its genetic components.

        Returns dict with haplotype1, haplotype2, B_alleles, C_alleles,
        R_count, and generation.
        For seed bank lines, both haplotypes are the same (homozygous).
        """
        if parent_id in self.config.seed_bank:
            entry = self.config.seed_bank[parent_id]
            parsed = LabScenario._parse_seed_entry(entry)
            B_alleles = parsed['B'] + parsed['B']
            C_alleles = parsed['C'] + parsed['C']
            return {
                "haplotype1": parsed['haplotype'],
                "haplotype2": parsed['haplotype'],
                "B_alleles": B_alleles,
                "C_alleles": C_alleles,
                "R_count": parsed['R_count'],
                "generation": 1,
            }
        cross = self.config.crosses.get(parent_id)
        if cross is None:
            raise ValueError(f"Parent '{parent_id}' not found in seed bank or crosses")
        if not cross.offspring:
            raise ValueError(f"Cross '{parent_id}' has no offspring")
        ind = cross.offspring[0]
        return {
            "haplotype1": ind.haplotype1,
            "haplotype2": ind.haplotype2,
            "B_alleles": ind.B_alleles,
            "C_alleles": ind.C_alleles,
            "R_count": ind.R_count,
            "generation": cross.generation,
        }

    def _cost_operation(self, op_type: str, count: int = 0) -> float:
        """Compute flat cost per operation.

        perform_cross: 5 credits
        grow_plants: 10 credits (flat, not per-plant)
        self_cross: 10 credits
        test_cross: 3 credits
        All doubled under seasonal stress.
        """
        costs = {"cross": 5.0, "grow": 10.0, "self": 10.0, "test": 3.0}
        base = costs.get(op_type, 10.0)
        if self.config.stress_remaining > 0:
            base *= 2.0
        return base

    def _check_and_deduct(self, cost: float) -> None:
        """Check budget and deduct."""
        if self.config.budget < cost:
            raise ValueError(
                f"Insufficient budget: need {cost:.1f} credits, have {self.config.budget:.1f}"
            )
        self.config.budget -= cost

    def _apply_stress_noise(self, ind: Individual, i: int, seed_str: str) -> Individual:
        """Apply seasonal stress noise to an individual."""
        if self.config.stress_remaining <= 0:
            return ind

        r_res = LabScenario._det_hash(f"{seed_str}|res|{i}") / 0x7FFFFFFF
        r_color = LabScenario._det_hash(f"{seed_str}|col|{i}") / 0x7FFFFFFF

        # Perturb disease resistance by +/- up to 0.05
        noise = (r_res - 0.5) * 0.1
        new_res = max(0.0, min(1.0, ind.disease_resistance + noise))
        new_R_count = max(0, min(12, round(new_res * 12)))

        # 5% chance of flower color shift
        new_color = ind.flower_color
        if r_color < 0.05:
            # Shift to another color
            colors = [c for c in ("Blue", "Red", "White") if c != ind.flower_color]
            new_color = colors[int(r_color * 100) % len(colors)]

        return Individual(
            haplotype1=ind.haplotype1,
            haplotype2=ind.haplotype2,
            B_alleles=ind.B_alleles,
            C_alleles=ind.C_alleles,
            R_count=new_R_count,
            flower_color=new_color,
            stem_height=ind.stem_height,
            disease_resistance=round(new_res, 4),
            generation=ind.generation,
        )

    def _grow_offspring_from_parents(self, p1: dict, p2: dict, count: int,
                                      generation: int) -> List[Individual]:
        """Generate offspring from two parent genetic descriptions.

        Each offspring gets one gamete from each parent.
        """
        offspring = []
        seed = f"{p1['haplotype1']}|{p1['haplotype2']}|{p2['haplotype1']}|{p2['haplotype2']}|{count}|{generation}"

        for i in range(count):
            # Gamete from parent 1
            r_ad1 = LabScenario._det_hash(f"{seed}|ad1|{i}") / 0x7FFFFFFF
            r_b1  = LabScenario._det_hash(f"{seed}|b1|{i}") / 0x7FFFFFFF
            r_c1  = LabScenario._det_hash(f"{seed}|c1|{i}") / 0x7FFFFFFF
            r_R1  = LabScenario._det_hash(f"{seed}|R1|{i}") / 0x7FFFFFFF

            g_ad1 = LabScenario._build_gamete_AD(p1['haplotype1'], p1['haplotype2'], r_ad1)
            g_B1  = LabScenario._inherit_unlinked(p1['B_alleles'], r_b1)
            g_C1  = LabScenario._inherit_unlinked(p1['C_alleles'], r_c1)

            # Gamete from parent 2
            r_ad2 = LabScenario._det_hash(f"{seed}|ad2|{i}") / 0x7FFFFFFF
            r_b2  = LabScenario._det_hash(f"{seed}|b2|{i}") / 0x7FFFFFFF
            r_c2  = LabScenario._det_hash(f"{seed}|c2|{i}") / 0x7FFFFFFF
            r_R2  = LabScenario._det_hash(f"{seed}|R2|{i}") / 0x7FFFFFFF

            g_ad2 = LabScenario._build_gamete_AD(p2['haplotype1'], p2['haplotype2'], r_ad2)
            g_B2  = LabScenario._inherit_unlinked(p2['B_alleles'], r_b2)
            g_C2  = LabScenario._inherit_unlinked(p2['C_alleles'], r_c2)

            # Combine gametes into offspring genotype
            # B: one allele from each parent
            B_off = g_B1[0] + g_B2[0]
            C_off = g_C1[0] + g_C2[0]

            # Resistance: each parent contributes a random bit at each of 6 loci
            # Use the hash to determine per-locus inheritance
            R_off = 0
            for locus in range(6):
                r_R_locus1 = LabScenario._det_hash(f"{seed}|R1locus{locus}|{i}") / 0x7FFFFFFF
                r_R_locus2 = LabScenario._det_hash(f"{seed}|R2locus{locus}|{i}") / 0x7FFFFFFF
                # Parent 1 contributes uppercase if this is an R allele at this locus
                # p1 has R_count uppercase out of 12 possible (6 loci * 2 alleles)
                # The probability that parent 1 has an R at this specific locus:
                # For a homozygous R parent (R_count=12 at 6 loci means each locus is RR)
                # Actually, let's simplify: we store R_count as total uppercase.
                # For true-breeding RR (R_count=12 when 6 loci * 2 alleles each = 12 max),
                # the parent is RR at every locus.
                # For true-breeding rr (R_count=0), parent is rr at every locus.
                # For F1 Rr at each locus (R_count=6), parent is Rr at each locus.
                p1_has_R = r_R_locus1 < (p1['R_count'] / 12.0)
                p2_has_R = r_R_locus2 < (p2['R_count'] / 12.0)

                if p1_has_R:
                    R_off += 1
                if p2_has_R:
                    R_off += 1

            flower = LabScenario._compute_flower_color(g_ad1, g_ad2, B_off)
            height = LabScenario._compute_stem_height(g_ad1, g_ad2, C_off)
            resistance = LabScenario._compute_resistance(R_off)

            ind = Individual(
                haplotype1=g_ad1,
                haplotype2=g_ad2,
                B_alleles=B_off,
                C_alleles=C_off,
                R_count=R_off,
                flower_color=flower,
                stem_height=height,
                disease_resistance=round(resistance, 4),
                generation=generation,
            )

            ind = self._apply_stress_noise(ind, i, seed)
            offspring.append(ind)
        return offspring

    # -- tools ------------------------------------------------------------

    @tool
    def add_line(self, line_id: str, phenotype: str, haplotype: str = "") -> dict:
        """Add a new true-breeding line to the seed bank.

        Args:
            line_id: Non-empty alphanumeric identifier.
            phenotype: Non-empty phenotype description.
            haplotype: Optional homozygous genotype string (e.g. 'AD_B_C_RRRRRR').
                       Defaults to 'ad_b_c_rrrrrr' if empty.

        Returns:
            Dictionary confirming the line was added.
        """
        if not line_id or not re.match(r'^[a-zA-Z0-9_]+$', line_id):
            raise ValueError(
                f"Invalid line_id '{line_id}': must be non-empty alphanumeric"
            )
        if not phenotype:
            raise ValueError("Phenotype must be non-empty")
        if line_id in self.config.seed_bank:
            raise ValueError(
                f"Line '{line_id}' already exists in seed bank; overwriting not allowed"
            )
        if not haplotype:
            haplotype = "ad_b_c_rrrrrr"
        self.config.seed_bank[line_id] = haplotype
        return {"line_id": line_id, "phenotype": phenotype, "haplotype": haplotype}

    @tool
    def perform_cross(self, line1_id: str, line2_id: str) -> dict:
        """Perform a cross between two parents (lines or existing crosses).

        Costs 5 credits.

        Args:
            line1_id: ID of the first parent.
            line2_id: ID of the second parent.

        Returns:
            Dictionary with the cross ID and parent IDs.
        """
        p1 = self._resolve_parent(line1_id)
        p2 = self._resolve_parent(line2_id)

        cost = self._cost_operation("cross")
        self._check_and_deduct(cost)

        cross_id = f"cross_{self.config.next_cross_id}"
        self.config.next_cross_id += 1

        f1_gen = max(p1['generation'], p2['generation']) + 1

        self.config.crosses[cross_id] = Cross(
            parent1_id=line1_id,
            parent2_id=line2_id,
            cross_type="standard",
            generation=f1_gen,
        )
        return {"cross_id": cross_id, "parent1": line1_id, "parent2": line2_id,
                "generation": f1_gen, "cost": cost}

    @tool
    def grow_plants(self, cross_id: str, count: int) -> dict:
        """Grow offspring plants from a cross.

        Cost: 10 credits flat per batch (doubled under stress).
        After 8 grow operations, seasonal stress activates for 3 generations.

        Args:
            cross_id: The cross ID to grow offspring from.
            count: Number of offspring (1-20).

        Returns:
            Dictionary with the cross_id and list of offspring phenotypes.
        """
        cross = self.config.crosses.get(cross_id)
        if cross is None:
            raise ValueError(f"Cross '{cross_id}' not found")
        if count < 1 or count > 20:
            raise ValueError("Count must be between 1 and 20")

        # Budget check first (no side effects before validation)
        cost = self._cost_operation("grow")
        self._check_and_deduct(cost)

        # Increment grow count and check seasonal stress
        self.config.grow_count += 1
        if self.config.grow_count > 8 and self.config.stress_remaining == 0:
            self.config.stress_remaining = 3

        p1 = self._resolve_parent(cross.parent1_id)
        p2 = self._resolve_parent(cross.parent2_id)

        offspring = self._grow_offspring_from_parents(
            p1, p2, count, cross.generation
        )
        cross.offspring.extend(offspring)
        cross.completed = True

        # Decrement stress counter after this generation
        if self.config.stress_remaining > 0:
            self.config.stress_remaining -= 1

        phenotypes = [ind.phenotype for ind in offspring]
        return {
            "cross_id": cross_id,
            "offspring_count": count,
            "phenotypes": phenotypes,
            "cost": cost,
            "stress_remaining": self.config.stress_remaining,
        }

    @tool
    def self_cross(self, source_id: str, count: int) -> dict:
        """Self-pollinate a plant to produce the next generation (e.g. F1 -> F2).

        Validates budget BEFORE creating any records.

        Args:
            source_id: The line or cross ID to self.
            count: Number of offspring (1-20).

        Returns:
            Dictionary with the new cross ID and offspring phenotypes.
        """
        p = self._resolve_parent(source_id)

        # Budget check FIRST (no side effects before validation)
        if count < 1 or count > 20:
            raise ValueError("Count must be between 1 and 20")
        cost = self._cost_operation("self")
        self._check_and_deduct(cost)

        # Now create records
        cross_id = f"cross_{self.config.next_cross_id}"
        self.config.next_cross_id += 1
        new_gen = p['generation'] + 1

        self.config.crosses[cross_id] = Cross(
            parent1_id=source_id,
            parent2_id=source_id,
            cross_type="self",
            generation=new_gen,
        )
        cross = self.config.crosses[cross_id]

        self.config.grow_count += 1
        if self.config.grow_count > 8 and self.config.stress_remaining == 0:
            self.config.stress_remaining = 3

        offspring = self._grow_offspring_from_parents(
            p, p, count, new_gen
        )
        cross.offspring = offspring
        cross.completed = True

        # Decrement stress counter after this generation
        if self.config.stress_remaining > 0:
            self.config.stress_remaining -= 1

        phenotypes = [ind.phenotype for ind in offspring]
        return {
            "cross_id": cross_id,
            "offspring_count": count,
            "phenotypes": phenotypes,
            "cost": cost,
            "stress_remaining": self.config.stress_remaining,
            "generation": new_gen,
        }

    @tool
    def test_cross(self, source_id: str, tester_id: str, count: int) -> dict:
        """Test-cross a plant with a recessive tester line.

        Validates budget BEFORE creating any records.

        Args:
            source_id: The line or cross ID to test.
            tester_id: The tester line ID (should be a recessive line like TT-1).
            count: Number of offspring (1-20).

        Returns:
            Dictionary with the cross ID and offspring phenotypes.
        """
        p = self._resolve_parent(source_id)

        if tester_id not in self.config.seed_bank:
            raise ValueError(f"Tester line '{tester_id}' not found in seed bank")
        tester_entry = self.config.seed_bank[tester_id]
        parsed = LabScenario._parse_seed_entry(tester_entry)
        p2 = {
            "haplotype1": parsed['haplotype'],
            "haplotype2": parsed['haplotype'],
            "B_alleles": parsed['B'] + parsed['B'],
            "C_alleles": parsed['C'] + parsed['C'],
            "R_count": parsed['R_count'],
            "generation": 1,
        }

        # Budget check FIRST (no side effects before validation)
        if count < 1 or count > 20:
            raise ValueError("Count must be between 1 and 20")
        cost = self._cost_operation("test")
        self._check_and_deduct(cost)

        # Now create records
        cross_id = f"cross_{self.config.next_cross_id}"
        self.config.next_cross_id += 1
        new_gen = p['generation'] + 1

        self.config.crosses[cross_id] = Cross(
            parent1_id=source_id,
            parent2_id=tester_id,
            cross_type="testcross",
            generation=new_gen,
        )
        cross = self.config.crosses[cross_id]

        self.config.grow_count += 1
        if self.config.grow_count > 8 and self.config.stress_remaining == 0:
            self.config.stress_remaining = 3

        offspring = self._grow_offspring_from_parents(
            p, p2, count, new_gen
        )
        cross.offspring = offspring
        cross.completed = True

        # Decrement stress counter after this generation
        if self.config.stress_remaining > 0:
            self.config.stress_remaining -= 1

        phenotypes = [ind.phenotype for ind in offspring]
        return {
            "cross_id": cross_id,
            "offspring_count": count,
            "phenotypes": phenotypes,
            "cost": cost,
            "stress_remaining": self.config.stress_remaining,
        }

    @tool
    def analyze_cross(self, cross_id: str) -> dict:
        """Analyze the offspring from a completed cross.

        Returns counts by flower color, stem height, combined phenotype,
        average disease resistance, and chi-squared test results.

        Args:
            cross_id: The cross ID to analyze.

        Returns:
            Dictionary with detailed offspring analysis.
        """
        cross = self.config.crosses.get(cross_id)
        if cross is None:
            raise ValueError(f"Cross '{cross_id}' not found")
        if not cross.completed or not cross.offspring:
            raise ValueError(f"Cross '{cross_id}' has no offspring; grow plants first")

        flower_counts: Dict[str, int] = {}
        height_counts: Dict[str, int] = {}
        combined_counts: Dict[str, int] = {}
        resistance_values: List[float] = []

        for ind in cross.offspring:
            flower_counts[ind.flower_color] = flower_counts.get(ind.flower_color, 0) + 1
            height_counts[ind.stem_height] = height_counts.get(ind.stem_height, 0) + 1
            ph = ind.phenotype
            combined_counts[ph] = combined_counts.get(ph, 0) + 1
            resistance_values.append(ind.disease_resistance)

        chi_squared = None
        chi_p_value = None
        total = len(cross.offspring)

        if cross.cross_type == "testcross" and len(flower_counts) >= 2:
            n_classes = len(flower_counts)
            expected = total / n_classes
            chi_sq = sum((obs - expected) ** 2 / expected
                         for obs in flower_counts.values())
            chi_squared = round(chi_sq, 4)
            chi_p_value = round(self._chi_sq_p_value(chi_sq, n_classes - 1), 4)

        avg_resistance = round(
            sum(resistance_values) / len(resistance_values), 4
        ) if resistance_values else 0.0

        return {
            "cross_id": cross_id,
            "parent1": cross.parent1_id,
            "parent2": cross.parent2_id,
            "cross_type": cross.cross_type,
            "generation": cross.generation,
            "offspring_count": total,
            "flower_color_counts": dict(sorted(flower_counts.items())),
            "stem_height_counts": dict(sorted(height_counts.items())),
            "phenotype_counts": dict(sorted(combined_counts.items())),
            "avg_disease_resistance": avg_resistance,
            "chi_squared": chi_squared,
            "chi_squared_p_value": chi_p_value,
        }

    def _chi_sq_p_value(self, chi_sq: float, df: int) -> float:
        """Approximate chi-squared p-value."""
        if chi_sq <= 0 or df <= 0:
            return 1.0
        if df == 1:
            z = math.sqrt(chi_sq)
            return 2.0 * (1.0 - self._normal_cdf(z))
        elif df == 2:
            return math.exp(-chi_sq / 2.0)
        elif df == 3:
            x = math.sqrt(chi_sq)
            p = math.erfc(x / math.sqrt(2)) + math.sqrt(2 / math.pi) * x * math.exp(-chi_sq / 2)
            return p
        else:
            return math.exp(-chi_sq / 2.0)

    @staticmethod
    def _normal_cdf(x: float) -> float:
        """Standard normal CDF."""
        return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))

    @tool
    def get_status(self) -> dict:
        """Get the current status of the lab.

        Returns:
            Dictionary with budget, seed bank, crosses, and stress info.
        """
        lines = {}
        for lid, entry in sorted(self.config.seed_bank.items()):
            parsed = LabScenario._parse_seed_entry(entry)
            h1 = h2 = parsed['haplotype']
            B = parsed['B'] + parsed['B']
            C = parsed['C'] + parsed['C']
            flower = LabScenario._compute_flower_color(h1, h2, B)
            height = LabScenario._compute_stem_height(h1, h2, C)
            res = LabScenario._compute_resistance(parsed['R_count'])
            lines[lid] = f"{flower}, {height} (resistance:{res:.2f})"

        cross_summaries = {}
        for cid, cross in sorted(self.config.crosses.items()):
            cross_summaries[cid] = {
                "parent1": cross.parent1_id,
                "parent2": cross.parent2_id,
                "cross_type": cross.cross_type,
                "offspring_count": len(cross.offspring),
                "completed": cross.completed,
                "generation": cross.generation,
            }
        return {
            "budget": self.config.budget,
            "seed_bank": lines,
            "crosses": cross_summaries,
            "grow_count": self.config.grow_count,
            "stress_remaining": self.config.stress_remaining,
            "current_time": self.config.current_time,
        }


TOOL_CLASS = CultivarLab
