"""
DoseWatch — Clinical Pharmacology Therapeutic Drug Monitoring Simulation.

Phase I trial of Compound Z, a narrow-therapeutic-index investigational drug.
The agent manages a cohort of 6 volunteers, discovering hidden CYP3A4-mediated
drug-drug interactions, steady-state kinetics, food-effect bioavailability,
and delayed safety signals. Goal: identify the Recommended Phase II Dose (RP2D).
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional, Tuple, Union

from pydantic import BaseModel, Field, field_validator, model_validator
from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Internal PK / interaction parameters (hidden from agent)
# ---------------------------------------------------------------------------

PK_PARAMS = {
    "half_life_hours": 24.0,
    "vd_L": 5.0,                   # 5 L → expected trough ~7 mg/L for 100 mg at 24 h
    "ka_per_hour": 2.0,            # fasted absorption rate (Tmax ~2 h)
    "ka_fed_per_hour": 0.8,        # fed absorption rate (delays Tmax to ~4 h)
    "cl_baseline_L_per_hour": 0.144,  # = 0.693 * 5 / 24
    "bioavailability_fasted": 0.70,
    "bioavailability_fed": 0.90,
    "therapeutic_range_low": 10.0,
    "therapeutic_range_high": 20.0,
    "toxic_threshold": 25.0,
    "subtherapeutic_threshold": 8.0,
}

# Concomitant drug effect parameters
CONCOMITANT_PARAMS = {
    "clarithromycin": {
        "cl_multiplier": 0.20,  # 80% reduction in CL → ~5× AUC increase
        "onset_days": 2,
        "offset_days": 3,
        "effect_description": "Strong CYP3A4 inhibitor — reduces Compound Z clearance to 20% of baseline",
    },
    "rifampin": {
        "cl_multiplier": 5.0,  # 400% increase in CL → ~80% AUC decrease
        "onset_days": 4,       # 3-5 days; use midpoint
        "offset_days": 5,
        "effect_description": "Strong CYP3A4 inducer — increases Compound Z clearance to 500% of baseline",
    },
    "fluconazole": {
        "cl_multiplier": 0.40,  # 60% reduction in CL → ~2.5× AUC increase
        "onset_days": 2,
        "offset_days": 3,
        "effect_description": "Moderate CYP3A4 inhibitor — reduces Compound Z clearance to 40% of baseline",
    },
}

# Drug reference data (read-only)
DRUG_INFO = {
    "compound_z": {
        "drug_id": "compound_z",
        "name": "Compound Z",
        "drug_type": "investigational",
        "known_interactions": "Primarily hepatically metabolized. Narrow therapeutic index. Caution with CYP3A4 modulators.",
    },
    "clarithromycin": {
        "drug_id": "clarithromycin",
        "name": "Clarithromycin",
        "drug_type": "inhibitor",
        "known_interactions": "Strong CYP3A4 inhibitor. May significantly increase exposure of CYP3A4 substrates. Monitor levels and reduce dose.",
    },
    "rifampin": {
        "drug_id": "rifampin",
        "name": "Rifampin",
        "drug_type": "inducer",
        "known_interactions": "Strong CYP3A4 inducer. May significantly decrease exposure of CYP3A4 substrates. Monitor levels and increase dose.",
    },
    "fluconazole": {
        "drug_id": "fluconazole",
        "name": "Fluconazole",
        "drug_type": "inhibitor",
        "known_interactions": "Moderate CYP3A4 inhibitor / strong CYP2C9 inhibitor. May increase exposure of CYP3A4 substrates.",
    },
}

VALID_DOSES = [10, 25, 50, 100, 200, 400]
VALID_SUBJECT_IDS = ["S01", "S02", "S03", "S04", "S05", "S06"]
CONCOMITANT_DRUG_IDS = ["clarithromycin", "rifampin", "fluconazole"]
SAD_WASHOUT_DAYS = 3
MAD_DURATION_DAYS = 7
MAX_TRIAL_DAYS = 15
CALL_LIMIT = 250


# ---------------------------------------------------------------------------
# Database schema — Pydantic v2 models
# ---------------------------------------------------------------------------

class DrugInfo(BaseModel):
    """Read-only reference information about a drug available in the trial."""
    drug_id: str = Field(..., description="Unique drug identifier")
    name: str = Field(..., description="Display name")
    drug_type: str = Field(..., pattern=r"^(investigational|inhibitor|inducer)$",
                           description="Drug classification")
    known_interactions: str = Field(..., description="Human-readable interaction hint")


class DoseEvent(BaseModel):
    """A single dose administration event."""
    day: int = Field(..., ge=0, description="Trial day of administration")
    dose_mg: int = Field(..., ge=0, description="Dose in milligrams")
    drug: str = Field(..., description="Drug ID administered")
    food_condition: str = Field(default="none",
                                pattern=r"^(none|fasted|fed)$",
                                description="Food condition at time of dose")


class PkSample(BaseModel):
    """A single PK blood-sample observation."""
    day: int = Field(..., ge=0, description="Trial day of sampling")
    hours_post_dose: int = Field(..., ge=1, le=48,
                                 description="Hours since most recent dose")
    drug_concentration_mg_per_L: float = Field(..., ge=0,
                                               description="Measured plasma concentration")
    drug_name: str = Field(default="Compound Z", description="Drug measured")


class ConcomitantEntry(BaseModel):
    """Schedule entry for a concomitant drug's active period."""
    drug_id: str = Field(..., description="Concomitant drug ID")
    start_day: int = Field(..., ge=0, description="Day co-administration began")
    stop_day: Optional[int] = Field(default=None, ge=0,
                                    description="Day co-administration ended (None if still active)")


class DoseWatchState(BaseModel):
    """Complete state of the DoseWatch clinical trial simulation.

    All fields have defaults so that DoseWatchState() yields a valid starting state.
    """
    # Core trial tracking
    trial_day: int = Field(default=0, ge=0, le=MAX_TRIAL_DAYS,
                           description="Current day of the trial")
    is_active: bool = Field(default=True,
                            description="True while the trial can continue")
    total_calls: int = Field(default=0, ge=0,
                             description="Cumulative tool calls this episode")
    call_limit: int = Field(default=CALL_LIMIT, ge=1,
                            description="Hard cap on total tool calls")

    # Phase tracking
    phase: str = Field(default="sad",
                       pattern=r"^(sad|mad)$",
                       description="'sad' (single ascending dose) or 'mad' (multiple ascending dose)")
    sad_doses_completed: int = Field(default=0, ge=0, le=4,
                                     description="Number of SAD cohorts dosed")
    mad_days_completed: int = Field(default=0, ge=0, le=MAD_DURATION_DAYS,
                                    description="Days of MAD dosing completed")
    rp2d_declared: bool = Field(default=False,
                                description="True after a successful declare_rp2d call")

    # Dosing state
    current_dose_mg: int = Field(default=0, ge=0,
                                 description="Most recent dose of Compound Z administered (mg)")
    food_condition: str = Field(default="none",
                                pattern=r"^(none|fasted|fed)$",
                                description="Food condition for the next dose")
    last_sad_dose_day: int = Field(default=-1,
                                   description="Trial day of the most recent SAD dose")

    # Safety and efficacy
    safety_grade_max: int = Field(default=0, ge=0, le=4,
                                  description="Highest adverse event grade observed")
    biomarker_mean: float = Field(default=0.0, ge=0, le=100,
                                  description="Mean therapeutic biomarker level across cohort")

    # Subject data
    doses_administered: List[DoseEvent] = Field(default_factory=list,
                                                description="History of all dose events")
    pk_samples: List[PkSample] = Field(default_factory=list,
                                       description="History of all PK sample observations")

    # Concomitant drug management
    concomitant_drugs: List[str] = Field(default_factory=list,
                                         description="Currently active concomitant drug IDs")
    concomitant_schedule: List[ConcomitantEntry] = Field(default_factory=list,
                                                         description="Schedule of concomitant drug periods")

    # Internal tracking for PK computation
    mad_dose_set: bool = Field(default=False,
                               description="Whether a MAD dose has been set")
    mad_start_day: int = Field(default=-1,
                               description="Trial day when MAD phase began (for counting MAD regimen doses)")
    consecutive_toxic_days: int = Field(default=0, ge=0,
                                        description="Consecutive days with Cmax above toxic threshold")

    @model_validator(mode="after")
    def _check_call_limit(self) -> "DoseWatchState":
        if self.total_calls >= self.call_limit:
            self.is_active = False
        return self


DATABASE_SCHEMA = [DrugInfo, DoseEvent, PkSample, ConcomitantEntry, DoseWatchState]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class DoseWatch:
    """Clinical pharmacology simulation of a Phase I trial for Compound Z."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = DoseWatchState(**config)

    # ── Internal helpers ──────────────────────────────────────────────

    def _increment_calls(self) -> None:
        self.config.total_calls += 1
        if self.config.total_calls >= self.config.call_limit:
            self.config.is_active = False

    def _check_active(self) -> None:
        if not self.config.is_active:
            raise RuntimeError("Trial is no longer active.")

    def _validate_subjects(self, subject_ids: List[str]) -> None:
        for sid in subject_ids:
            if sid not in VALID_SUBJECT_IDS:
                raise ValueError(f"Invalid subject ID: {sid}. Valid IDs: {VALID_SUBJECT_IDS}")

    def _get_effective_clearance_multiplier(self, day: Optional[int] = None) -> float:
        """Compute the overall clearance multiplier from all concomitant drug effects.

        Args:
            day: The trial day to evaluate (defaults to current trial_day).

        Returns:
            Multiplier applied to baseline clearance. <1 means inhibition (lower CL,
            higher exposure), >1 means induction (higher CL, lower exposure).
        """
        if day is None:
            day = self.config.trial_day
        multiplier = 1.0
        for entry in self.config.concomitant_schedule:
            params = CONCOMITANT_PARAMS.get(entry.drug_id)
            if params is None:
                continue
            if day < entry.start_day:
                continue
            if entry.stop_day is not None and day >= entry.stop_day + params["offset_days"]:
                # Fully washed out — no effect
                continue

            # Determine effective multiplier for this drug at this day
            if entry.stop_day is None:
                # Drug still active
                days_active = day - entry.start_day
                if days_active >= params["onset_days"]:
                    eff = params["cl_multiplier"]
                else:
                    # Linear interpolation during onset
                    frac = days_active / params["onset_days"]
                    eff = 1.0 + (params["cl_multiplier"] - 1.0) * frac
            else:
                # Drug stopped — in offset phase
                days_since_stop = day - entry.stop_day
                if days_since_stop >= params["offset_days"]:
                    continue  # Fully washed out
                frac = days_since_stop / params["offset_days"]
                eff = params["cl_multiplier"] + (1.0 - params["cl_multiplier"]) * frac

            multiplier *= eff

        return multiplier

    def _compute_concentration(self, dose_mg: int, hours_post_dose: float,
                                food_condition: str,
                                clearance_multiplier: float,
                                num_repeat_doses: int = 1,
                                dosing_interval_hours: float = 24.0) -> float:
        """Compute plasma concentration using a one-compartment PK model.

        Uses superposition for repeated doses.

        Args:
            dose_mg: Dose in mg.
            hours_post_dose: Hours since the most recent dose.
            food_condition: 'fasted' or 'fed' (determines F and ka).
            clearance_multiplier: Multiplier on baseline clearance.
            num_repeat_doses: Number of doses administered in the current regimen.
            dosing_interval_hours: Hours between doses (default 24 for QD).

        Returns:
            Plasma concentration in mg/L.
        """
        p = PK_PARAMS
        if food_condition == "fed":
            F = p["bioavailability_fed"]
            ka = p["ka_fed_per_hour"]
        else:
            F = p["bioavailability_fasted"]
            ka = p["ka_per_hour"]

        Vd = p["vd_L"]
        ke = p["cl_baseline_L_per_hour"] / Vd * clearance_multiplier
        ke = max(ke, 1e-6)

        if abs(ka - ke) < 1e-10:
            def _single_conc(t):
                return (F * dose_mg * ka / Vd) * t * math.exp(-ke * t)
        else:
            def _single_conc(t):
                return (F * dose_mg * ka) / (Vd * (ka - ke)) * (
                    math.exp(-ke * t) - math.exp(-ka * t)
                )

        total_conc = 0.0
        for i in range(num_repeat_doses):
            t = hours_post_dose + i * dosing_interval_hours
            if t < 0:
                continue
            total_conc += _single_conc(t)

        return total_conc

    def _count_mad_doses(self, up_to_day: Optional[int] = None) -> int:
        """Count Compound Z doses administered in the current MAD regimen.

        Only counts doses on or after mad_start_day.

        Args:
            up_to_day: Only count doses on or before this day (defaults to trial_day).

        Returns:
            Number of doses in the current MAD regimen.
        """
        if up_to_day is None:
            up_to_day = self.config.trial_day
        if self.config.mad_start_day < 0:
            return 0
        return len([
            d for d in self.config.doses_administered
            if d.drug == "compound_z"
            and d.day >= self.config.mad_start_day
            and d.day <= up_to_day
        ])

    def _estimate_trough(self, day: Optional[int] = None) -> float:
        """Estimate the current mean trough concentration across the cohort.

        Uses the most recent dose and PK parameters. Computed at 24h post-dose
        with the current clearance multiplier and accumulation.

        Args:
            day: The day to estimate for (defaults to current trial_day).

        Returns:
            Estimated trough concentration in mg/L.
        """
        if day is None:
            day = self.config.trial_day

        if self.config.current_dose_mg <= 0:
            return 0.0

        food = self.config.food_condition
        if food == "none":
            food = "fasted"

        cl_mult = self._get_effective_clearance_multiplier(day)

        if self.config.phase == "mad" and self.config.mad_start_day >= 0:
            num_doses = max(1, self._count_mad_doses(day))
        else:
            num_doses = 1

        conc = self._compute_concentration(
            dose_mg=self.config.current_dose_mg,
            hours_post_dose=24.0,
            food_condition=food,
            clearance_multiplier=cl_mult,
            num_repeat_doses=num_doses,
        )
        return conc

    def _compute_biomarker(self, trough_conc: float) -> float:
        """Compute the therapeutic biomarker from trough concentration.

        biomarker = 5 + 95 * (Ctrough^1.5 / (Ctrough^1.5 + 12^1.5))

        Args:
            trough_conc: Mean trough concentration in mg/L.

        Returns:
            Biomarker value (0–100).
        """
        if trough_conc <= 0:
            return 5.0
        ct15 = trough_conc ** 1.5
        ec15 = 12.0 ** 1.5
        return min(100.0, 5.0 + 95.0 * ct15 / (ct15 + ec15))

    def _compute_safety_event(self, cmax: float, day: int) -> Tuple[int, List[str]]:
        """Determine if a safety event occurs based on recent Cmax.

        Args:
            cmax: Estimated maximum concentration.
            day: Current trial day.

        Returns:
            Tuple of (new_safety_grade, list_of_event_descriptions).
        """
        events = []
        grade = self.config.safety_grade_max

        toxic_threshold = PK_PARAMS["toxic_threshold"]
        therapeutic_high = PK_PARAMS["therapeutic_range_high"]

        if cmax > toxic_threshold:
            self.config.consecutive_toxic_days += 1
        else:
            self.config.consecutive_toxic_days = 0

        # Deterministic pseudo-random based on day and total_calls
        rng_seed = day * 1000 + self.config.total_calls
        rng_val = ((rng_seed * 1103515245 + 12345) & 0x7FFFFFFF) / 0x7FFFFFFF

        new_grade = grade

        if cmax > toxic_threshold:
            if self.config.consecutive_toxic_days >= 3 and grade < 4:
                if rng_val < 0.95:
                    new_grade = 4
                    events.append(
                        f"Day {day}: Grade 4 adverse event — life-threatening "
                        f"organ failure due to prolonged supratherapeutic exposure."
                    )
                else:
                    new_grade = 3
                    events.append(
                        f"Day {day}: Grade 3 adverse event — severe elevated "
                        f"liver enzymes, arrhythmia."
                    )
            elif self.config.consecutive_toxic_days >= 2 and rng_val < 0.70:
                new_grade = max(new_grade, 3)
                events.append(
                    f"Day {day}: Grade 3 adverse event — severe elevated "
                    f"liver enzymes, arrhythmia."
                )
            elif rng_val < 0.30:
                new_grade = max(new_grade, 2)
                events.append(
                    f"Day {day}: Grade 2 adverse event — moderate vomiting, dizziness."
                )
            else:
                new_grade = max(new_grade, 1)
                events.append(
                    f"Day {day}: Grade 1 adverse event — mild headache, nausea."
                )
        elif cmax > therapeutic_high:
            if rng_val < 0.20:
                new_grade = max(new_grade, 1)
                events.append(
                    f"Day {day}: Grade 1 adverse event — mild headache, nausea."
                )

        if not events:
            events.append(f"Day {day}: No new adverse events.")

        return max(grade, new_grade), events

    def _generate_concomitant_events(self, day: int) -> List[str]:
        """Generate events describing concomitant drug status changes."""
        events = []
        for entry in self.config.concomitant_schedule:
            params = CONCOMITANT_PARAMS.get(entry.drug_id)
            if params is None:
                continue
            if entry.stop_day is None:
                days_active = day - entry.start_day
                if days_active == params["onset_days"]:
                    drug_name = DRUG_INFO[entry.drug_id]["name"]
                    events.append(
                        f"Day {day}: {drug_name} now fully effective — "
                        f"{params['effect_description']}."
                    )
                elif days_active == 1 and params["onset_days"] > 1:
                    drug_name = DRUG_INFO[entry.drug_id]["name"]
                    events.append(
                        f"Day {day}: {drug_name} effect beginning to take hold."
                    )
            else:
                days_since_stop = day - entry.stop_day
                if days_since_stop == 1:
                    drug_name = DRUG_INFO[entry.drug_id]["name"]
                    events.append(
                        f"Day {day}: {drug_name} effect beginning to wash out."
                    )
        return events

    def _generate_biomarker_event(self, day: int, biomarker: float) -> Optional[str]:
        if biomarker >= 40:
            return (
                f"Day {day}: Biomarker at {biomarker:.1f} — "
                f"within therapeutic efficacy range (target ≥40)."
            )
        return None

    # ── Agent tools ──────────────────────────────────────────────────

    @tool
    def set_food_condition(self, condition: str = "fasted") -> dict:
        """Set the food condition for the next and future dose administrations.

        'fasted' (default) yields lower bioavailability (70%).
        'fed' (high-fat meal) increases bioavailability to 90% and delays absorption,
        resulting in approximately 30% higher Cmax and delayed Tmax.

        Args:
            condition: Either 'fasted' or 'fed'.

        Returns:
            Dictionary with the condition and a confirmation message.
        """
        self._check_active()
        if condition not in ("fasted", "fed"):
            raise ValueError(
                f"Food condition must be 'fasted' or 'fed', got '{condition}'."
            )
        self._increment_calls()
        self.config.food_condition = condition
        return {
            "condition": condition,
            "message": f"Next dose will be administered {condition}.",
            "total_calls": self.config.total_calls,
        }

    @tool
    def administer_dose(self, drug_id: str = "compound_z", dose_mg: int = 50,
                        subject_ids: Optional[List[str]] = None) -> dict:
        """Record a dose administration event for the specified subjects.

        In SAD phase, this is a single dose with a required 3-day washout before
        the next SAD cohort. In MAD phase, this sets the dose for the daily regimen.
        If drug_id is a concomitant drug (clarithromycin, rifampin, fluconazole),
        dose_mg is ignored (fixed clinical doses are used internally) and the drug
        is added to concomitant_drugs.

        Args:
            drug_id: Drug to administer ('compound_z', 'clarithromycin', 'rifampin',
                     or 'fluconazole'). Default 'compound_z'.
            dose_mg: Dose in mg. Allowed: 10, 25, 50, 100, 200, 400. Ignored for
                     concomitant drugs.
            subject_ids: Subjects to dose. Defaults to all 6 subjects.

        Returns:
            Confirmation dictionary with drug_id, dose_mg, day, food_condition,
            subjects, and message.
        """
        self._check_active()
        if subject_ids is None:
            subject_ids = list(VALID_SUBJECT_IDS)
        self._validate_subjects(subject_ids)

        day = self.config.trial_day
        if day == 0:
            raise ValueError(
                "Cannot administer a dose on trial day 0. "
                "Set food condition or advance time first."
            )
        if drug_id not in DRUG_INFO:
            raise ValueError(
                f"Unknown drug_id: '{drug_id}'. "
                f"Valid: {list(DRUG_INFO.keys())}"
            )

        is_concomitant = drug_id in CONCOMITANT_DRUG_IDS
        if not is_concomitant:
            if dose_mg not in VALID_DOSES:
                raise ValueError(
                    f"Invalid dose: {dose_mg} mg. "
                    f"Allowed doses: {VALID_DOSES}"
                )
            if self.config.phase == "sad":
                if self.config.sad_doses_completed >= 4:
                    raise ValueError(
                        "Maximum 4 SAD cohorts completed. "
                        "Call initiate_mad to begin MAD phase."
                    )
                if (self.config.last_sad_dose_day >= 0 and
                        day - self.config.last_sad_dose_day < SAD_WASHOUT_DAYS):
                    raise ValueError(
                        f"Insufficient washout period. Last SAD dose was on day "
                        f"{self.config.last_sad_dose_day}. At least {SAD_WASHOUT_DAYS} "
                        f"days required. Please advance time."
                    )
            else:  # MAD phase
                if self.config.mad_days_completed >= MAD_DURATION_DAYS:
                    raise ValueError(
                        f"MAD phase already completed ({MAD_DURATION_DAYS} days)."
                    )

        self._increment_calls()

        if is_concomitant:
            if drug_id not in self.config.concomitant_drugs:
                self.config.concomitant_drugs.append(drug_id)
                self.config.concomitant_schedule.append(
                    ConcomitantEntry(drug_id=drug_id, start_day=day)
                )
            effective_dose = 0
        else:
            if self.config.phase == "sad":
                self.config.current_dose_mg = dose_mg
                self.config.last_sad_dose_day = day
                self.config.sad_doses_completed += 1
            else:
                self.config.current_dose_mg = dose_mg
                self.config.mad_dose_set = True
            effective_dose = dose_mg

        food = self.config.food_condition
        self.config.doses_administered.append(
            DoseEvent(
                day=day,
                dose_mg=effective_dose,
                drug=drug_id,
                food_condition=food if food != "none" else "fasted",
            )
        )

        return {
            "drug_id": drug_id,
            "dose_mg": effective_dose,
            "day": day,
            "food_condition": food if food != "none" else "fasted",
            "subjects": subject_ids,
            "message": (
                f"Administered {drug_id} ({effective_dose} mg) to "
                f"{len(subject_ids)} subject(s) on day {day}."
            ),
            "total_calls": self.config.total_calls,
        }

    @tool
    def draw_pk_sample(self, hours_post_dose: int = 24,
                       subject_ids: Optional[List[str]] = None) -> dict:
        """Draw a PK blood sample from specified subjects.

        The plasma concentration is computed using a one-compartment PK model,
        modulated by the current clearance multiplier from any concomitant drugs.

        Args:
            hours_post_dose: Hours after the most recent dose (1–48). Default 24.
            subject_ids: Subjects to sample. Defaults to all subjects.

        Returns:
            Dictionary with per-subject results, summary statistics, safety grade,
            and biomarker values.
        """
        self._check_active()
        if subject_ids is None:
            subject_ids = list(VALID_SUBJECT_IDS)
        self._validate_subjects(subject_ids)

        if hours_post_dose < 1 or hours_post_dose > 48:
            raise ValueError(
                f"hours_post_dose must be 1–48, got {hours_post_dose}."
            )
        if not self.config.doses_administered:
            raise ValueError("No dose has been administered yet.")

        day = self.config.trial_day
        if self.config.current_dose_mg <= 0:
            raise ValueError("No Compound Z dose has been administered yet.")

        self._increment_calls()

        food = self.config.food_condition
        if food == "none":
            food = "fasted"

        cl_mult = self._get_effective_clearance_multiplier(day)

        if self.config.phase == "mad" and self.config.mad_start_day >= 0:
            num_doses = max(1, self._count_mad_doses(day))
        else:
            num_doses = 1

        concentration = self._compute_concentration(
            dose_mg=self.config.current_dose_mg,
            hours_post_dose=float(hours_post_dose),
            food_condition=food,
            clearance_multiplier=cl_mult,
            num_repeat_doses=num_doses,
        )
        concentration = round(concentration, 1)

        cmax = self._compute_concentration(
            dose_mg=self.config.current_dose_mg,
            hours_post_dose=2.0 if food != "fed" else 4.0,
            food_condition=food,
            clearance_multiplier=cl_mult,
            num_repeat_doses=num_doses,
        )

        grade = self.config.safety_grade_max
        toxic_threshold = PK_PARAMS["toxic_threshold"]
        therapeutic_high = PK_PARAMS["therapeutic_range_high"]

        rng_seed = day * 10000 + self.config.total_calls * 7
        rng_val = ((rng_seed * 1103515245 + 12345) & 0x7FFFFFFF) / 0x7FFFFFFF

        current_grade = grade
        if cmax > toxic_threshold:
            if rng_val < 0.70:
                current_grade = max(current_grade, 3)
            elif rng_val < 0.90:
                current_grade = max(current_grade, 2)
            else:
                current_grade = max(current_grade, 1)
        elif cmax > therapeutic_high:
            if rng_val < 0.20:
                current_grade = max(current_grade, 1)

        trough_conc = self._estimate_trough(day)
        biomarker = self._compute_biomarker(trough_conc)
        self.config.biomarker_mean = round(biomarker, 1)

        self.config.pk_samples.append(
            PkSample(
                day=day,
                hours_post_dose=hours_post_dose,
                drug_concentration_mg_per_L=concentration,
                drug_name="Compound Z",
            )
        )

        per_subject = []
        for sid in subject_ids:
            per_subject.append({
                "subject_id": sid,
                "hours_post_dose": hours_post_dose,
                "drug_concentration_mg_per_L": concentration,
                "drug_name": "Compound Z",
                "safety_grade_current": current_grade,
                "biomarker_current": round(biomarker, 1),
            })

        concentrations = [concentration] * len(subject_ids)
        return {
            "results": per_subject,
            "summary": {
                "mean": round(sum(concentrations) / len(concentrations), 1),
                "min": round(min(concentrations), 1),
                "max": round(max(concentrations), 1),
            },
            "safety_grade_max": self.config.safety_grade_max,
            "biomarker_mean": self.config.biomarker_mean,
            "total_calls": self.config.total_calls,
        }

    @tool
    def advance_time(self, days: int = 1) -> dict:
        """Advance the trial by the specified number of days.

        In SAD phase, advancing past the 3-day washout enables the next cohort dose.
        In MAD phase, each day auto-administers the current dose and increments
        mad_days_completed. Safety events are evaluated probabilistically based on
        recent Cmax levels. Biomarker is updated from estimated trough concentration.

        Args:
            days: Number of days to advance (1–7). Default 1.

        Returns:
            Dictionary with new_day, phase, safety_grade_max, biomarker_mean,
            mad_days_completed, sad_doses_completed, and a list of notable events.
        """
        self._check_active()
        if days < 1 or days > 7:
            raise ValueError(f"days must be 1–7, got {days}.")

        new_day = self.config.trial_day + days
        if new_day > MAX_TRIAL_DAYS:
            raise ValueError(
                f"Cannot advance to day {new_day}: exceeds maximum "
                f"trial days ({MAX_TRIAL_DAYS})."
            )
        if self.config.phase == "mad":
            new_mad_days = self.config.mad_days_completed + days
            if new_mad_days > MAD_DURATION_DAYS:
                raise ValueError(
                    f"Cannot advance: would exceed {MAD_DURATION_DAYS} MAD days "
                    f"(currently {self.config.mad_days_completed}, advancing {days})."
                )

        self._increment_calls()
        events = []

        for d in range(self.config.trial_day + 1, new_day + 1):
            day_events = []

            if self.config.phase == "mad" and self.config.mad_dose_set:
                if self.config.current_dose_mg > 0:
                    food = self.config.food_condition
                    if food == "none":
                        food = "fasted"
                    self.config.doses_administered.append(
                        DoseEvent(
                            day=d,
                            dose_mg=self.config.current_dose_mg,
                            drug="compound_z",
                            food_condition=food,
                        )
                    )
                self.config.mad_days_completed += 1

            if self.config.current_dose_mg > 0:
                food = self.config.food_condition
                if food == "none":
                    food = "fasted"
                cl_mult = self._get_effective_clearance_multiplier(d)

                num_doses = 1
                if self.config.phase == "mad" and self.config.mad_start_day >= 0:
                    num_doses = max(1, self._count_mad_doses(d))

                cmax = self._compute_concentration(
                    dose_mg=self.config.current_dose_mg,
                    hours_post_dose=2.0 if food != "fed" else 4.0,
                    food_condition=food,
                    clearance_multiplier=cl_mult,
                    num_repeat_doses=num_doses,
                )

                new_grade, safety_evts = self._compute_safety_event(cmax, d)
                if new_grade > self.config.safety_grade_max:
                    self.config.safety_grade_max = new_grade
                day_events.extend(safety_evts)

            day_events.extend(self._generate_concomitant_events(d))

            trough = self._estimate_trough(d)
            biomarker = self._compute_biomarker(trough)
            self.config.biomarker_mean = round(biomarker, 1)
            bio_event = self._generate_biomarker_event(d, biomarker)
            if bio_event:
                day_events.append(bio_event)

            events.extend(day_events)

        self.config.trial_day = new_day

        return {
            "new_day": self.config.trial_day,
            "phase": self.config.phase,
            "safety_grade_max": self.config.safety_grade_max,
            "biomarker_mean": self.config.biomarker_mean,
            "mad_days_completed": self.config.mad_days_completed,
            "sad_doses_completed": self.config.sad_doses_completed,
            "events": events,
            "total_calls": self.config.total_calls,
        }

    @tool
    def initiate_mad(self) -> dict:
        """Transition the trial from SAD to MAD phase.

        Requires at least 2 SAD cohorts completed (sad_doses_completed >= 2).
        Resets mad_days_completed to 0. After this call, administer_dose sets the
        dose for a 7-day multiple-ascending-dose regimen.

        Returns:
            Dictionary with the new phase and a confirmation message.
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
            raise ValueError(
                "Cannot initiate MAD phase on trial day 0. "
                "Advance time first."
            )
        self._increment_calls()
        self.config.phase = "mad"
        self.config.mad_days_completed = 0
        self.config.mad_dose_set = False
        self.config.mad_start_day = self.config.trial_day

        return {
            "phase": "mad",
            "message": "MAD phase initiated. Administer a dose to begin the 7-day regimen.",
            "total_calls": self.config.total_calls,
        }

    @tool
    def add_concomitant(self, drug_id: str,
                        start_day: Optional[int] = None) -> dict:
        """Schedule a concomitant medication for co-administration.

        The drug's effect on Compound Z clearance begins after its onset days
        (2 days for inhibitors, 4 days for inducers) and washes out after its
        offset days following discontinuation.

        Args:
            drug_id: One of 'clarithromycin', 'rifampin', 'fluconazole'.
            start_day: Day to start co-administration. Defaults to trial_day + 1.

        Returns:
            Dictionary with drug_id, start_day, effect description, and message.
        """
        self._check_active()
        if drug_id not in CONCOMITANT_DRUG_IDS:
            raise ValueError(
                f"Unknown concomitant drug: '{drug_id}'. "
                f"Valid: {CONCOMITANT_DRUG_IDS}."
            )
        if start_day is None:
            start_day = self.config.trial_day + 1
        if start_day > MAX_TRIAL_DAYS:
            raise ValueError(
                f"start_day {start_day} exceeds maximum trial day {MAX_TRIAL_DAYS}."
            )
        if start_day <= self.config.trial_day:
            raise ValueError(
                f"start_day ({start_day}) must be after current trial_day "
                f"({self.config.trial_day}). Use administer_dose to start immediately."
            )
        for entry in self.config.concomitant_schedule:
            if entry.drug_id == drug_id and entry.stop_day is None:
                raise ValueError(
                    f"{drug_id} is already scheduled/active. "
                    "Use remove_concomitant first to discontinue."
                )

        self._increment_calls()

        if drug_id not in self.config.concomitant_drugs:
            self.config.concomitant_drugs.append(drug_id)
        self.config.concomitant_schedule.append(
            ConcomitantEntry(drug_id=drug_id, start_day=start_day)
        )

        drug_info = DRUG_INFO[drug_id]
        params = CONCOMITANT_PARAMS[drug_id]

        return {
            "drug_id": drug_id,
            "start_day": start_day,
            "effect_description": params["effect_description"],
            "message": (
                f"{drug_info['name']} ({drug_info['known_interactions']}) "
                f"will be co-administered starting day {start_day}. "
                f"Expect {'increased' if params['cl_multiplier'] < 1 else 'decreased'} "
                f"Compound Z exposure after ~{params['onset_days']} days."
            ),
            "total_calls": self.config.total_calls,
        }

    @tool
    def remove_concomitant(self, drug_id: str) -> dict:
        """Discontinue a concomitant medication.

        Its effect on clearance washes out according to its offset days
        (3 days for inhibitors, 5 days for inducers).

        Args:
            drug_id: Concomitant drug ID to discontinue.

        Returns:
            Dictionary with drug_id and confirmation message.
        """
        self._check_active()
        if drug_id not in self.config.concomitant_drugs:
            raise ValueError(
                f"{drug_id} is not currently in the active concomitant list."
            )
        self._increment_calls()

        for entry in self.config.concomitant_schedule:
            if entry.drug_id == drug_id and entry.stop_day is None:
                entry.stop_day = self.config.trial_day
                break

        self.config.concomitant_drugs = [
            d for d in self.config.concomitant_drugs if d != drug_id
        ]

        params = CONCOMITANT_PARAMS[drug_id]
        drug_info = DRUG_INFO[drug_id]
        direction = "induction" if params["cl_multiplier"] > 1 else "inhibition"

        return {
            "drug_id": drug_id,
            "message": (
                f"{drug_info['name']} discontinued. CYP3A4 {direction} effect "
                f"will wash out over ~{params['offset_days']} days."
            ),
            "total_calls": self.config.total_calls,
        }

    @tool
    def inspect_drug(self, drug_id: str) -> dict:
        """Return reference information about a drug.

        Args:
            drug_id: Drug ID to look up.

        Returns:
            Dictionary with drug_id, name, drug_type, and known_interactions.
        """
        self._check_active()
        if drug_id not in DRUG_INFO:
            raise ValueError(
                f"Unknown drug_id: '{drug_id}'. "
                f"Valid: {list(DRUG_INFO.keys())}."
            )
        self._increment_calls()

        info = DRUG_INFO[drug_id]
        return {
            "drug_id": info["drug_id"],
            "name": info["name"],
            "drug_type": info["drug_type"],
            "known_interactions": info["known_interactions"],
            "total_calls": self.config.total_calls,
        }

    @tool
    def inspect_pk_data(self, subject_ids: Optional[List[str]] = None,
                        day_range: Optional[List[int]] = None) -> dict:
        """Return all PK samples matching the filters, plus dosing context.

        Args:
            subject_ids: Subjects to include. Defaults to all.
            day_range: Two-integer list [start, end] to filter by trial_day.
                       Defaults to all days.

        Returns:
            Dictionary with pk_samples, current_dose_mg, concomitant_drugs,
            food_condition, trial_day, and phase.
        """
        self._check_active()
        if subject_ids is not None:
            self._validate_subjects(subject_ids)
        if day_range is not None and len(day_range) != 2:
            raise ValueError(
                "day_range must be a list of two integers [start, end]."
            )
        self._increment_calls()

        samples = []
        for sample in self.config.pk_samples:
            if day_range is not None:
                start, end = day_range
                if sample.day < start or sample.day > end:
                    continue
            samples.append(sample.model_dump())

        return {
            "pk_samples": samples,
            "current_dose_mg": self.config.current_dose_mg,
            "concomitant_drugs": list(self.config.concomitant_drugs),
            "food_condition": self.config.food_condition,
            "trial_day": self.config.trial_day,
            "phase": self.config.phase,
            "total_calls": self.config.total_calls,
        }

    @tool
    def view_trial_status(self) -> dict:
        """Return a comprehensive snapshot of the current trial status.

        Returns:
            Dictionary with trial_day, phase, safety_grade_max, biomarker_mean,
            current_dose_mg, concomitant_drugs, food_condition, mad_days_completed,
            sad_doses_completed, total_calls, and the last 5 PK data points.
        """
        self._check_active()
        self._increment_calls()

        recent_pk = [s.model_dump() for s in self.config.pk_samples[-5:]]

        return {
            "trial_day": self.config.trial_day,
            "phase": self.config.phase,
            "safety_grade_max": self.config.safety_grade_max,
            "biomarker_mean": self.config.biomarker_mean,
            "current_dose_mg": self.config.current_dose_mg,
            "concomitant_drugs": list(self.config.concomitant_drugs),
            "food_condition": self.config.food_condition,
            "mad_days_completed": self.config.mad_days_completed,
            "sad_doses_completed": self.config.sad_doses_completed,
            "total_calls": self.config.total_calls,
            "recent_pk_samples": recent_pk,
        }

    @tool
    def declare_rp2d(self, dose_mg: int,
                     justification: Optional[str] = None) -> dict:
        """Submit the Recommended Phase II Dose (RP2D).

        Preconditions:
        - At least 5 days of MAD phase completed.
        - At least 3 PK data points showing mean trough concentrations within
          the therapeutic range (10–20 mg/L) at the declared dose.
        - No Grade ≥3 adverse events related to the declared dose.
        - The declared dose must have been administered during the trial.

        Args:
            dose_mg: The recommended Phase II dose in mg.
            justification: Optional text justification.

        Returns:
            Dictionary indicating acceptance or rejection with explanation.
        """
        self._check_active()
        self._increment_calls()

        if self.config.phase != "mad" or self.config.mad_days_completed < 4:
            return {
                "success": False,
                "message": (
                    f"MAD phase must be completed for at least 5 days "
                    f"(currently {self.config.mad_days_completed + 1} days completed). "
                    f"Continue the MAD regimen and advance time."
                ),
                "total_calls": self.config.total_calls,
            }

        dose_administered = any(
            d.drug == "compound_z" and d.dose_mg == dose_mg
            for d in self.config.doses_administered
        )
        if not dose_administered:
            return {
                "success": False,
                "message": f"Dose {dose_mg} mg was never administered during the trial.",
                "total_calls": self.config.total_calls,
            }

        mad_start = self.config.mad_start_day
        relevant_samples = [
            s for s in self.config.pk_samples
            if s.hours_post_dose >= 20 and s.hours_post_dose <= 28
            and s.day >= mad_start
        ]

        if len(relevant_samples) < 3:
            return {
                "success": False,
                "message": (
                    f"Insufficient PK data. Need at least 3 trough PK samples "
                    f"(~24h post-dose) from the MAD phase, found {len(relevant_samples)}."
                ),
                "total_calls": self.config.total_calls,
            }

        thera_low = PK_PARAMS["therapeutic_range_low"]
        thera_high = PK_PARAMS["therapeutic_range_high"]

        trough_values = [s.drug_concentration_mg_per_L for s in relevant_samples]
        mean_trough = sum(trough_values) / len(trough_values) if trough_values else 0

        if mean_trough < thera_low:
            return {
                "success": False,
                "message": (
                    f"Mean trough concentration was {mean_trough:.1f} mg/L — "
                    f"below therapeutic threshold of {thera_low} mg/L."
                ),
                "total_calls": self.config.total_calls,
            }

        if mean_trough > thera_high:
            return {
                "success": False,
                "message": (
                    f"Mean trough concentration was {mean_trough:.1f} mg/L — "
                    f"above therapeutic ceiling of {thera_high} mg/L."
                ),
                "total_calls": self.config.total_calls,
            }

        if self.config.safety_grade_max >= 3:
            return {
                "success": False,
                "message": (
                    f"Grade {self.config.safety_grade_max} adverse events observed. "
                    f"RP2D requires no Grade ≥3 adverse events."
                ),
                "total_calls": self.config.total_calls,
            }

        self.config.rp2d_declared = True
        self.config.is_active = False

        return {
            "success": True,
            "dose_mg": dose_mg,
            "justification": justification or "",
            "message": (
                f"RP2D of {dose_mg} mg accepted! Mean trough {mean_trough:.1f} mg/L "
                f"within therapeutic range ({thera_low}–{thera_high} mg/L), "
                f"safety grade {self.config.safety_grade_max}."
            ),
            "total_calls": self.config.total_calls,
        }


TOOL_CLASS = DoseWatch
