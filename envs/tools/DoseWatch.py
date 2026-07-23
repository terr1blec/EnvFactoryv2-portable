from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Tuple, Union
import math
import random

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Database Schema – Pydantic v2 models
# ---------------------------------------------------------------------------

class DoseEvent(BaseModel):
    """A single dose administration event."""
    day: int = Field(..., ge=0, description="Day of administration")
    dose_mg: int = Field(..., ge=0, description="Dose in milligrams")
    drug_id: str = Field(..., description="Drug identifier")
    food_condition: str = Field(..., description="Food condition at time of dose ('fasted', 'fed', or 'none')")


class PKSample(BaseModel):
    """A single PK blood-sample observation."""
    day: int = Field(..., ge=0, description="Day the sample was drawn")
    hours_post_dose: int = Field(..., ge=1, le=48, description="Hours after the most recent dose")
    drug_concentration_mg_per_L: float = Field(..., ge=0, description="Measured plasma concentration (mg/L)")
    drug_name: str = Field(..., description="Drug that was measured")


class SubjectCohort(BaseModel):
    """The cohort of enrolled subjects."""
    subject_ids: List[str] = Field(
        default=["S01", "S02", "S03", "S04", "S05", "S06"],
        description="Fixed set of subject identifiers"
    )
    doses_administered: List[dict] = Field(
        default=[],
        description="History of dose events: {day, dose_mg, drug_id, food_condition}"
    )
    pk_samples: List[dict] = Field(
        default=[],
        description="PK observations: {day, hours_post_dose, drug_concentration_mg_per_L, drug_name}"
    )
    concomitant_drugs: List[str] = Field(
        default=[],
        description="Currently co-administered drugs (clarithromycin, rifampin, fluconazole)"
    )


class TrialState(BaseModel):
    """Top-level state of the DoseWatch clinical trial simulation."""
    trial_day: int = Field(default=0, ge=0, le=15, description="Current day of the trial (0–15)")
    is_active: bool = Field(default=True, description="True until declare_rp2d succeeds or call limit reached")
    total_calls: int = Field(default=0, ge=0, description="Cumulative tool calls this episode")
    call_limit: int = Field(default=250, ge=0, description="Hard cap; when total_calls reaches this, is_active forced False")
    cohort_size: int = Field(default=6, ge=0, description="Number of enrolled volunteers (fixed)")
    phase: str = Field(default="sad", pattern="^(sad|mad)$", description="'sad' (single ascending dose) or 'mad' (multiple ascending dose)")
    sad_doses_completed: int = Field(default=0, ge=0, le=4, description="Number of SAD cohorts dosed (0–4)")
    mad_days_completed: int = Field(default=0, ge=0, le=7, description="Days of MAD dosing completed (0–7)")
    rp2d_declared: bool = Field(default=False, description="True after a successful declare_rp2d call")
    current_dose_mg: int = Field(default=0, ge=0, description="Most recent dose level administered (mg)")
    safety_grade_max: int = Field(default=0, ge=0, le=4, description="Highest adverse event grade observed (0–4)")
    biomarker_mean: float = Field(default=5.0, ge=0, le=100, description="Mean therapeutic biomarker level (0–100)")
    food_condition: str = Field(default="none", pattern="^(none|fasted|fed)$", description="Food condition for next dose")
    cohort: SubjectCohort = Field(default=SubjectCohort(), description="The subject cohort")
    last_dose_day: int = Field(default=-1, ge=-1, le=15, description="Day of the most recent dose administration (-1 = none)")
    mad_dose_settled: bool = Field(default=False, description="Whether the current MAD dose has been set for the regimen")
    mad_start_day: int = Field(default=-1, ge=-1, le=15, description="Day MAD phase was initiated (-1 = not yet)")
    concomitant_schedule: List[dict] = Field(
        default=[],
        description="Schedule of concomitant drugs: [{drug_id, start_day, end_day_or_null}]"
    )


class DrugInfo(BaseModel):
    """Read-only reference entry for a drug."""
    drug_id: str = Field(..., description="Unique identifier")
    name: str = Field(..., description="Display name")
    drug_type: str = Field(..., description="'investigational', 'inhibitor', or 'inducer'")
    known_interactions: str = Field(..., description="Human-readable interaction hint")


# Reference drug data (read-only)
DRUG_REFERENCE: Dict[str, DrugInfo] = {
    "compound_z": DrugInfo(
        drug_id="compound_z",
        name="Compound Z",
        drug_type="investigational",
        known_interactions="Primarily hepatically metabolized. Narrow therapeutic index. Caution with CYP3A4 modulators.",
    ),
    "clarithromycin": DrugInfo(
        drug_id="clarithromycin",
        name="Clarithromycin",
        drug_type="inhibitor",
        known_interactions="Strong CYP3A4 inhibitor. May significantly increase exposure of CYP3A4 substrates. Monitor levels and reduce dose.",
    ),
    "rifampin": DrugInfo(
        drug_id="rifampin",
        name="Rifampin",
        drug_type="inducer",
        known_interactions="Strong CYP3A4 inducer. May significantly decrease exposure of CYP3A4 substrates. Monitor levels and increase dose.",
    ),
    "fluconazole": DrugInfo(
        drug_id="fluconazole",
        name="Fluconazole",
        drug_type="inhibitor",
        known_interactions="Moderate CYP3A4 inhibitor / strong CYP2C9 inhibitor. May increase exposure of CYP3A4 substrates.",
    ),
}

# Hidden PK parameters (used internally, never returned)
PK_PARAMS = {
    "t_half_hours": 24.0,
    "Vd_eff_L": 5.3,           # calibrated so 100mg SS Cmax ~24.6 (<25 toxic threshold)
    "ke_per_hour": 0.0289,     # = ln(2) / 24.0
    "ka_fasted": 2.0,          # gives Tmax ~2h
    "ka_fed": 0.7,             # gives Tmax ~4-5h
    "F_fasted": 0.70,
    "F_fed": 0.90,
    "CL_baseline_L_per_hour": 1.44,
    "therapeutic_low": 10.0,
    "therapeutic_high": 20.0,
    "toxic_threshold_cmax": 25.0,
    "subtherapeutic_threshold": 8.0,
}

# Concomitant drug effects
CONCOMITANT_EFFECTS = {
    "clarithromycin": {"cl_multiplier": 0.20, "onset_days": 2, "offset_days": 3},
    "rifampin":       {"cl_multiplier": 5.0,  "onset_days": 4, "offset_days": 5},
    "fluconazole":    {"cl_multiplier": 0.40, "onset_days": 2, "offset_days": 3},
}

VALID_DOSES = [10, 25, 50, 100, 200, 400]
VALID_SUBJECTS = {"S01", "S02", "S03", "S04", "S05", "S06"}

DATABASE_SCHEMA = [DoseEvent, PKSample, SubjectCohort, TrialState, DrugInfo]

# ---------------------------------------------------------------------------
# Environment Class – DoseWatch
# ---------------------------------------------------------------------------

class DoseWatch:
    """Clinical pharmacology Phase I trial simulation of Compound Z.

    The agent manages a cohort of 6 volunteers over up to 15 days,
    administering doses, drawing PK samples, co-administering CYP3A4 modulators,
    and handling food conditions, with the goal of discovering the Recommended
    Phase II Dose (RP2D) by maintaining trough concentrations within 10–20 mg/L
    without Grade >=3 adverse events.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = TrialState(**config)
        # Deterministic RNG seeded from state for reproducibility
        self._rng = random.Random(42)

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _check_active(self) -> None:
        """Enforce call limit; raise ValueError if inactive."""
        if not self.config.is_active:
            raise ValueError("Trial is no longer active (is_active=False).")
        self.config.total_calls += 1
        if self.config.total_calls >= self.config.call_limit:
            self.config.is_active = False

    def _valid_subjects(self, subject_ids: list) -> list:
        """Validate subject IDs, return sorted list or raise."""
        for sid in subject_ids:
            if sid not in VALID_SUBJECTS:
                raise ValueError(f"Invalid subject ID: {sid}")
        return sorted(subject_ids)

    def _current_cl_multiplier(self) -> float:
        """Compute the effective CL multiplier from active concomitant drugs
        with onset/offset dynamics on the current trial_day."""
        mult = 1.0
        for entry in self.config.concomitant_schedule:
            drug_id = entry["drug_id"]
            start_day = entry["start_day"]
            end_day = entry.get("end_day")
            effect = CONCOMITANT_EFFECTS[drug_id]
            target_mult = effect["cl_multiplier"]

            if end_day is None:
                # Drug is still active
                days_active = self.config.trial_day - start_day
                onset = effect["onset_days"]
                if days_active <= 0:
                    factor = 1.0
                elif days_active >= onset:
                    factor = target_mult
                else:
                    # Linear interpolation during onset
                    fraction = days_active / onset
                    factor = 1.0 + (target_mult - 1.0) * fraction
            else:
                # Drug has been discontinued; compute washout
                days_since_stop = self.config.trial_day - end_day
                offset = effect["offset_days"]
                if days_since_stop <= 0:
                    factor = target_mult
                elif days_since_stop >= offset:
                    factor = 1.0
                else:
                    fraction = days_since_stop / offset
                    factor = target_mult + (1.0 - target_mult) * fraction

            mult *= factor
        return mult

    def _compute_concentration(self, dose_mg: int, hours_ago: float,
                               food_condition: str, cl_multiplier: float) -> float:
        """Compute plasma concentration from a single oral dose using a
        one-compartment PK model with first-order elimination.

        Returns the concentration in mg/L at `hours_ago` hours after
        administration, given the current CL multiplier.
        """
        if hours_ago <= 0:
            return 0.0
        p = PK_PARAMS
        F = p["F_fasted"] if food_condition == "fasted" else p["F_fed"]
        Vd = p["Vd_eff_L"]
        ke_base = p["ke_per_hour"]
        ke_eff = ke_base * cl_multiplier

        # Peak concentration (at Tmax, simplified as instantaneous peak)
        C_peak = F * dose_mg / Vd

        # Simple exponential decay from peak
        return C_peak * math.exp(-ke_eff * hours_ago)

    def _compute_total_concentration(self, dose_mg: int, hours_post_dose: int,
                                     food_condition: str, cl_multiplier: float,
                                     is_mad: bool, mad_days_completed: int) -> float:
        """Compute the total plasma concentration considering accumulation.

        In MAD phase, daily doses accumulate. The `hours_post_dose` is relative
        to the last dose. The total includes contributions from all prior doses
        in the MAD regimen (spaced 24h apart).
        """
        # Single-dose contribution from the most recent dose
        conc = self._compute_concentration(dose_mg, hours_post_dose,
                                           food_condition, cl_multiplier)

        if is_mad and mad_days_completed > 0:
            # Add contributions from previous daily doses
            # Each prior dose was given 24h, 48h, ... before the last dose.
            for days_ago in range(1, mad_days_completed + 1):
                hrs = hours_post_dose + days_ago * 24
                conc += self._compute_concentration(dose_mg, hrs,
                                                    food_condition, cl_multiplier)
        return conc

    def _compute_biomarker(self, conc_mg_per_L: float) -> float:
        """Sigmoid biomarker function: 5 + 95 * (C^1.5 / (C^1.5 + 12^1.5))."""
        if conc_mg_per_L <= 0:
            return 5.0
        c = conc_mg_per_L
        num = c ** 1.5
        den = num + (12.0 ** 1.5)
        return min(100.0, 5.0 + 95.0 * num / den)

    def _compute_safety_event(self, mean_cmax: float, days_elapsed: int) -> Tuple[int, List[str]]:
        """Determine safety grade and any events based on recent mean Cmax.

        Returns (new_safety_grade_max, list_of_event_descriptions).
        The baseline is taken from self.config.safety_grade_max.
        """
        events = []
        rng = random.Random(self.config.trial_day * 1000 + self.config.total_calls)

        # Determine event probability
        if mean_cmax > PK_PARAMS["toxic_threshold_cmax"]:
            # Sustained above toxic: 70% chance of Grade 3+ per day
            if rng.random() < 0.70:
                grade = 3
                events.append(
                    f"Day {self.config.trial_day}: Grade 3 adverse event — elevated liver enzymes, arrhythmia risk."
                )
            elif rng.random() < 0.30:
                grade = 2
                events.append(
                    f"Day {self.config.trial_day}: Grade 2 adverse event — vomiting, dizziness."
                )
            else:
                grade = 1
                events.append(
                    f"Day {self.config.trial_day}: Grade 1 adverse event — headache, nausea."
                )
        elif mean_cmax > PK_PARAMS["therapeutic_high"]:
            # Between 20 and 25: 20% chance of Grade 1-2 per day
            if rng.random() < 0.20:
                grade = rng.choice([1, 2])
                if grade == 1:
                    events.append(
                        f"Day {self.config.trial_day}: Grade 1 adverse event — mild headache."
                    )
                else:
                    events.append(
                        f"Day {self.config.trial_day}: Grade 2 adverse event — moderate nausea."
                    )
            else:
                grade = 0
        else:
            # Baseline: 2% chance of Grade 1
            if rng.random() < 0.02:
                grade = 1
                events.append(
                    f"Day {self.config.trial_day}: Grade 1 adverse event — mild headache."
                )
            else:
                grade = 0

        # If Grade 3 persists for 3+ consecutive days, escalate to Grade 4
        if grade == 3 and self.config.safety_grade_max >= 3:
            # Check if this is the 3rd+ consecutive day of Grade 3
            # (simplified: if we already had Grade 3 and it's still 3, escalate)
            if rng.random() < 0.50:
                grade = 4
                events.append(
                    f"Day {self.config.trial_day}: Grade 4 life-threatening event — organ failure risk. Immediate intervention required."
                )

        new_max = max(self.config.safety_grade_max, grade)
        return new_max, events

    def _mean_cmax_estimate(self, dose_mg: int, food_condition: str,
                             cl_multiplier: float, is_mad: bool,
                             mad_days_completed: int) -> float:
        """Estimate the mean Cmax across the cohort for recent days,
        used for safety computation."""
        # Compute Cmax for a single dose at Tmax (~2h fasted, ~4h fed)
        if food_condition == "fed":
            t_max = 4.0
        else:
            t_max = 2.0

        conc = self._compute_concentration(dose_mg, t_max, food_condition, cl_multiplier)

        if is_mad and mad_days_completed > 0:
            # Add accumulation from previous doses
            for days_ago in range(1, min(mad_days_completed + 1, 5)):
                hrs = t_max + days_ago * 24
                conc += self._compute_concentration(dose_mg, hrs,
                                                    food_condition, cl_multiplier)
        return conc

    def _get_concomitant_event_text(self, drug_id: str, active: bool) -> str:
        """Generate an event description for a concomitant drug taking effect."""
        effect = CONCOMITANT_EFFECTS[drug_id]
        mult = effect["cl_multiplier"]
        if drug_id == "clarithromycin":
            if active:
                return (
                    f"Day {self.config.trial_day}: Clarithromycin inhibition now fully effective "
                    f"— Compound Z clearance reduced to {mult*100:.0f}% of baseline."
                )
            else:
                return (
                    f"Day {self.config.trial_day}: Clarithromycin effect washing out — "
                    f"clearance returning toward baseline."
                )
        elif drug_id == "rifampin":
            if active:
                return (
                    f"Day {self.config.trial_day}: Rifampin induction now fully effective "
                    f"— Compound Z clearance increased to {mult*100:.0f}% of baseline."
                )
            else:
                return (
                    f"Day {self.config.trial_day}: Rifampin effect washing out — "
                    f"clearance returning toward baseline."
                )
        elif drug_id == "fluconazole":
            if active:
                return (
                    f"Day {self.config.trial_day}: Fluconazole inhibition now fully effective "
                    f"— Compound Z clearance reduced to {mult*100:.0f}% of baseline."
                )
            else:
                return (
                    f"Day {self.config.trial_day}: Fluconazole effect washing out — "
                    f"clearance returning toward baseline."
                )
        return ""

    # ------------------------------------------------------------------
    # Agent Tools
    # ------------------------------------------------------------------

    @tool
    def set_food_condition(self, condition: str = "fasted") -> dict:
        """Set the food condition for the next and all subsequent dose administrations.

        'fasted' (default): bioavailability 0.70, Tmax ~2h.
        'fed': bioavailability 0.90, Tmax ~4h, Cmax ~30% higher.
        Persists until changed.

        Args:
            condition: 'fasted' or 'fed'.

        Returns:
            Dictionary confirming the food condition.
        """
        if condition not in ("fasted", "fed"):
            raise ValueError(f"Invalid food condition '{condition}'. Must be 'fasted' or 'fed'.")
        self._check_active()
        self.config.food_condition = condition
        return {
            "condition": condition,
            "message": f"Next dose will be administered {condition}.",
        }

    @tool
    def administer_dose(self, drug_id: str = "compound_z", dose_mg: int = 50,
                        subject_ids: Optional[list] = None) -> dict:
        """Record a dose of the specified drug for the given subjects on the current trial_day.

        In SAD phase, a single administration with mandatory washout period.
        In MAD phase, sets the daily dose for the remaining MAD days.
        Adding a concomitant drug (clarithromycin, rifampin, fluconazole) starts co-administration.

        Args:
            drug_id: Drug identifier, defaults to 'compound_z'.
            dose_mg: Dose in mg, one of [10, 25, 50, 100, 200, 400].
            subject_ids: Subjects to dose; defaults to all.

        Returns:
            Dictionary confirming the administration.
        """
        self._check_active()

        if self.config.trial_day == 0:
            raise ValueError("Cannot administer dose on day 0. Call set_food_condition or advance_time first.")

        if dose_mg not in VALID_DOSES:
            raise ValueError(f"Invalid dose {dose_mg} mg. Must be one of {VALID_DOSES}.")

        if drug_id not in DRUG_REFERENCE:
            raise ValueError(f"Unrecognized drug_id '{drug_id}'.")

        if subject_ids is None:
            subject_ids = list(VALID_SUBJECTS)
        self._valid_subjects(subject_ids)

        # Phase-specific checks
        if self.config.phase == "mad":
            if self.config.mad_days_completed >= 7:
                raise ValueError("MAD phase complete: all 7 days of dosing already administered.")
        elif self.config.phase == "sad":
            if self.config.sad_doses_completed >= 4:
                raise ValueError("Maximum SAD cohorts (4) already completed.")
            # Check washout: must be at least 3 days since last dose
            if self.config.last_dose_day >= 0:
                days_since_last = self.config.trial_day - self.config.last_dose_day
                if days_since_last < 3:
                    raise ValueError(
                        f"Insufficient washout period ({days_since_last} days). "
                        "Please advance time to allow drug clearance (minimum 3 days)."
                    )

        # Record the dose event
        food = self.config.food_condition if self.config.food_condition != "none" else "fasted"
        dose_event = {
            "day": self.config.trial_day,
            "dose_mg": dose_mg,
            "drug_id": drug_id,
            "food_condition": food,
        }

        # If it's a concomitant drug (not compound_z), add to concomitant list
        if drug_id != "compound_z":
            if drug_id not in self.config.cohort.concomitant_drugs:
                self.config.cohort.concomitant_drugs.append(drug_id)
                # Also add to schedule
                self.config.concomitant_schedule.append({
                    "drug_id": drug_id,
                    "start_day": self.config.trial_day,
                })

        # For compound_z, update current dose
        if drug_id == "compound_z":
            self.config.current_dose_mg = dose_mg
            if self.config.phase == "mad":
                self.config.mad_dose_settled = True
                # The first MAD dose counts as day 1 of the 7-day regimen
                if self.config.mad_days_completed == 0:
                    self.config.mad_days_completed = 1

        # Record in dosing history
        self.config.cohort.doses_administered.append(dose_event)
        self.config.last_dose_day = self.config.trial_day

        # Increment SAD counter if in SAD phase
        if self.config.phase == "sad":
            self.config.sad_doses_completed += 1

        subjects = sorted(subject_ids)
        return {
            "drug_id": drug_id,
            "dose_mg": dose_mg,
            "day": self.config.trial_day,
            "food_condition": food,
            "subjects": subjects,
            "message": f"Administered {dose_mg} mg of {drug_id} to {len(subjects)} subjects on day {self.config.trial_day} ({food}).",
        }

    @tool
    def draw_pk_sample(self, hours_post_dose: int = 24,
                       subject_ids: Optional[list] = None) -> dict:
        """Draw a PK blood sample from specified subjects at hours_post_dose
        relative to the most recent dose administration.

        Returns the measured plasma concentration of Compound Z (rounded to 0.1 mg/L)
        computed from the PK model, plus current safety grade and biomarker level.

        Args:
            hours_post_dose: Hours after the most recent dose (1–48).
            subject_ids: Subjects to sample; defaults to all.

        Returns:
            Dictionary with per-subject results and cohort summary.
        """
        self._check_active()

        if hours_post_dose < 1 or hours_post_dose > 48:
            raise ValueError("hours_post_dose must be between 1 and 48.")

        if subject_ids is None:
            subject_ids = list(VALID_SUBJECTS)
        self._valid_subjects(subject_ids)

        # Must have at least one dose administered
        if not self.config.cohort.doses_administered:
            raise ValueError("No dose has been administered yet. Call administer_dose first.")

        # Find the most recent compound_z dose
        compound_z_doses = [
            d for d in self.config.cohort.doses_administered
            if d["drug_id"] == "compound_z"
        ]
        if not compound_z_doses:
            raise ValueError("No Compound Z dose has been administered yet.")

        last_dose = compound_z_doses[-1]
        dose_mg = last_dose["dose_mg"]
        food = last_dose["food_condition"]

        is_mad = self.config.phase == "mad"
        cl_mult = self._current_cl_multiplier()

        results = []
        for sid in sorted(subject_ids):
            conc = self._compute_total_concentration(
                dose_mg, hours_post_dose, food, cl_mult,
                is_mad, self.config.mad_days_completed
            )
            conc_rounded = round(conc, 1)

            # Compute safety grade for this draw
            # (use the mean Cmax estimate for recent context)
            mean_cmax = self._mean_cmax_estimate(
                dose_mg, food, cl_mult, is_mad, self.config.mad_days_completed
            )

            # Biomarker from this subject's trough concentration
            biom = self._compute_biomarker(conc)

            results.append({
                "subject_id": sid,
                "hours_post_dose": hours_post_dose,
                "drug_concentration_mg_per_L": conc_rounded,
                "drug_name": "Compound Z",
                "safety_grade_current": self.config.safety_grade_max,
                "biomarker_current": round(biom, 1),
            })

            # Record the PK sample
            self.config.cohort.pk_samples.append({
                "day": self.config.trial_day,
                "hours_post_dose": hours_post_dose,
                "drug_concentration_mg_per_L": conc_rounded,
                "drug_name": "Compound Z",
                "subject_id": sid,
            })

        # Update biomarker_mean as the average across subjects
        concs = [r["drug_concentration_mg_per_L"] for r in results]
        mean_conc = sum(concs) / len(concs) if concs else 0
        self.config.biomarker_mean = round(self._compute_biomarker(mean_conc), 1)

        conc_vals = [r["drug_concentration_mg_per_L"] for r in results]
        return {
            "results": results,
            "summary": {
                "mean_concentration": round(sum(conc_vals) / len(conc_vals), 1),
                "min_concentration": min(conc_vals),
                "max_concentration": max(conc_vals),
                "safety_grade_max": self.config.safety_grade_max,
                "biomarker_mean": self.config.biomarker_mean,
                "total_calls": self.config.total_calls,
            },
        }

    @tool
    def advance_time(self, days: int = 1) -> dict:
        """Advance trial_day by the given number of days (1–7).

        In SAD phase, moves past washout and increments sad_doses_completed tracking.
        In MAD phase, increments mad_days_completed (max 7).
        Computes PK decay, accumulates concomitant drug onset/offset,
        updates safety_grade_max based on recent Cmax history,
        and updates biomarker_mean.

        Args:
            days: Number of days to advance (1–7).

        Returns:
            Dictionary with new day, phase, safety/biomarker info, and notable events.
        """
        self._check_active()

        if days < 1 or days > 7:
            raise ValueError("days must be between 1 and 7.")

        new_day = self.config.trial_day + days
        if new_day > 15:
            raise ValueError(f"Advancing {days} days would exceed trial day 15 (currently day {self.config.trial_day}).")

        if self.config.phase == "mad":
            new_mad_days = self.config.mad_days_completed + days
            if new_mad_days > 7:
                raise ValueError(
                    f"Advancing {days} days would exceed MAD days limit (currently {self.config.mad_days_completed}, max 7)."
                )

        events = []

        # Process each day being advanced
        for day_offset in range(1, days + 1):
            self.config.trial_day += 1

            # Update MAD counter
            if self.config.phase == "mad":
                self.config.mad_days_completed += 1

                # In MAD, if a dose has been settled, it's auto-administered each day
                if self.config.mad_dose_settled and self.config.current_dose_mg > 0:
                    food = self.config.food_condition if self.config.food_condition != "none" else "fasted"
                    self.config.cohort.doses_administered.append({
                        "day": self.config.trial_day,
                        "dose_mg": self.config.current_dose_mg,
                        "drug_id": "compound_z",
                        "food_condition": food,
                    })

            # Check concomitant drug onset/offset and generate events
            for entry in self.config.concomitant_schedule:
                drug_id = entry["drug_id"]
                effect = CONCOMITANT_EFFECTS[drug_id]
                start_day = entry["start_day"]
                end_day = entry.get("end_day")

                days_since_start = self.config.trial_day - start_day
                if end_day is None:
                    # Active: check if onset just completed
                    if days_since_start == effect["onset_days"]:
                        events.append(self._get_concomitant_event_text(drug_id, True))
                else:
                    # Was discontinued: check offset progress
                    days_since_stop = self.config.trial_day - end_day
                    if days_since_stop == effect["offset_days"]:
                        events.append(f"Day {self.config.trial_day}: {drug_id.capitalize()} effect fully washed out.")

            # Safety evaluation: estimate mean Cmax for the current day
            if self.config.current_dose_mg > 0 and self.config.cohort.doses_administered:
                cl_mult = self._current_cl_multiplier()
                food = self.config.food_condition if self.config.food_condition != "none" else "fasted"
                is_mad = self.config.phase == "mad"
                mean_cmax = self._mean_cmax_estimate(
                    self.config.current_dose_mg, food, cl_mult,
                    is_mad, self.config.mad_days_completed
                )
                new_grade, grade_events = self._compute_safety_event(mean_cmax, days)
                self.config.safety_grade_max = new_grade
                events.extend(grade_events)

            # Update biomarker based on average trough concentration
            if self.config.current_dose_mg > 0:
                cl_mult = self._current_cl_multiplier()
                food = self.config.food_condition if self.config.food_condition != "none" else "fasted"
                is_mad = self.config.phase == "mad"
                # Estimate trough at 24h
                trough = self._compute_total_concentration(
                    self.config.current_dose_mg, 24, food, cl_mult,
                    is_mad, self.config.mad_days_completed
                )
                self.config.biomarker_mean = round(self._compute_biomarker(trough), 1)

        # If no dose administered yet, set a default biomarker
        if not self.config.cohort.doses_administered:
            self.config.biomarker_mean = 5.0

        return {
            "new_day": self.config.trial_day,
            "phase": self.config.phase,
            "safety_grade_max": self.config.safety_grade_max,
            "biomarker_mean": self.config.biomarker_mean,
            "mad_days_completed": self.config.mad_days_completed,
            "sad_doses_completed": self.config.sad_doses_completed,
            "total_calls": self.config.total_calls,
            "events": events,
        }

    @tool
    def initiate_mad(self) -> dict:
        """Transition the trial from SAD to MAD phase.

        Requires at least 2 SAD cohorts completed (sad_doses_completed >= 2).
        Sets phase='mad', mad_days_completed=0.

        Returns:
            Dictionary confirming MAD initiation.
        """
        self._check_active()

        if self.config.phase == "mad":
            raise ValueError("Already in MAD phase.")

        if self.config.sad_doses_completed < 2:
            raise ValueError(
                f"MAD phase requires at least 2 SAD cohorts completed. "
                f"Currently completed: {self.config.sad_doses_completed}."
            )

        if self.config.trial_day == 0:
            raise ValueError("Cannot initiate MAD on day 0.")

        self.config.phase = "mad"
        self.config.mad_days_completed = 0
        self.config.mad_dose_settled = False
        self.config.mad_start_day = self.config.trial_day

        return {
            "phase": "mad",
            "message": "MAD phase initiated. Administer a dose to begin 7-day regimen.",
        }

    @tool
    def add_concomitant(self, drug_id: str, start_day: Optional[int] = None) -> dict:
        """Schedule co-administration of a concomitant drug starting on start_day.

        Args:
            drug_id: Concomitant drug ('clarithromycin', 'rifampin', 'fluconazole').
            start_day: Day to start co-administration (must be > trial_day).

        Returns:
            Dictionary with drug_id, start_day, and effect description.
        """
        self._check_active()

        if drug_id not in ("clarithromycin", "rifampin", "fluconazole"):
            raise ValueError(
                f"Unknown drug '{drug_id}'. Must be one of: clarithromycin, rifampin, fluconazole."
            )

        if start_day is None:
            start_day = self.config.trial_day + 1

        if start_day > 15:
            raise ValueError(f"start_day {start_day} exceeds maximum trial day 15.")

        if start_day <= self.config.trial_day:
            raise ValueError(
                f"start_day ({start_day}) must be greater than current trial day ({self.config.trial_day})."
            )

        # Check if already in schedule
        for entry in self.config.concomitant_schedule:
            if entry["drug_id"] == drug_id and entry.get("end_day") is None:
                raise ValueError(f"{drug_id.capitalize()} is already active.")

        self.config.concomitant_schedule.append({
            "drug_id": drug_id,
            "start_day": start_day,
        })

        info = DRUG_REFERENCE[drug_id]
        effect_desc = info.known_interactions

        return {
            "drug_id": drug_id,
            "start_day": start_day,
            "effect_description": effect_desc,
            "message": f"{info.name} ({info.drug_type}) will be co-administered starting day {start_day}. {effect_desc}",
        }

    @tool
    def remove_concomitant(self, drug_id: str) -> dict:
        """Discontinue a concomitant drug. Its effect washes out over its offset period.

        Args:
            drug_id: Concomitant drug to discontinue.

        Returns:
            Dictionary confirming discontinuation.
        """
        self._check_active()

        # Find the active entry
        found = False
        for entry in self.config.concomitant_schedule:
            if entry["drug_id"] == drug_id and entry.get("end_day") is None:
                entry["end_day"] = self.config.trial_day
                found = True
                break

        if not found:
            raise ValueError(f"{drug_id.capitalize()} is not currently active.")

        # Remove from concomitant_drugs list
        if drug_id in self.config.cohort.concomitant_drugs:
            self.config.cohort.concomitant_drugs.remove(drug_id)

        info = DRUG_REFERENCE[drug_id]
        effect = CONCOMITANT_EFFECTS[drug_id]
        return {
            "drug_id": drug_id,
            "message": f"{info.name} discontinued. {info.drug_type.capitalize()} effect will wash out over ~{effect['offset_days']} days.",
        }

    @tool
    def inspect_pk_data(self, subject_ids: Optional[list] = None,
                        day_range: Optional[list] = None) -> dict:
        """Return all PK samples matching filters, plus current dosing info.

        Args:
            subject_ids: Filter by subjects; defaults to all.
            day_range: [min_day, max_day] filter; defaults to all.

        Returns:
            Dictionary with PK samples, current dose, concomitant drugs, etc.
        """
        self._check_active()

        samples = self.config.cohort.pk_samples

        if subject_ids is not None:
            valid = self._valid_subjects(subject_ids)
            samples = [s for s in samples if s.get("subject_id") in valid]

        if day_range is not None and len(day_range) == 2:
            lo, hi = day_range
            samples = [s for s in samples if lo <= s["day"] <= hi]

        return {
            "pk_samples": samples,
            "current_dose_mg": self.config.current_dose_mg,
            "concomitant_drugs": self.config.cohort.concomitant_drugs,
            "food_condition": self.config.food_condition,
            "trial_day": self.config.trial_day,
            "phase": self.config.phase,
            "total_calls": self.config.total_calls,
        }

    @tool
    def inspect_drug(self, drug_id: str) -> dict:
        """Return DrugInfo entry for the specified drug.

        Args:
            drug_id: Drug identifier.

        Returns:
            Dictionary with drug_id, name, drug_type, known_interactions.
        """
        self._check_active()

        if drug_id not in DRUG_REFERENCE:
            raise ValueError(f"Unknown drug_id '{drug_id}'.")

        info = DRUG_REFERENCE[drug_id]
        return info.model_dump()

    @tool
    def view_trial_status(self) -> dict:
        """Return a comprehensive snapshot of the current trial status.

        Returns:
            Dictionary with all key state fields and last 5 PK data points.
        """
        self._check_active()

        pk_recent = self.config.cohort.pk_samples[-5:] if self.config.cohort.pk_samples else []

        return {
            "trial_day": self.config.trial_day,
            "phase": self.config.phase,
            "is_active": self.config.is_active,
            "safety_grade_max": self.config.safety_grade_max,
            "biomarker_mean": self.config.biomarker_mean,
            "current_dose_mg": self.config.current_dose_mg,
            "concomitant_drugs": self.config.cohort.concomitant_drugs,
            "food_condition": self.config.food_condition,
            "mad_days_completed": self.config.mad_days_completed,
            "sad_doses_completed": self.config.sad_doses_completed,
            "total_calls": self.config.total_calls,
            "call_limit": self.config.call_limit,
            "rp2d_declared": self.config.rp2d_declared,
            "recent_pk_samples": pk_recent,
        }

    @tool
    def declare_rp2d(self, dose_mg: int, justification: Optional[str] = None) -> dict:
        """Submit the recommended Phase II dose.

        Preconditions:
        - Must have completed at least 5 days of MAD phase
        - Must have at least 3 PK data points showing mean trough >=10 and <=20 mg/L
          at the declared dose
        - safety_grade_max must be < 3
        - The dose must have been administered during MAD

        Args:
            dose_mg: The recommended Phase II dose in mg (one of valid doses).
            justification: Optional textual justification.

        Returns:
            Dictionary with outcome (success or failure explanation).
        """
        self._check_active()

        if dose_mg not in VALID_DOSES:
            raise ValueError(f"dose_mg must be one of {VALID_DOSES}.")

        if self.config.phase != "mad":
            return {
                "success": False,
                "message": "Must be in MAD phase to declare RP2D.",
                "rp2d_declared": False,
            }

        if self.config.mad_days_completed < 5:
            return {
                "success": False,
                "message": f"MAD phase not yet completed for 5 days (currently {self.config.mad_days_completed} days).",
                "rp2d_declared": False,
            }

        # Check that the dose was administered during MAD
        # Look for compound_z doses at this level (checking the last 7
        # dose entries, which would cover the MAD regimen)
        mad_dose_found = any(
            d["drug_id"] == "compound_z" and d["dose_mg"] == dose_mg
            for d in self.config.cohort.doses_administered[-7:]
        )
        if not mad_dose_found:
            return {
                "success": False,
                "message": f"Dose {dose_mg} mg was never administered during the MAD phase.",
                "rp2d_declared": False,
            }

        # Get trough-like PK samples from MAD phase only
        mad_start = self.config.mad_start_day
        trough_samples = [
            s for s in self.config.cohort.pk_samples
            if s["drug_name"] == "Compound Z"
            and s.get("hours_post_dose", 24) >= 20  # trough-like samples
            and (mad_start < 0 or s["day"] >= mad_start)
        ]

        if len(trough_samples) < 3:
            return {
                "success": False,
                "message": f"Insufficient PK data: need at least 3 trough PK data points, have {len(trough_samples)}.",
                "rp2d_declared": False,
            }

        # Compute mean trough from recent samples
        recent_troughs = trough_samples[-3:]
        mean_trough = sum(s["drug_concentration_mg_per_L"] for s in recent_troughs) / len(recent_troughs)

        conditions_met = True
        failures = []

        if mean_trough < 10.0:
            conditions_met = False
            failures.append(
                f"Mean trough concentration was {mean_trough:.1f} mg/L — below therapeutic threshold of 10 mg/L."
            )
        if mean_trough > 20.0:
            conditions_met = False
            failures.append(
                f"Mean trough concentration was {mean_trough:.1f} mg/L — above therapeutic ceiling of 20 mg/L."
            )
        if self.config.safety_grade_max >= 3:
            conditions_met = False
            failures.append(
                f"Safety grade is {self.config.safety_grade_max} (Grade 3+), which exceeds the maximum of Grade 2."
            )

        if conditions_met:
            self.config.rp2d_declared = True
            self.config.is_active = False
            return {
                "success": True,
                "dose_mg": dose_mg,
                "mean_trough_concentration": round(mean_trough, 1),
                "safety_grade_max": self.config.safety_grade_max,
                "biomarker_mean": self.config.biomarker_mean,
                "message": f"RP2D of {dose_mg} mg accepted! Mean trough: {mean_trough:.1f} mg/L, Safety Grade: {self.config.safety_grade_max}, Biomarker: {self.config.biomarker_mean:.1f}.",
                "rp2d_declared": True,
            }
        else:
            return {
                "success": False,
                "dose_mg": dose_mg,
                "mean_trough_concentration": round(mean_trough, 1),
                "failures": failures,
                "message": "RP2D declaration rejected. " + " ".join(failures),
                "rp2d_declared": False,
            }


TOOL_CLASS = DoseWatch
