"""
ContainmentDesk — Public-Health Outbreak Command Center
======================================================
A single-outbreak SEIR-like deterministic simulation where the agent must
follow a strict CDC workflow, manage weekly budgets, and drive the effective
reproduction number below 1 while sustaining zero cases for 42 consecutive days.
"""

from __future__ import annotations

import math
import random
from typing import Dict, List, Optional, Union

from pydantic import BaseModel, Field
from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Helper: deterministic RNG seeded from state
# ---------------------------------------------------------------------------


def _make_rng(state: "ContainmentDeskState") -> random.Random:
    """Return a deterministic RNG seeded from day + total_calls + episode_seed."""
    seed_base = state.day * 100_000 + state.total_calls * 100 + state.episode_seed
    return random.Random(seed_base)


# ---------------------------------------------------------------------------
# Sub-models
# ---------------------------------------------------------------------------


class Case(BaseModel):
    """A single confirmed case."""
    case_id: int = Field(..., ge=0, description="Unique auto-increment identifier.")
    day_detected: int = Field(..., ge=0, description="Day this case was confirmed.")
    day_of_onset: int = Field(..., ge=0, description="Approximate day symptoms began.")
    status: str = Field(default="confirmed", description="Always 'confirmed' after detection.")
    cluster_id: Optional[int] = Field(default=None, description="Transmission cluster ID if linked via contact tracing, else None.")


class ContactList(BaseModel):
    """A transmission cluster with traced contacts."""
    cluster_id: int = Field(..., ge=0, description="Auto-increment transmission cluster ID.")
    index_case_id: int = Field(..., ge=0, description="Case ID around which tracing was done.")
    contacts_identified: int = Field(..., ge=0, le=50, description="Number of contacts traced (0–50).")
    contacts_quarantined: int = Field(default=0, ge=0, description="Number of contacts placed in quarantine.")
    day_traced: int = Field(..., ge=0, description="Day contact_trace was called.")
    ring_size: int = Field(default=0, ge=0, description="Number ring-vaccinated if ring_vaccinate called, else 0.")
    ring_vaccinated_day: Optional[int] = Field(default=None, description="Day ring vaccination was applied.")
    immunity_effective_day: Optional[int] = Field(default=None, description="Day immunity becomes effective (7 days after vaccination).")


class DailyReport(BaseModel):
    """Snapshot of the epidemic at a given day."""
    day: int = Field(..., ge=0, description="Current simulation day.")
    new_confirmed_cases: int = Field(..., ge=0, description="Cases confirmed today.")
    cumulative_confirmed: int = Field(..., ge=0, description="Running total confirmed cases.")
    active_infectious: int = Field(..., ge=0, description="Estimated current infectious in community (not isolated).")
    isolated_count: int = Field(..., ge=0, description="Currently in isolation.")
    quarantined_count: int = Field(..., ge=0, description="Currently in quarantine.")
    deaths_today: int = Field(..., ge=0, description="Deaths occurring today.")
    cumulative_deaths: int = Field(..., ge=0, description="Running total deaths.")
    compliance_isolation: str = Field(..., pattern="^(none|ramping_up|full_effect)$")
    compliance_quarantine: str = Field(..., pattern="^(none|ramping_up|full_effect)$")
    compliance_vaccination: str = Field(..., pattern="^(none|ramping_up|full_effect)$")
    days_since_last_case: int = Field(..., ge=0)
    budget_remaining: Dict[str, int] = Field(..., description="test_kits, bed_days, vaccine_doses remaining.")
    epi_curve: List[int] = Field(..., description="New confirmed cases per day for last 30 days.")


# ---------------------------------------------------------------------------
# Main state model
# ---------------------------------------------------------------------------


class ContainmentDeskState(BaseModel):
    """Complete environment state for the ContainmentDesk simulation."""

    # --- Core simulation state ---
    day: int = Field(default=0, ge=0, description="Current simulation day.")
    is_active: bool = Field(default=True, description="True until declare_over succeeds or total calls exceed 300.")
    total_calls: int = Field(default=0, ge=0, le=300, description="Total tool calls made.")
    population_size: int = Field(default=100_000, ge=1, description="Fixed population.")

    # --- Compartments ---
    susceptible: int = Field(default=99_850, ge=0, description="Current susceptible count.")
    exposed: int = Field(default=0, ge=0, description="Individuals in incubation period.")
    infectious: int = Field(default=0, ge=0, description="Symptomatic, infectious individuals in community.")
    isolated: int = Field(default=0, ge=0, description="Confirmed cases currently in isolation.")
    recovered: int = Field(default=0, ge=0, description="Survivors (immune).")
    deceased: int = Field(default=0, ge=0, description="Cumulative deaths.")

    # --- Case tracking ---
    total_confirmed_cases: int = Field(default=0, ge=0, description="Cumulative confirmed cases.")
    new_confirmed_today: int = Field(default=0, ge=0, description="Confirmed cases reported on current day.")
    days_since_last_case: int = Field(default=0, ge=0, description="Days elapsed since last confirmed case.")
    last_deaths_today: int = Field(default=0, ge=0, description="Deaths that occurred on the most recent day.")

    # --- Surveillance and workflow gates ---
    surveillance_active: bool = Field(default=False, description="True once set_case_definition has been called.")
    case_definition_set: bool = Field(default=False, description="True once set_case_definition succeeds.")
    diagnosis_verified: bool = Field(default=False, description="True once verify_diagnosis succeeds.")
    investigation_phase: str = Field(
        default="initial",
        pattern="^(initial|diagnosis_verified|case_definition_set|control_measures_deployed|surveillance)$",
        description="Highest workflow gate passed."
    )
    control_measures_deployed: bool = Field(default=False, description="True if any control measure has been deployed.")

    # --- Budget ---
    budget_test_kits: int = Field(default=200, ge=0, description="Current available RT-PCR test kits.")
    budget_bed_days: int = Field(default=500, ge=0, description="Current available quarantine bed-days.")
    budget_vaccine_doses: int = Field(default=800, ge=0, description="Current available vaccine doses.")
    budget_day_of_week: int = Field(default=0, ge=0, le=7, description="Day counter since last budget replenishment.")

    # --- Entities ---
    cases: Dict[int, Case] = Field(default={}, description="Confirmed cases keyed by case_id.")
    contact_lists: Dict[int, ContactList] = Field(default={}, description="Contact lists keyed by cluster_id.")
    next_case_id: int = Field(default=0, ge=0, description="Auto-increment counter for case IDs.")
    next_cluster_id: int = Field(default=0, ge=0, description="Auto-increment counter for cluster IDs.")
    isolated_case_ids: List[int] = Field(default=[], description="Case IDs currently in isolation.")
    enhanced_surveillance_active: bool = Field(default=False, description="True if case_finding has enhanced surveillance.")

    # --- Hidden parameters (never directly revealed) ---
    incubation_period_mean: float = Field(default=9.0, ge=6.0, le=12.0, description="Hidden: mean incubation period in days.")
    transmission_rate_beta: float = Field(default=0.18, ge=0.01, description="Hidden: per-capita transmission rate.")
    recovery_rate_gamma: float = Field(default=1.0 / 14.0, ge=0.0, description="Hidden: recovery rate (mean infectious period = 14 days).")
    case_fatality_rate: float = Field(default=0.6, ge=0.5, le=0.7, description="Hidden: proportion of infectious who die.")
    r0_hidden: float = Field(default=2.4, ge=1.8, le=3.0, description="Hidden: basic reproduction number.")
    episode_seed: int = Field(default=0, ge=0, description="Deterministic seed for this episode.")

    # --- Intervention tracking (for compliance ramp) ---
    isolation_start_day: Optional[int] = Field(default=None, description="Day isolation was first deployed.")
    quarantine_start_day: Optional[int] = Field(default=None, description="Day quarantine was first deployed.")
    vaccination_start_day: Optional[int] = Field(default=None, description="Day ring vaccination was first deployed.")

    # --- Ephemeral state (resets each day) ---
    last_case_details: Optional[Dict[str, Optional[int]]] = Field(
        default=None,
        description="If a new confirmed case was detected today, contains id, day_of_onset, source_cluster_id."
    )

    # --- Epi curve history ---
    epi_curve: List[int] = Field(default=[], description="History of new confirmed cases per day.")


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------


class ContainmentDesk:
    """Public-health outbreak command center.

    The agent manages a single-outbreak response in a population of 100,000.
    Follow the CDC workflow: verify_diagnosis → set_case_definition → case_finding
    → deploy control measures → monitor → declare_over.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        # Generate hidden parameters deterministically per episode
        if "seed" in config:
            episode_seed = int(config["seed"])
        else:
            parts = []
            for k in sorted(config.keys()):
                parts.append(f"{k}={config[k]}")
            seed_str = "|".join(parts) if parts else "default"
            episode_seed = 0
            for ch in seed_str:
                episode_seed = (episode_seed * 31 + ord(ch)) % (2**31)
        episode_seed = abs(episode_seed) % (2**31)

        rng = random.Random(episode_seed)

        # Draw hidden parameters
        inc_mean = round(rng.uniform(6.0, 12.0), 2)
        r0 = round(rng.uniform(1.8, 3.0), 3)
        cfr = round(rng.uniform(0.5, 0.7), 3)
        gamma = 1.0 / 14.0
        beta = r0 * gamma

        state_dict = {
            "incubation_period_mean": inc_mean,
            "transmission_rate_beta": beta,
            "recovery_rate_gamma": gamma,
            "case_fatality_rate": cfr,
            "r0_hidden": r0,
            "episode_seed": episode_seed,
        }
        merged = dict(config)
        for k, v in state_dict.items():
            merged.setdefault(k, v)

        self.config = ContainmentDeskState(**merged)

        # Seed initial cases only for a fresh episode (not when reloading a saved state)
        # Detect reload by checking if 'cases' is already populated in the config
        is_fresh = not config.get("cases") and not config.get("day", 0) > 0
        if is_fresh:
            rng_init = random.Random(episode_seed + 999)
            initial_exposed = 4   # incubation (not yet infectious or detected)
            initial_infectious = 3  # symptomatic, will be detected by verify_diagnosis
            self.config.susceptible = max(0, self.config.population_size - initial_exposed - initial_infectious)
            self.config.exposed = initial_exposed
            self.config.infectious = initial_infectious
            # Create case records for the 3 index cases (found by verify_diagnosis)
            for i in range(initial_infectious):
                case_id = self.config.next_case_id
                self.config.next_case_id += 1
                inc_days = int(rng_init.uniform(0.5, 1.5) * self.config.incubation_period_mean)
                onset = abs(inc_days)
                self.config.cases[case_id] = Case(
                    case_id=case_id,
                    day_detected=0,
                    day_of_onset=onset,
                    status="confirmed",
                    cluster_id=None,
                )
            self.config.total_confirmed_cases = initial_infectious
            self.config.new_confirmed_today = initial_infectious

    # -----------------------------------------------------------------------
    # Private helpers
    # -----------------------------------------------------------------------

    def _compliance_level(self, start_day: Optional[int]) -> str:
        """Return the compliance level string for an intervention."""
        if start_day is None:
            return "none"
        days_active = self.config.day - start_day
        if days_active <= 0:
            return "none"
        elif days_active < 5:
            return "ramping_up"
        else:
            return "full_effect"

    def _compliance_factor(self, start_day: Optional[int]) -> float:
        """Return the multiplicative compliance factor (0.0 to 1.0)."""
        level = self._compliance_level(start_day)
        if level == "none":
            return 0.0
        elif level == "ramping_up":
            days_active = self.config.day - start_day
            return min(1.0, days_active / 5.0)
        else:
            return 1.0

    def _detection_rate(self) -> float:
        """Return the current detection probability per infectious person per day.

        - Passive surveillance (after case_definition_set): 15%
        - Enhanced (after case_finding has been called): 40%
        """
        if not self.config.surveillance_active:
            return 0.0
        if self.config.enhanced_surveillance_active:
            return 0.40
        return 0.15

    def _build_daily_report(self) -> dict:
        """Construct a DailyReport dict for the current state."""
        curve = list(self.config.epi_curve[-30:]) if len(self.config.epi_curve) > 30 else list(self.config.epi_curve)

        quarantined_count = sum(
            cl.contacts_quarantined for cl in self.config.contact_lists.values()
        )

        budget_rem = {
            "test_kits": self.config.budget_test_kits,
            "bed_days": self.config.budget_bed_days,
            "vaccine_doses": self.config.budget_vaccine_doses,
        }

        # new_confirmed_today is always the authoritative live counter
        derived_new_cases = self.config.new_confirmed_today

        return {
            "day": self.config.day,
            "new_confirmed_cases": derived_new_cases,
            "cumulative_confirmed": self.config.total_confirmed_cases,
            "active_infectious": self.config.infectious,
            "isolated_count": self.config.isolated,
            "quarantined_count": quarantined_count,
            "deaths_today": self.config.last_deaths_today,
            "cumulative_deaths": self.config.deceased,
            "compliance_isolation": self._compliance_level(self.config.isolation_start_day),
            "compliance_quarantine": self._compliance_level(self.config.quarantine_start_day),
            "compliance_vaccination": self._compliance_level(self.config.vaccination_start_day),
            "days_since_last_case": self.config.days_since_last_case,
            "budget_remaining": budget_rem,
            "epi_curve": curve,
        }

    def _do_ode_step(self) -> dict:
        """Execute one day of the ODE model and return daily outcome stats."""
        s = self.config
        N = s.population_size

        # --- Compute intervention effects ---
        iso_f = self._compliance_factor(s.isolation_start_day)
        quar_f = self._compliance_factor(s.quarantine_start_day)
        vacc_f = self._compliance_factor(s.vaccination_start_day)

        # Isolation: isolated cases contribute (1 - 0.6*iso_f) to transmission
        iso_effect = 0.6 * iso_f
        effective_infectious = s.infectious + (1.0 - iso_effect) * s.isolated

        # Quarantine: reduces transmission from contacts by 80% (scaled by compliance)
        quar_factor = 1.0 - 0.8 * quar_f

        # Vaccination: reduces susceptibility in vaccinated ring by 44% (after 7-day delay)
        vacc_effective_pop = 0
        for cl in s.contact_lists.values():
            if cl.immunity_effective_day is not None and s.day >= cl.immunity_effective_day:
                vacc_effective_pop += cl.ring_size
        vacc_factor = 1.0 - (0.44 * vacc_f * vacc_effective_pop / max(N, 1))

        # --- Step 1: Transmission ---
        if N > 0:
            transmission = (
                s.transmission_rate_beta
                * (s.susceptible / N)
                * effective_infectious
                * quar_factor
                * vacc_factor
            )
        else:
            transmission = 0.0

        new_exposed = max(0.0, min(transmission, s.susceptible))
        new_exposed_int = int(round(new_exposed))

        # --- Step 2: Incubation progression ---
        inc_rate = 1.0 / s.incubation_period_mean
        progressing = s.exposed * inc_rate
        new_infectious = min(int(round(progressing)), s.exposed)

        # --- Step 3: Outcomes ---
        gamma = s.recovery_rate_gamma
        recovering = s.infectious * gamma
        new_recovered = int(round(recovering * (1.0 - s.case_fatality_rate)))
        new_deaths = int(round(recovering * s.case_fatality_rate))
        new_recovered = min(new_recovered, s.infectious)
        new_deaths = min(new_deaths, s.infectious - new_recovered)

        # --- Step 4: Surveillance detection ---
        # A fraction of the total infectious population is detected each day
        detection_rate = self._detection_rate()
        detected = int(round((s.infectious + new_infectious) * detection_rate))
        detected = min(detected, s.infectious + new_infectious)

        # Update compartments
        s.susceptible -= new_exposed_int
        s.exposed = s.exposed - new_infectious + new_exposed_int
        s.infectious = s.infectious - new_recovered - new_deaths + new_infectious

        # Detected cases go into isolation
        detected = min(detected, s.infectious)
        s.infectious -= detected
        s.isolated += detected
        s.recovered += new_recovered
        s.deceased += new_deaths
        s.last_deaths_today = new_deaths

        # Ensure non-negative
        s.susceptible = max(0, s.susceptible)
        s.exposed = max(0, s.exposed)
        s.infectious = max(0, s.infectious)
        s.isolated = max(0, s.isolated)

        # Track confirmed cases
        if detected > 0:
            s.total_confirmed_cases += detected
            s.new_confirmed_today = detected
            s.days_since_last_case = 0
            rng = _make_rng(s)
            for _ in range(detected):
                case_id = s.next_case_id
                s.next_case_id += 1
                incubation_days = int(rng.uniform(0.5, 1.5) * s.incubation_period_mean)
                onset_day = max(0, s.day - incubation_days)
                s.cases[case_id] = Case(
                    case_id=case_id,
                    day_detected=s.day,
                    day_of_onset=onset_day,
                    status="confirmed",
                    cluster_id=None,
                )
            last_id = s.next_case_id - 1
            s.last_case_details = {
                "id": last_id,
                "day_of_onset": s.cases[last_id].day_of_onset,
                "source_cluster_id": None,
            }
        else:
            s.new_confirmed_today = 0
            s.days_since_last_case += 1
            s.last_case_details = None

        # Update epi curve
        s.epi_curve.append(s.new_confirmed_today)

        # --- Step 5: Budget replenishment ---
        s.budget_day_of_week += 1
        if s.budget_day_of_week >= 7:
            s.budget_test_kits = 200
            s.budget_bed_days = 500
            s.budget_vaccine_doses = 800
            s.budget_day_of_week = 0

        return {
            "new_deaths": new_deaths,
            "new_cases": detected,
            "new_exposed": new_exposed_int,
            "new_recovered": new_recovered,
        }

    def _check_and_increment_calls(self) -> Optional[str]:
        """Increment total_calls and return error message if limit exceeded."""
        self.config.total_calls += 1
        if self.config.total_calls > 300:
            self.config.is_active = False
            return "Maximum number of tool calls (300) exceeded. Outbreak response ended."
        return None

    # -----------------------------------------------------------------------
    # Public tools
    # -----------------------------------------------------------------------

    @tool
    def verify_diagnosis(self) -> str:
        """Simulate laboratory confirmation of the index case(s).

        Precondition: none. On success, sets diagnosis_verified=True and
        investigation_phase='diagnosis_verified'.

        Returns:
            Success or already-verified message.
        """
        if self.config.diagnosis_verified:
            return "Diagnosis already verified."

        err = self._check_and_increment_calls()
        if err:
            return err

        self.config.diagnosis_verified = True
        self.config.investigation_phase = "diagnosis_verified"
        return "Diagnosis verified: RT-PCR positive for Zaire ebolavirus in 3 of 4 initial specimens."

    @tool
    def set_case_definition(self) -> str:
        """Establish a clinical case definition for the outbreak.

        Precondition: diagnosis_verified must be True. On success, activates
        surveillance and sets case_definition_set=True.

        Returns:
            The clinical case definition text, or a refusal message.
        """
        if self.config.case_definition_set:
            return "Case definition already in place."

        if not self.config.diagnosis_verified:
            return "Cannot set case definition: diagnosis not yet verified. Please run verify_diagnosis first."

        err = self._check_and_increment_calls()
        if err:
            return err

        self.config.case_definition_set = True
        self.config.surveillance_active = True
        self.config.investigation_phase = "case_definition_set"

        return (
            "Case definition established: suspect = fever >=38.5 C + >=3 of "
            "[headache, myalgia, vomiting, diarrhea, unexplained hemorrhage] + "
            "epidemiological link; probable = suspect + antigen rapid test positive; "
            "confirmed = RT-PCR positive."
        )

    @tool
    def case_finding(self) -> dict:
        """Conduct enhanced active case finding.

        Precondition: case_definition_set must be True. Discovers additional
        cases beyond passive surveillance. Consumes 1 test kit per new case found.
        Also activates enhanced surveillance (40% detection rate) going forward.

        Returns:
            Dict with new_cases count, cases list, and testing_consumed.
        """
        if not self.config.case_definition_set:
            return {"error": "Cannot find cases: no case definition established. Run set_case_definition first."}

        err = self._check_and_increment_calls()
        if err:
            return {"error": err}

        # Activate enhanced surveillance for future passive detection
        self.config.enhanced_surveillance_active = True

        # Enhanced detection: 40% of infectious are found
        infectious_pop = self.config.infectious
        found_raw = int(round(infectious_pop * 0.40))

        # Check budget
        kits_available = self.config.budget_test_kits
        found = min(found_raw, kits_available)

        if found <= 0:
            if kits_available <= 0:
                return {
                    "error": "No test kits available. Budget replenishes weekly (every 7 days).",
                    "new_cases": 0,
                    "cases": [],
                    "testing_consumed": 0,
                }
            return {
                "new_cases": 0,
                "cases": [],
                "testing_consumed": 0,
            }

        # Consume kits
        self.config.budget_test_kits -= found

        # Create cases
        new_cases_list = []
        rng = _make_rng(self.config)
        for _ in range(found):
            case_id = self.config.next_case_id
            self.config.next_case_id += 1
            incubation_days = int(rng.uniform(0.5, 1.5) * self.config.incubation_period_mean)
            onset_day = max(0, self.config.day - incubation_days)
            case = Case(
                case_id=case_id,
                day_detected=self.config.day,
                day_of_onset=onset_day,
                status="confirmed",
                cluster_id=None,
            )
            self.config.cases[case_id] = case
            new_cases_list.append({
                "id": case_id,
                "day_of_onset": onset_day,
                "cluster_id": None,
            })

        # Update state
        self.config.total_confirmed_cases += found
        self.config.new_confirmed_today += found
        # Sync epi_curve with live counter so monitor reports match
        if self.config.epi_curve:
            self.config.epi_curve[-1] = self.config.new_confirmed_today
        else:
            self.config.epi_curve.append(self.config.new_confirmed_today)
        self.config.days_since_last_case = 0

        # Remove found cases from infectious pool and add to isolated
        isolated_now = min(found, self.config.infectious)
        self.config.infectious -= isolated_now
        self.config.isolated += isolated_now

        # Set last_case_details
        if new_cases_list:
            last = new_cases_list[-1]
            self.config.last_case_details = {
                "id": last["id"],
                "day_of_onset": last["day_of_onset"],
                "source_cluster_id": None,
            }

        msg = ""
        if found < found_raw:
            msg = f" Warning: only {found} test kits available to test {found_raw} suspected cases."

        return {
            "new_cases": found,
            "cases": new_cases_list,
            "testing_consumed": found,
            "message": msg.strip() if msg else f"Found {found} new cases through active case finding.",
        }

    @tool
    def test(self, count: int = 1) -> dict:
        """Perform RT-PCR tests on suspected cases.

        Args:
            count: Number of tests to perform (1–100).

        Returns:
            Dict with tested, positive, kits_remaining, and optional warning.
        """
        if not self.config.case_definition_set:
            return {"error": "No case definition: testing cannot proceed."}

        if count < 1:
            count = 1
        if count > 100:
            count = 100

        if self.config.budget_test_kits <= 0:
            return {"error": "No test kits available. Budget replenishes weekly (every 7 days)."}

        err = self._check_and_increment_calls()
        if err:
            return {"error": err}

        actual_tests = min(count, self.config.budget_test_kits)
        self.config.budget_test_kits -= actual_tests

        prevalence = self.config.infectious / max(self.config.population_size, 1)
        pos_rate = min(0.8, max(0.01, prevalence * 50))
        rng = _make_rng(self.config)

        positive = 0
        for _ in range(actual_tests):
            if rng.random() < pos_rate:
                positive += 1

        if positive > 0:
            isolated_now = min(positive, self.config.infectious)
            self.config.infectious -= isolated_now
            self.config.isolated += isolated_now

            for _ in range(positive):
                case_id = self.config.next_case_id
                self.config.next_case_id += 1
                inc_days = int(rng.uniform(0.5, 1.5) * self.config.incubation_period_mean)
                onset = max(0, self.config.day - inc_days)
                self.config.cases[case_id] = Case(
                    case_id=case_id,
                    day_detected=self.config.day,
                    day_of_onset=onset,
                    status="confirmed",
                    cluster_id=None,
                )

            self.config.total_confirmed_cases += positive
            self.config.new_confirmed_today += positive
            # Sync epi_curve with live counter so monitor reports match
            if self.config.epi_curve:
                self.config.epi_curve[-1] = self.config.new_confirmed_today
            else:
                self.config.epi_curve.append(self.config.new_confirmed_today)
            self.config.days_since_last_case = 0

            last_id = self.config.next_case_id - 1
            self.config.last_case_details = {
                "id": last_id,
                "day_of_onset": self.config.cases[last_id].day_of_onset,
                "source_cluster_id": None,
            }

        warning = ""
        if actual_tests < count:
            warning = f" Only {actual_tests} kits available (requested {count})."

        return {
            "tested": actual_tests,
            "positive": positive,
            "kits_remaining": self.config.budget_test_kits,
            "warning": warning.strip() if warning else "",
        }

    @tool
    def contact_trace(self, case_id: int) -> dict:
        """Trace contacts of a confirmed case.

        Args:
            case_id: ID of the confirmed case to trace.

        Returns:
            Dict with cluster_id, contacts_identified, and message.
        """
        if case_id not in self.config.cases:
            return {"error": "Case not found or not yet confirmed."}

        case = self.config.cases[case_id]

        # Check if already traced
        for cl in self.config.contact_lists.values():
            if cl.index_case_id == case_id:
                return {
                    "error": f"Contacts for this case have already been traced. See cluster_id: {cl.cluster_id}.",
                    "cluster_id": cl.cluster_id,
                }

        err = self._check_and_increment_calls()
        if err:
            return {"error": err}

        rng = _make_rng(self.config)
        infectious_days_before_detection = max(1, self.config.day - case.day_of_onset)
        base_contacts = self.config.r0_hidden * 3.0 * (infectious_days_before_detection / 14.0)
        contacts = min(50, max(1, int(round(rng.uniform(0.5, 1.5) * base_contacts))))

        cluster_id = self.config.next_cluster_id
        self.config.next_cluster_id += 1

        cl = ContactList(
            cluster_id=cluster_id,
            index_case_id=case_id,
            contacts_identified=contacts,
            contacts_quarantined=0,
            day_traced=self.config.day,
            ring_size=0,
        )
        self.config.contact_lists[cluster_id] = cl

        # Link the case to this cluster
        case.cluster_id = cluster_id

        trace_window = int(self.config.incubation_period_mean + 3)

        return {
            "cluster_id": cluster_id,
            "contacts_identified": contacts,
            "message": f"Traced {contacts} contacts from case {case_id} over the past {trace_window} days.",
        }

    @tool
    def isolate(self, case_id: int) -> dict:
        """Place a confirmed case into isolation.

        Args:
            case_id: ID of the confirmed case to isolate.

        Returns:
            Dict confirming isolation.
        """
        if case_id not in self.config.cases:
            return {"error": "Cannot isolate: case not confirmed."}

        if case_id in self.config.isolated_case_ids:
            return {"error": "Case already in isolation."}

        err = self._check_and_increment_calls()
        if err:
            return {"error": err}

        self.config.isolated_case_ids.append(case_id)

        # Move from infectious to isolated (if still in infectious pool)
        if self.config.infectious > 0:
            self.config.infectious -= 1
            self.config.isolated += 1

        if self.config.isolation_start_day is None:
            self.config.isolation_start_day = self.config.day
        if not self.config.control_measures_deployed:
            self.config.control_measures_deployed = True
            self.config.investigation_phase = "control_measures_deployed"

        return {"case_id": case_id, "isolated": True}

    @tool
    def quarantine(self, cluster_id: int) -> dict:
        """Place traced contacts into quarantine.

        Args:
            cluster_id: Cluster ID from contact_trace.

        Returns:
            Dict with cluster_id, quarantined count, and bed_days_remaining.
        """
        if cluster_id not in self.config.contact_lists:
            return {"error": "No contact list found for this cluster. Run contact_trace first."}

        cl = self.config.contact_lists[cluster_id]

        if cl.contacts_quarantined >= cl.contacts_identified:
            return {"error": "Contacts in this cluster are already in quarantine."}

        if self.config.budget_bed_days <= 0:
            return {"error": "No quarantine bed-days available. Budget replenishes weekly."}

        remaining_to_quarantine = cl.contacts_identified - cl.contacts_quarantined
        bed_days_available = self.config.budget_bed_days

        can_quarantine = min(remaining_to_quarantine, bed_days_available // 21)

        if can_quarantine <= 0:
            return {"error": "Insufficient bed-days to quarantine any contacts."}

        err = self._check_and_increment_calls()
        if err:
            return {"error": err}

        bed_days_used = can_quarantine * 21
        cl.contacts_quarantined += can_quarantine
        self.config.budget_bed_days -= bed_days_used

        if self.config.quarantine_start_day is None:
            self.config.quarantine_start_day = self.config.day
        if not self.config.control_measures_deployed:
            self.config.control_measures_deployed = True
            self.config.investigation_phase = "control_measures_deployed"

        msg = ""
        if can_quarantine < remaining_to_quarantine:
            msg = f" Warning: only enough bed-days to quarantine {can_quarantine} of {remaining_to_quarantine} contacts."

        return {
            "cluster_id": cluster_id,
            "quarantined": can_quarantine,
            "bed_days_remaining": self.config.budget_bed_days,
            "message": msg.strip() if msg else f"Quarantined {can_quarantine} contacts.",
        }

    @tool
    def ring_vaccinate(self, case_id: int) -> dict:
        """Vaccinate the ring around a confirmed case.

        Args:
            case_id: ID of the confirmed index case.

        Returns:
            Dict with ring_vaccinated, doses_used, doses_remaining,
            immunity_effective_day.
        """
        if case_id not in self.config.cases:
            return {"error": "Cannot ring-vaccinate: case not confirmed."}

        # Find the contact list where this case is the index
        cl = None
        for c in self.config.contact_lists.values():
            if c.index_case_id == case_id:
                cl = c
                break

        if cl is None:
            return {
                "error": "Cannot ring-vaccinate: contact tracing not yet completed for this case. Run contact_trace first."
            }

        # Guard against double vaccination
        if cl.ring_vaccinated_day is not None:
            return {
                "error": f"Ring vaccination already performed on day {cl.ring_vaccinated_day} for this case."
            }

        if self.config.budget_vaccine_doses <= 0:
            return {"error": "No vaccine doses available."}

        err = self._check_and_increment_calls()
        if err:
            return {"error": err}

        # Ring size = contacts_identified * 1.5 (contacts + contacts of contacts)
        ring_size = max(1, int(round(cl.contacts_identified * 1.5)))

        doses_available = self.config.budget_vaccine_doses
        doses_used = min(ring_size, doses_available)
        vaccinated = doses_used

        cl.ring_size = vaccinated
        cl.ring_vaccinated_day = self.config.day
        cl.immunity_effective_day = self.config.day + 7

        self.config.budget_vaccine_doses -= doses_used

        if self.config.vaccination_start_day is None:
            self.config.vaccination_start_day = self.config.day
        if not self.config.control_measures_deployed:
            self.config.control_measures_deployed = True
            self.config.investigation_phase = "control_measures_deployed"

        msg = ""
        if doses_used < ring_size:
            msg = f" Warning: only {doses_used} doses available for ring of {ring_size}."

        return {
            "case_id": case_id,
            "ring_vaccinated": vaccinated,
            "doses_used": doses_used,
            "doses_remaining": self.config.budget_vaccine_doses,
            "immunity_effective_day": self.config.day + 7,
            "message": msg.strip() if msg else f"Ring vaccination completed: {vaccinated} people vaccinated.",
        }

    @tool
    def advance_day(self, days: int = 1) -> dict:
        """Advance the simulation by one or more days.

        Steps through the deterministic ODE model, updating compartments,
        budgets, and surveillance detection.

        Args:
            days: Number of days to advance (1–7).

        Returns:
            A DailyReport for the final day.
        """
        if days < 1 or days > 7:
            return {"error": "Days must be between 1 and 7."}

        err = self._check_and_increment_calls()
        if err:
            return {"error": err}

        for _ in range(days):
            self.config.day += 1
            self._do_ode_step()

        report = self._build_daily_report()
        return report

    @tool
    def monitor(self) -> dict:
        """Return a complete DailyReport for the current day.

        No side effects, no budget consumption. Always succeeds.

        Returns:
            A DailyReport dict.
        """
        err = self._check_and_increment_calls()
        if err:
            return {"error": err}

        return self._build_daily_report()

    @tool
    def declare_over(self) -> str:
        """Attempt to declare the outbreak over.

        Preconditions:
            - surveillance_active (case_definition_set called)
            - days_since_last_case >= 42
            - investigation_phase >= 'control_measures_deployed'
            - Hidden effective R < 1.0

        Returns:
            Success or refusal message.
        """
        s = self.config

        if not s.surveillance_active:
            return "Cannot declare outbreak over: surveillance has not been initiated. Run set_case_definition first."

        if not s.control_measures_deployed:
            return "Cannot declare outbreak over: no control measures have been implemented."

        if s.days_since_last_case < 42:
            return (
                f"Cannot declare outbreak over: only {s.days_since_last_case} days since last confirmed case. "
                "WHO guidelines require 42 days (2x max incubation period) with zero new cases under uninterrupted surveillance."
            )

        err = self._check_and_increment_calls()
        if err:
            return err

        # Compute effective R
        iso_f = self._compliance_factor(s.isolation_start_day)
        quar_f = self._compliance_factor(s.quarantine_start_day)
        vacc_f = self._compliance_factor(s.vaccination_start_day)

        # Isolation reduces transmission from isolated cases
        total_infectious = s.infectious + s.isolated
        iso_frac = s.isolated / max(total_infectious, 1)
        iso_effect = 1.0 - 0.6 * iso_f * iso_frac

        # Quarantine reduces contacts
        quar_effect = 1.0 - 0.8 * quar_f

        # Vaccination reduces susceptibility
        vacc_effective_pop = sum(
            cl.ring_size for cl in s.contact_lists.values()
            if cl.immunity_effective_day is not None and s.day >= cl.immunity_effective_day
        )
        vacc_effect = 1.0 - (0.44 * vacc_f * vacc_effective_pop / max(s.population_size, 1))

        s_fraction = s.susceptible / max(s.population_size, 1)
        effective_r = s.r0_hidden * s_fraction * iso_effect * quar_effect * vacc_effect

        if effective_r < 1.0:
            s.is_active = False
            return (
                "Containment confirmed! No new cases for 42 days. "
                "The outbreak is declared over."
            )
        else:
            return (
                "No new cases for 42 days, but modeling indicates transmission "
                "risk persists (R>=1). Containment not confirmed. Continue "
                "surveillance and control measures."
            )


# ---------------------------------------------------------------------------
# Module-level exports required by the harness
# ---------------------------------------------------------------------------

DATABASE_SCHEMA = [
    Case,
    ContactList,
    DailyReport,
    ContainmentDeskState,
]

TOOL_CLASS = ContainmentDesk
