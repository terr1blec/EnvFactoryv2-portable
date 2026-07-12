from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Any

from src.utils.decorator import tool


# ============================================================
# Database Schema – Pydantic v2 models
# ============================================================

class Case(BaseModel):
    """A single confirmed case detected during the outbreak."""
    case_id: int = Field(..., ge=0, description="Unique auto-increment identifier")
    day_detected: int = Field(..., ge=0, description="Day this case was confirmed")
    day_of_onset: int = Field(..., ge=0, description="Approximate day symptoms began")
    status: str = Field(default="confirmed", description="Always 'confirmed' after detection")
    cluster_id: Optional[int] = Field(default=None, description="Transmission cluster ID if linked via contact tracing")
    isolated: bool = Field(default=False, description="Whether this case has been placed in isolation")
    contact_traced: bool = Field(default=False, description="Whether contact tracing has been performed on this case")


class ContactList(BaseModel):
    """A contact-tracing record for a transmission cluster."""
    cluster_id: int = Field(..., ge=0, description="Auto-increment cluster ID")
    index_case_id: int = Field(..., ge=0, description="The confirmed case around which tracing was done")
    contacts_identified: int = Field(..., ge=0, description="Number of contacts traced")
    contacts_quarantined: int = Field(default=0, ge=0, description="How many contacts placed in quarantine")
    day_traced: int = Field(..., ge=0, description="Day on which contact_trace was called")
    ring_size: int = Field(default=0, ge=0, description="Size of ring vaccinated, if ring_vaccinate was called")
    ring_vaccinated: bool = Field(default=False, description="Whether ring vaccination has been performed")
    immunity_effective_day: Optional[int] = Field(default=None, description="Day on which vaccine immunity becomes effective")


class ContainmentDeskState(BaseModel):
    """Top-level state model holding the full outbreak simulation state."""
    # -- Core simulation --
    day: int = Field(default=0, ge=0, description="Current simulation day, starting at 0")
    is_active: bool = Field(default=True, description="True until declare_over succeeds or total_calls exceeds 300")
    total_calls: int = Field(default=0, ge=0, description="Total tool calls made since episode start")
    population_size: int = Field(default=100000, ge=0, description="Fixed population size")

    # -- SEIR compartments --
    susceptible: int = Field(default=99850, ge=0, description="Current susceptible individuals")
    exposed: int = Field(default=0, ge=0, description="Individuals in incubation (infected, not yet infectious)")
    infectious: int = Field(default=0, ge=0, description="Symptomatic infectious individuals in the community")
    isolated: int = Field(default=0, ge=0, description="Confirmed cases currently in isolation")
    recovered: int = Field(default=0, ge=0, description="Immune survivors")
    deceased: int = Field(default=0, ge=0, description="Cumulative deaths")

    # -- Confirmed cases --
    total_confirmed_cases: int = Field(default=0, ge=0, description="Cumulative confirmed cases since day 0")
    new_confirmed_today: int = Field(default=0, ge=0, description="Confirmed cases detected on the current day")
    days_since_last_case: int = Field(default=0, ge=0, description="Days since last confirmed case was detected")

    # -- Workflow gates --
    surveillance_active: bool = Field(default=False, description="True once set_case_definition is called")
    case_definition_set: bool = Field(default=False, description="True once set_case_definition succeeds")
    diagnosis_verified: bool = Field(default=False, description="True once verify_diagnosis succeeds")
    investigation_phase: str = Field(default="initial", description="One of: initial, diagnosis_verified, case_definition_set, control_measures_deployed, surveillance")

    # -- Budget --
    budget_test_kits: int = Field(default=200, ge=0, description="RT-PCR test kits available this week")
    budget_bed_days: int = Field(default=500, ge=0, description="Quarantine bed-days available this week")
    budget_vaccine_doses: int = Field(default=800, ge=0, description="Vaccine doses available this week")
    budget_day_of_week: int = Field(default=0, ge=0, description="Day counter since last budget replenishment")

    # -- Daily stats --
    deaths_today: int = Field(default=0, ge=0, description="Deaths occurring on the current simulation day")

    # -- Last case details --
    last_case_details: Optional[dict] = Field(default=None, description="Details of the last confirmed case detected today, or null")

    # -- Hidden pathogen parameters (never returned by any tool) --
    incubation_period_mean: float = Field(default=9.0, ge=6.0, le=12.0, exclude=True, description="Hidden: mean incubation period in days")
    transmission_rate_beta: float = Field(default=0.18, ge=0.0, exclude=True, description="Hidden: per-capita transmission rate")
    recovery_rate_gamma: float = Field(default=1.0/14.0, ge=0.0, exclude=True, description="Hidden: rate of recovery/death (1/14 per day)")
    case_fatality_rate: float = Field(default=0.6, ge=0.5, le=0.7, exclude=True, description="Hidden: proportion of infectious who die")

    # -- Internal counters --
    next_case_id: int = Field(default=1, ge=1, description="Auto-increment counter for case IDs")
    next_cluster_id: int = Field(default=1, ge=1, description="Auto-increment counter for cluster IDs")

    # -- Data stores --
    cases: Dict[int, Case] = Field(default={}, description="All confirmed cases, keyed by case_id")
    contact_lists: Dict[int, ContactList] = Field(default={}, description="Contact tracing records, keyed by cluster_id")
    epi_curve: List[int] = Field(default=[], description="New confirmed cases per day (rolling history for last 30 days)")

    # -- Intervention deployment tracking --
    isolation_deployed_day: Optional[int] = Field(default=None, description="Day isolation was first deployed")
    quarantine_deployed_day: Optional[int] = Field(default=None, description="Day quarantine was first deployed")
    vaccination_deployed_day: Optional[int] = Field(default=None, description="Day ring vaccination was first deployed")

    # -- Outbreak seeding --
    outbreak_seeded: bool = Field(default=False, description="Whether the initial outbreak has been seeded")

    # -- Control measures deployed (for declare_over precondition) --
    control_measures_deployed: bool = Field(default=False, description="At least one control measure has been deployed")

    # -- Enhanced surveillance flag --
    enhanced_surveillance: bool = Field(default=False, description="True once case_finding has been called to boost detection")

    # -- Quarantined count (for reporting) --
    quarantined_count: int = Field(default=0, ge=0, description="Currently quarantined individuals")




DATABASE_SCHEMA = [Case, ContactList, ContainmentDeskState]


# ============================================================
# Environment Class – ContainmentDesk
# ============================================================

class ContainmentDesk:
    """A public-health outbreak command center simulation.

    The agent manages a single Ebolavirus outbreak in a population of 100,000,
    following the canonical CDC outbreak-investigation workflow.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = ContainmentDeskState(**config)

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _compliance_status(self, deployed_day: Optional[int], ramp_days: int = 5) -> str:
        """Return 'none', 'ramping_up', or 'full_effect' for an intervention."""
        if deployed_day is None:
            return "none"
        days_active = self.config.day - deployed_day
        if days_active >= ramp_days:
            return "full_effect"
        return "ramping_up"

    def _isolation_ramp_factor(self) -> float:
        """Return the current isolation effect multiplier (0.0 to 0.6)."""
        d = self.config.isolation_deployed_day
        if d is None:
            return 0.0
        days_active = self.config.day - d
        if days_active >= 5:
            return 0.6
        return 0.6 * (days_active / 5.0)

    def _quarantine_ramp_factor(self) -> float:
        """Return the current quarantine transmission multiplier (1.0 = no effect, 0.2 = full effect)."""
        d = self.config.quarantine_deployed_day
        if d is None:
            return 1.0
        days_active = self.config.day - d
        if days_active >= 5:
            return 0.2  # 80% reduction
        return 1.0 - 0.8 * (days_active / 5.0)

    def _vaccination_ramp_factor(self) -> float:
        """Return the current vaccination transmission multiplier (1.0 = no effect, 0.56 = full effect)."""
        d = self.config.vaccination_deployed_day
        if d is None:
            return 1.0
        days_since = self.config.day - d
        # 7-day delay for immunity, then 5-day ramp
        if days_since < 7:
            return 1.0  # No effect yet
        ramp_days = days_since - 7
        if ramp_days >= 5:
            return 0.56  # 1 - 0.44 = 0.56
        return 1.0 - 0.44 * (ramp_days / 5.0)

    def _detection_rate(self) -> float:
        """Return the current surveillance detection rate."""
        if not self.config.surveillance_active:
            return 0.0
        if self.config.enhanced_surveillance:
            return 0.40
        return 0.15

    def _daily_report_from_state(self) -> dict:
        """Build a DailyReport dict from the current state without side effects."""
        iso_status = self._compliance_status(self.config.isolation_deployed_day)
        qua_status = self._compliance_status(self.config.quarantine_deployed_day)
        vac_status = self._compliance_status(self.config.vaccination_deployed_day)

        # Build epi_curve: last 30 days, pad with zeros if not enough history
        curve = list(self.config.epi_curve)
        if len(curve) < 30:
            curve = [0] * (30 - len(curve)) + curve
        else:
            curve = curve[-30:]

        return {
            "day": self.config.day,
            "new_confirmed_cases": self.config.new_confirmed_today,
            "cumulative_confirmed": self.config.total_confirmed_cases,
            "active_infectious": self.config.infectious,
            "isolated_count": self.config.isolated,
            "quarantined_count": self.config.quarantined_count,
            "deaths_today": self.config.deaths_today,
            "cumulative_deaths": self.config.deceased,
            "compliance_isolation": iso_status,
            "compliance_quarantine": qua_status,
            "compliance_vaccination": vac_status,
            "days_since_last_case": self.config.days_since_last_case,
            "investigation_phase": self.config.investigation_phase,
            "budget_remaining": {
                "test_kits": self.config.budget_test_kits,
                "bed_days": self.config.budget_bed_days,
                "vaccine_doses": self.config.budget_vaccine_doses
            },
            "epi_curve": curve
        }

    def _seed_outbreak(self):
        """Seed the initial outbreak on the first advance_day call."""
        if not self.config.outbreak_seeded:
            # 150 individuals become exposed
            seed = 150
            self.config.susceptible -= seed
            self.config.exposed += seed
            self.config.outbreak_seeded = True

    def _step_day(self) -> dict:
        """Execute one day of the ODE simulation and return daily stats.

        Returns a dict with deaths_today and other daily metrics.
        """
        day = self.config.day

        # --- 1. Calculate intervention effects ---
        isolation_effect = self._isolation_ramp_factor()
        quarantine_effect = self._quarantine_ramp_factor()
        vaccination_effect = self._vaccination_ramp_factor()

        # --- 2. Transmission (new exposures) ---
        N = self.config.population_size
        if N == 0:
            N = 1  # avoid division by zero
        S = self.config.susceptible
        I_community = self.config.infectious
        I_isolated = self.config.isolated
        beta = self.config.transmission_rate_beta

        effective_infectious = I_community + (1.0 - isolation_effect) * I_isolated
        new_exposures = int(beta * (S / N) * effective_infectious * quarantine_effect * vaccination_effect)
        new_exposures = min(new_exposures, S)
        self.config.susceptible -= new_exposures
        self.config.exposed += new_exposures

        # --- 3. Incubation progression ---
        inc_period = self.config.incubation_period_mean
        progressing = int(self.config.exposed * (1.0 / inc_period))
        progressing = min(progressing, self.config.exposed)
        self.config.exposed -= progressing
        self.config.infectious += progressing

        # --- 4. Outcomes (recovery / death) ---
        gamma = self.config.recovery_rate_gamma
        outcomes = int(self.config.infectious * gamma)
        outcomes = min(outcomes, self.config.infectious)
        cfr = self.config.case_fatality_rate
        deaths = int(outcomes * cfr)
        recovers = outcomes - deaths
        self.config.infectious -= outcomes
        self.config.deceased += deaths
        self.config.recovered += recovers
        self.config.deaths_today = deaths

        # --- 5. Surveillance detection ---
        new_detected = 0
        if self.config.surveillance_active:
            detection_rate = self._detection_rate()
            detected = int(progressing * detection_rate)
            detected = min(detected, self.config.infectious + detected)  # can't detect more than exist

            for _ in range(detected):
                case_id = self.config.next_case_id
                self.config.next_case_id += 1
                day_of_onset = max(0, day - int(inc_period))
                case = Case(
                    case_id=case_id,
                    day_detected=day,
                    day_of_onset=day_of_onset,
                )
                self.config.cases[case_id] = case
                self.config.total_confirmed_cases += 1
                new_detected += 1

            if new_detected > 0:
                last_id = self.config.next_case_id - 1
                last_case = self.config.cases[last_id]
                self.config.last_case_details = {
                    "id": last_id,
                    "day_of_onset": last_case.day_of_onset,
                    "source_cluster_id": None
                }
                self.config.days_since_last_case = 0
            else:
                self.config.days_since_last_case += 1
        else:
            self.config.days_since_last_case += 1

        # --- 6. Update epi curve ---
        self.config.epi_curve.append(new_detected)
        self.config.new_confirmed_today = new_detected

        # --- 7. Budget replenishment ---
        self.config.budget_day_of_week += 1
        if self.config.budget_day_of_week >= 7:
            self.config.budget_test_kits = 200
            self.config.budget_bed_days = 500
            self.config.budget_vaccine_doses = 800
            self.config.budget_day_of_week = 0

        return {
            "deaths_today": self.config.deaths_today,
            "new_cases": new_detected
        }

    # ------------------------------------------------------------------
    # Agent tools
    # ------------------------------------------------------------------

    @tool
    def verify_diagnosis(self) -> str:
        """Simulate laboratory confirmation of the index case(s).

        Args:
            none

        Returns:
            A message indicating success or that diagnosis is already verified.
        """
        if not self.config.is_active:
            return "Episode is no longer active."
        if self.config.total_calls >= 300:
            self.config.is_active = False
            return "Episode has exceeded the maximum number of tool calls (300). The outbreak response is terminated."

        if self.config.diagnosis_verified:
            return "Diagnosis already verified."

        self.config.total_calls += 1
        self.config.diagnosis_verified = True
        self.config.investigation_phase = "diagnosis_verified"
        return "Diagnosis verified: RT-PCR positive for Zaire ebolavirus in 3 of 4 initial specimens."

    @tool
    def set_case_definition(self) -> str:
        """Establish a clinical case definition and activate surveillance.

        Args:
            none

        Returns:
            The case definition text, or an error message if preconditions are not met.
        """
        if not self.config.is_active:
            return "Episode is no longer active."
        if self.config.total_calls >= 300:
            self.config.is_active = False
            return "Episode has exceeded the maximum number of tool calls (300). The outbreak response is terminated."

        if not self.config.diagnosis_verified:
            return "Cannot set case definition: diagnosis not yet verified. Please run verify_diagnosis first."

        if self.config.case_definition_set:
            return "Case definition already in place."

        self.config.total_calls += 1
        self.config.case_definition_set = True
        self.config.surveillance_active = True
        self.config.investigation_phase = "case_definition_set"
        return (
            "Case definition established: suspect = fever >=38.5C + >=3 of "
            "[headache, myalgia, vomiting, diarrhea, unexplained hemorrhage] + "
            "epidemiological link; probable = suspect + antigen rapid test positive; "
            "confirmed = RT-PCR positive."
        )

    @tool
    def case_finding(self) -> dict:
        """Conduct active case finding (enhanced surveillance).

        Discovers additional confirmed cases beyond passive surveillance.
        Consumes 1 test kit per case found.

        Args:
            none

        Returns:
            A dict with new_cases count, cases line listing, and testing_consumed.
        """
        if not self.config.is_active:
            return {"error": "Episode is no longer active."}
        if self.config.total_calls >= 300:
            self.config.is_active = False
            return {"error": "Episode has exceeded the maximum number of tool calls (300). The outbreak response is terminated."}

        if not self.config.case_definition_set:
            return {"error": "Cannot find cases: no case definition established. Run set_case_definition first."}

        self.config.total_calls += 1

        # Activate enhanced surveillance and advance to surveillance phase
        self.config.enhanced_surveillance = True
        if self.config.investigation_phase == "case_definition_set":
            self.config.investigation_phase = "surveillance"

        # Determine how many cases we can detect now from the infectious pool
        # Detection rate for active case finding on current infectious
        available_kits = self.config.budget_test_kits
        if available_kits <= 0:
            return {
                "new_cases": 0,
                "cases": [],
                "testing_consumed": 0,
                "warning": "No test kits available. Budget replenishes weekly."
            }

        # Detect from current infectious (those not already detected)
        # Use a deterministic formula based on infectious count and a fraction
        max_detectable = int(self.config.infectious * 0.40)
        max_detectable = min(max_detectable, available_kits)

        new_cases_list = []
        for _ in range(max_detectable):
            case_id = self.config.next_case_id
            self.config.next_case_id += 1
            day_of_onset = max(0, self.config.day - int(self.config.incubation_period_mean))
            case = Case(
                case_id=case_id,
                day_detected=self.config.day,
                day_of_onset=day_of_onset,
            )
            self.config.cases[case_id] = case
            self.config.total_confirmed_cases += 1
            new_cases_list.append({
                "id": case_id,
                "day_of_onset": day_of_onset,
                "cluster_id": None
            })

        # Consume kits
        kits_used = len(new_cases_list)
        self.config.budget_test_kits -= kits_used

        # Update last case details and days_since_last_case
        if new_cases_list:
            last_entry = new_cases_list[-1]
            self.config.last_case_details = {
                "id": last_entry["id"],
                "day_of_onset": last_entry["day_of_onset"],
                "source_cluster_id": None
            }
            self.config.days_since_last_case = 0
            self.config.new_confirmed_today += len(new_cases_list)

        # Update epi curve for today (add to the last entry or create a new one)
        if self.config.epi_curve:
            self.config.epi_curve[-1] += len(new_cases_list)
        else:
            self.config.epi_curve.append(len(new_cases_list))

        result = {
            "new_cases": len(new_cases_list),
            "cases": new_cases_list,
            "testing_consumed": kits_used,
            "kits_remaining": self.config.budget_test_kits
        }
        if kits_used < max_detectable and available_kits < int(self.config.infectious * 0.40):
            result["warning"] = "Insufficient test kits; found only as many cases as kits allowed."

        return result

    @tool
    def test(self, count: int = 1) -> dict:
        """Perform RT-PCR tests on suspected cases from the community.

        Args:
            count: Number of tests to perform (1–100, default 1).

        Returns:
            A dict with tested count, positive count, and kits_remaining.
        """
        if not self.config.is_active:
            return {"error": "Episode is no longer active."}
        if self.config.total_calls >= 300:
            self.config.is_active = False
            return {"error": "Episode has exceeded the maximum number of tool calls (300). The outbreak response is terminated."}

        if not self.config.case_definition_set:
            return {"error": "No case definition: testing cannot proceed. Run set_case_definition first."}

        if count < 1 or count > 100:
            return {"error": "Count must be between 1 and 100."}

        self.config.total_calls += 1
        available_kits = self.config.budget_test_kits
        if available_kits <= 0:
            return {
                "tested": 0,
                "positive": 0,
                "kits_remaining": 0,
                "warning": "No test kits available. Budget replenishes weekly (every 7 days)."
            }

        tests_to_run = min(count, available_kits)

        # Positivity rate based on hidden prevalence
        N = self.config.population_size
        if N == 0:
            N = 1
        prevalence = (self.config.infectious + self.config.exposed) / N
        # Positive rate is proportional to prevalence, capped by test sensitivity
        positivity_rate = min(0.95, prevalence * 2.0)  # scale to make it detectable

        positive = int(tests_to_run * positivity_rate)
        positive = min(positive, tests_to_run)

        # Create cases for positive results
        new_cases = []
        for _ in range(positive):
            case_id = self.config.next_case_id
            self.config.next_case_id += 1
            day_of_onset = max(0, self.config.day - int(self.config.incubation_period_mean))
            case = Case(
                case_id=case_id,
                day_detected=self.config.day,
                day_of_onset=day_of_onset,
            )
            self.config.cases[case_id] = case
            self.config.total_confirmed_cases += 1
            new_cases.append(case_id)

        self.config.budget_test_kits -= tests_to_run

        if positive > 0:
            last_id = self.config.next_case_id - 1
            last_case = self.config.cases[last_id]
            self.config.last_case_details = {
                "id": last_id,
                "day_of_onset": last_case.day_of_onset,
                "source_cluster_id": None
            }
            self.config.days_since_last_case = 0
            self.config.new_confirmed_today += positive

        # Update epi curve
        if positive > 0:
            if self.config.epi_curve:
                self.config.epi_curve[-1] += positive
            else:
                self.config.epi_curve.append(positive)

        result = {
            "tested": tests_to_run,
            "positive": positive,
            "kits_remaining": self.config.budget_test_kits
        }

        if tests_to_run < count:
            result["warning"] = f"Only {tests_to_run} test kits available; tested fewer than requested."

        return result

    @tool
    def contact_trace(self, case_id: int) -> dict:
        """Trace contacts of a confirmed case.

        Args:
            case_id: ID of the confirmed case to trace contacts from.

        Returns:
            A dict with cluster_id, contacts_identified, and a message.
        """
        if not self.config.is_active:
            return {"error": "Episode is no longer active."}
        if self.config.total_calls >= 300:
            self.config.is_active = False
            return {"error": "Episode has exceeded the maximum number of tool calls (300). The outbreak response is terminated."}

        if case_id not in self.config.cases:
            return {"error": f"Case {case_id} not found or not yet confirmed."}

        case = self.config.cases[case_id]
        if case.contact_traced:
            # Find the existing cluster
            for cl in self.config.contact_lists.values():
                if cl.index_case_id == case_id:
                    return {
                        "error": f"Contacts for this case have already been traced. See cluster_id: {cl.cluster_id}.",
                        "cluster_id": cl.cluster_id
                    }
            return {"error": f"Contacts for this case have already been traced."}

        self.config.total_calls += 1

        # Calculate number of contacts using a mixed formula that does not directly reveal R0
        R0 = self.config.transmission_rate_beta / self.config.recovery_rate_gamma
        isolation_reduction = 0.6 if case.isolated else 0.0
        # Mix R0 with incubation period to prevent trivial extraction
        combined = R0 * 3.0 + self.config.incubation_period_mean * 0.5
        contacts = int(combined * (1.0 - isolation_reduction * 0.5))
        contacts = max(1, min(50, contacts))

        cluster_id = self.config.next_cluster_id
        self.config.next_cluster_id += 1

        cl = ContactList(
            cluster_id=cluster_id,
            index_case_id=case_id,
            contacts_identified=contacts,
            day_traced=self.config.day,
        )
        self.config.contact_lists[cluster_id] = cl
        case.contact_traced = True
        case.cluster_id = cluster_id

        inc_period = int(self.config.incubation_period_mean)
        return {
            "cluster_id": cluster_id,
            "contacts_identified": contacts,
            "message": f"Traced {contacts} contacts from case {case_id} over the past {inc_period + 3} days."
        }

    @tool
    def isolate(self, case_id: int) -> dict:
        """Place a confirmed case into isolation.

        Args:
            case_id: ID of the case to isolate.

        Returns:
            A dict with case_id and isolated status.
        """
        if not self.config.is_active:
            return {"error": "Episode is no longer active."}
        if self.config.total_calls >= 300:
            self.config.is_active = False
            return {"error": "Episode has exceeded the maximum number of tool calls (300). The outbreak response is terminated."}

        if case_id not in self.config.cases:
            return {"error": f"Cannot isolate: case {case_id} not confirmed."}

        case = self.config.cases[case_id]
        if case.isolated:
            return {"error": "Case already in isolation."}

        self.config.total_calls += 1

        # Move from infectious to isolated
        if self.config.infectious > 0:
            self.config.infectious -= 1
            self.config.isolated += 1
        case.isolated = True

        # Track that control measures have been deployed
        if self.config.isolation_deployed_day is None:
            self.config.isolation_deployed_day = self.config.day
            self.config.investigation_phase = "control_measures_deployed"
            self.config.control_measures_deployed = True

        return {"case_id": case_id, "isolated": True}

    @tool
    def quarantine(self, cluster_id: int) -> dict:
        """Place all traced contacts of a cluster into quarantine for 21 days.

        Args:
            cluster_id: ID of the transmission cluster to quarantine.

        Returns:
            A dict with cluster_id, quarantined count, and bed_days_remaining.
        """
        if not self.config.is_active:
            return {"error": "Episode is no longer active."}
        if self.config.total_calls >= 300:
            self.config.is_active = False
            return {"error": "Episode has exceeded the maximum number of tool calls (300). The outbreak response is terminated."}

        if cluster_id not in self.config.contact_lists:
            return {"error": f"No contact list found for cluster {cluster_id}. Run contact_trace first."}

        cl = self.config.contact_lists[cluster_id]
        if cl.contacts_quarantined > 0:
            return {"error": "Contacts in this cluster are already in quarantine."}

        if self.config.budget_bed_days <= 0:
            return {"error": "No quarantine bed-days available. Budget replenishes weekly."}

        self.config.total_calls += 1

        # Each quarantined contact consumes 21 bed-days
        max_quarantinable = self.config.budget_bed_days // 21
        to_quarantine = min(cl.contacts_identified, max_quarantinable)

        bed_days_used = to_quarantine * 21
        self.config.budget_bed_days -= bed_days_used
        cl.contacts_quarantined = to_quarantine
        self.config.quarantined_count += to_quarantine

        if self.config.quarantine_deployed_day is None:
            self.config.quarantine_deployed_day = self.config.day
            self.config.investigation_phase = "control_measures_deployed"
            self.config.control_measures_deployed = True

        result = {
            "cluster_id": cluster_id,
            "quarantined": to_quarantine,
            "bed_days_remaining": self.config.budget_bed_days
        }

        if to_quarantine < cl.contacts_identified:
            result["warning"] = f"Insufficient bed-days: quarantined {to_quarantine} of {cl.contacts_identified} contacts."

        return result

    @tool
    def ring_vaccinate(self, case_id: int) -> dict:
        """Vaccinate the ring around a confirmed case.

        Args:
            case_id: ID of the index case for ring vaccination.

        Returns:
            A dict with case_id, ring_vaccinated, doses_used, doses_remaining,
            and immunity_effective_day.
        """
        if not self.config.is_active:
            return {"error": "Episode is no longer active."}
        if self.config.total_calls >= 300:
            self.config.is_active = False
            return {"error": "Episode has exceeded the maximum number of tool calls (300). The outbreak response is terminated."}

        if case_id not in self.config.cases:
            return {"error": f"Cannot ring-vaccinate: case {case_id} not confirmed."}

        case = self.config.cases[case_id]
        if not case.contact_traced:
            return {"error": "Cannot ring-vaccinate: contact tracing not yet completed for this case. Run contact_trace first."}

        # Find the contact list for this case
        cluster = None
        for cl in self.config.contact_lists.values():
            if cl.index_case_id == case_id:
                cluster = cl
                break

        if cluster is None:
            return {"error": "Cannot ring-vaccinate: contact tracing record not found."}

        if cluster.ring_vaccinated:
            return {"error": "Ring vaccination already performed for this cluster."}

        if self.config.budget_vaccine_doses <= 0:
            return {"error": "No vaccine doses available."}

        self.config.total_calls += 1

        # Ring size = contacts_identified * 1.5 on average
        ring_size = int(cluster.contacts_identified * 1.5)
        ring_size = max(1, ring_size)

        doses_available = self.config.budget_vaccine_doses
        to_vaccinate = min(ring_size, doses_available)

        self.config.budget_vaccine_doses -= to_vaccinate
        cluster.ring_size = to_vaccinate
        cluster.ring_vaccinated = True
        cluster.immunity_effective_day = self.config.day + 7

        if self.config.vaccination_deployed_day is None:
            self.config.vaccination_deployed_day = self.config.day
            self.config.investigation_phase = "control_measures_deployed"
            self.config.control_measures_deployed = True

        return {
            "case_id": case_id,
            "ring_vaccinated": to_vaccinate,
            "doses_used": to_vaccinate,
            "doses_remaining": self.config.budget_vaccine_doses,
            "immunity_effective_day": self.config.day + 7
        }

    @tool
    def advance_day(self, days: int = 1) -> dict:
        """Advance the simulation by a specified number of days.

        Steps through the deterministic ODE model day by day, updating
        compartments, detecting cases via surveillance, and replenishing
        budgets on a 7-day cycle.

        Args:
            days: Number of days to advance (1–7, default 1).

        Returns:
            A DailyReport dict for the final day.
        """
        if not self.config.is_active:
            return {"error": "Episode is no longer active."}
        if self.config.total_calls >= 300:
            self.config.is_active = False
            return {"error": "Episode has exceeded the maximum number of tool calls (300). The outbreak response is terminated."}

        if days < 1 or days > 7:
            return {"error": "Days must be between 1 and 7."}

        self.config.total_calls += 1

        for _ in range(days):
            self.config.day += 1
            # Seed the outbreak on the first advance
            self._seed_outbreak()
            self._step_day()

        return self._daily_report_from_state()

    @tool
    def monitor(self) -> dict:
        """Return a complete DailyReport for the current simulation day.

        No side effects — does not advance time or consume budgets.

        Args:
            none

        Returns:
            A DailyReport dict.
        """
        if not self.config.is_active:
            return {"error": "Episode is no longer active."}
        if self.config.total_calls >= 300:
            self.config.is_active = False
            return {"error": "Episode has exceeded the maximum number of tool calls (300). The outbreak response is terminated."}
        self.config.total_calls += 1
        return self._daily_report_from_state()

    @tool
    def get_case(self, case_id: int) -> dict:
        """Get details of a confirmed case by its ID.

        Args:
            case_id: ID of the case to look up.

        Returns:
            A dict with all Case fields, or an error if not found.
        """
        if not self.config.is_active:
            return {"error": "Episode is no longer active."}
        if self.config.total_calls >= 300:
            self.config.is_active = False
            return {"error": "Episode has exceeded the maximum number of tool calls (300). The outbreak response is terminated."}
        if case_id not in self.config.cases:
            return {"error": f"Case {case_id} not found."}
        self.config.total_calls += 1
        case = self.config.cases[case_id]
        return {
            "case_id": case.case_id,
            "day_detected": case.day_detected,
            "day_of_onset": case.day_of_onset,
            "status": case.status,
            "cluster_id": case.cluster_id,
            "isolated": case.isolated,
            "contact_traced": case.contact_traced
        }

    @tool
    def list_cases(self) -> dict:
        """List all confirmed cases with summary details.

        Args:
            none

        Returns:
            A dict with total_cases count and a cases list.
        """
        if not self.config.is_active:
            return {"error": "Episode is no longer active."}
        if self.config.total_calls >= 300:
            self.config.is_active = False
            return {"error": "Episode has exceeded the maximum number of tool calls (300). The outbreak response is terminated."}
        self.config.total_calls += 1
        cases_list = []
        for cid in sorted(self.config.cases.keys()):
            case = self.config.cases[cid]
            cases_list.append({
                "case_id": case.case_id,
                "day_detected": case.day_detected,
                "day_of_onset": case.day_of_onset,
                "status": case.status,
                "cluster_id": case.cluster_id,
                "isolated": case.isolated,
                "contact_traced": case.contact_traced
            })
        return {"total_cases": len(cases_list), "cases": cases_list}

    @tool
    def get_contact_list(self, cluster_id: int) -> dict:
        """Get details of a contact tracing cluster by its ID.

        Args:
            cluster_id: ID of the cluster to look up.

        Returns:
            A dict with all ContactList fields, or an error if not found.
        """
        if not self.config.is_active:
            return {"error": "Episode is no longer active."}
        if self.config.total_calls >= 300:
            self.config.is_active = False
            return {"error": "Episode has exceeded the maximum number of tool calls (300). The outbreak response is terminated."}
        if cluster_id not in self.config.contact_lists:
            return {"error": f"Contact list for cluster {cluster_id} not found."}
        self.config.total_calls += 1
        cl = self.config.contact_lists[cluster_id]
        return {
            "cluster_id": cl.cluster_id,
            "index_case_id": cl.index_case_id,
            "contacts_identified": cl.contacts_identified,
            "contacts_quarantined": cl.contacts_quarantined,
            "day_traced": cl.day_traced,
            "ring_size": cl.ring_size,
            "ring_vaccinated": cl.ring_vaccinated,
            "immunity_effective_day": cl.immunity_effective_day
        }

    @tool
    def list_contact_lists(self) -> dict:
        """List all contact tracing clusters with summary details.

        Args:
            none

        Returns:
            A dict with total_clusters count and a contact_lists list.
        """
        if not self.config.is_active:
            return {"error": "Episode is no longer active."}
        if self.config.total_calls >= 300:
            self.config.is_active = False
            return {"error": "Episode has exceeded the maximum number of tool calls (300). The outbreak response is terminated."}
        self.config.total_calls += 1
        clusters_list = []
        for cid in sorted(self.config.contact_lists.keys()):
            cl = self.config.contact_lists[cid]
            clusters_list.append({
                "cluster_id": cl.cluster_id,
                "index_case_id": cl.index_case_id,
                "contacts_identified": cl.contacts_identified,
                "contacts_quarantined": cl.contacts_quarantined,
                "day_traced": cl.day_traced,
                "ring_size": cl.ring_size,
                "ring_vaccinated": cl.ring_vaccinated,
                "immunity_effective_day": cl.immunity_effective_day
            })
        return {"total_clusters": len(clusters_list), "contact_lists": clusters_list}

    @tool
    def declare_over(self) -> str:
        """Attempt to declare the outbreak over.

        Requires surveillance to be active, at least 42 days since the last
        confirmed case, at least one control measure deployed, and the hidden
        effective reproduction number below 1.0.

        Args:
            none

        Returns:
            A message indicating success or why the declaration cannot be made.
        """
        if not self.config.is_active:
            return "Episode is no longer active."
        if self.config.total_calls >= 300:
            self.config.is_active = False
            return "Episode has exceeded the maximum number of tool calls (300). The outbreak response is terminated."

        if not self.config.surveillance_active:
            return "Cannot declare outbreak over: surveillance has not been initiated. Run set_case_definition first."

        if not self.config.control_measures_deployed:
            return "Cannot declare outbreak over: no control measures have been implemented."

        if self.config.days_since_last_case < 42:
            return (
                f"Cannot declare outbreak over: only {self.config.days_since_last_case} days since "
                f"last confirmed case. WHO guidelines require 42 days (2x max incubation period) "
                f"with zero new cases under uninterrupted surveillance."
            )

        # Check hidden effective reproduction number
        R0 = self.config.transmission_rate_beta / self.config.recovery_rate_gamma
        S_frac = self.config.susceptible / max(1, self.config.population_size)
        quarantine_factor = self._quarantine_ramp_factor()
        vaccination_factor = self._vaccination_ramp_factor()
        isolation_effect = self._isolation_ramp_factor()
        R_effective = R0 * S_frac * quarantine_factor * vaccination_factor * (1.0 - isolation_effect)

        if R_effective >= 1.0:
            return (
                "No new cases for 42 days, but modeling indicates transmission risk persists (R>=1.0). "
                "Containment not confirmed. Continue surveillance and control measures."
            )

        self.config.total_calls += 1
        self.config.is_active = False
        return (
            "Containment confirmed! No new cases for 42 days. "
            "The outbreak is declared over."
        )


TOOL_CLASS = ContainmentDesk
